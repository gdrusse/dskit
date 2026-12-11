"""Table-panel pack (ADR-0342): Parquet members streamed into memory-mapped arrays, rows cut in one place.

Everything is a few hundred synthetic rows in a real onboarding store. Expected values are restated
from the plain Python rows the Parquet files were written from, never through the pack.
"""

import itertools
import math
import os
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

import dskit.onboarding.acquire as acquire_module  # noqa: E402
from dskit.onboarding import OnboardingRoot, run_acquisition  # noqa: E402
from dskit.onboarding.artifacts import payload_files  # noqa: E402
from dskit.pipeline.base import RandomSplitConfig, TimeSplitConfig  # noqa: E402
from dskit.pipeline.libs import table_panel as tp  # noqa: E402
from dskit.pipeline.libs.parquet import DateBoundedParquet  # noqa: E402
from dskit.pipeline.libs.table_panel import TablePanel, TablePanelBuild, TableRows  # noqa: E402
from dskit.pipeline.node import NodeContext  # noqa: E402

DAY_MS = 86_400_000
SOURCE, STREAM = "tbl", "files"
FIRST_DAY, DAYS = date(2023, 1, 2), 200
SEAL = "2023-07-01"                      # read bound: no row dated on or after this may be read
TENORS = (10, 20, 30, 45)                # days from a row's date to its expiry
GROUPS = ("A", "B")
FEATURES = ["x0", "x1", "b"]
NULL_ROWS, NAN_ROW = (7, 300), 41        # row numbers (per the plain list) with a null / NaN x0
NULL_LABEL_ROW, NULL_LATE_FEATURE_ROW = 100, 200   # a null label, and a null in a feature that is not the first
COLUMNS = {name: name for name in ("d", "e", "sym", "scored", "n", "x0", "x1", "b", "y")}


def ms(day):
    """Epoch ms of a calendar day at UTC midnight, restated without the pack."""
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)


def make_rows(seed=0):
    """Plain dict rows, grouped by symbol: four tenors per (symbol, day), a logistic label on x0."""
    rng = np.random.default_rng(seed)
    rows, number = [], 0
    for sym in GROUPS:
        for offset in range(DAYS):
            day = FIRST_DAY + timedelta(days=offset)
            for tenor in TENORS:
                x0 = float(rng.normal())
                rows.append({
                    "d": day.isoformat(), "e": day + timedelta(days=tenor), "sym": sym,
                    "scored": bool(tenor != 45), "n": number, "x0": x0,
                    "x1": int(rng.integers(0, 50)), "b": bool(rng.integers(0, 2)),
                    "junk": float(rng.normal()),
                    "y": int(rng.random() < 1.0 / (1.0 + math.exp(-1.5 * x0)))})
                number += 1
    for at in NULL_ROWS:
        rows[at]["x0"] = None
    rows[NAN_ROW]["x0"] = float("nan")
    rows[NULL_LABEL_ROW]["y"] = None
    rows[NULL_LATE_FEATURE_ROW]["x1"] = None
    return rows


def write_members(folder, rows):
    """Write one Parquet member per symbol (small row groups) under ``folder``."""
    schema = pa.schema([("d", pa.string()), ("e", pa.date32()), ("sym", pa.string()), ("scored", pa.bool_()),
                        ("n", pa.int64()), ("x0", pa.float64()), ("x1", pa.int64()), ("b", pa.bool_()),
                        ("junk", pa.float64()), ("y", pa.int8())])
    for sym in GROUPS:
        part = [row for row in rows if row["sym"] == sym]
        os.makedirs(folder / f"sym={sym}")
        table = pa.table({name: [row[name] for row in part] for name in schema.names}, schema=schema)
        pq.write_table(table, folder / f"sym={sym}" / "part-0.parquet", row_group_size=97)


def build_store(tmp_path, rows):
    """Acquire the members into a real onboarding store; return one ``sources`` declaration."""
    archive = tmp_path / "archive"
    archive.mkdir()
    write_members(archive, rows)
    ticks = itertools.count()
    start = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    patch = pytest.MonkeyPatch()
    patch.setattr(acquire_module, "utc_now",
                  lambda: (start + timedelta(seconds=next(ticks))).isoformat(timespec="seconds"))
    try:
        root = OnboardingRoot.create(str(tmp_path / "ob"))
        registry = root.registry()
        version = registry.register("source_config", {
            "name": SOURCE, "catalog_source": SOURCE, "connector": "localblobs",
            "config": {"path": str(archive), "as_of": "2026-01-01T00:00:00+00:00"}}, origin="test")
        registry.transition(version, "active", origin="test")
        run_acquisition(root, registry, SOURCE, STREAM, "backfill")
    finally:
        patch.undo()
    return {"root": root.root, "source": SOURCE, "stream": STREAM,
            "snapshot": payload_files(root.root, SOURCE, STREAM)["manifest_sha256"],
            "include": ["sym=*/part-0.parquet"], "columns": dict(COLUMNS),
            "read_bounds": {"d": {"end_before": SEAL}, "e": {"end_before": "2023-09-01"}}}


def build_params(source, root, **over):
    """The build node's params over one source; ``over`` replaces knobs."""
    params = {"sources": [source], "features": list(FEATURES), "label": "y", "time": "d",
              "keys": ["e", "sym", "scored", "n"], "dates": ["d", "e"], "missing": "drop", "root": str(root)}
    params.update(over)
    return params


def expected_rows(rows):
    """The plain rows the declared bounds and the drop rule keep, in member (symbol) order."""
    seal, e_seal = date.fromisoformat(SEAL), date(2023, 9, 1)
    kept = [row for row in rows if date.fromisoformat(row["d"]) < seal and row["e"] < e_seal]
    whole = [row for row in kept if None not in (row["x0"], row["x1"], row["y"])]
    return [row for row in whole if not math.isnan(row["x0"])]


def ctx(tmp_path, splits=None, fold_index=None):
    return NodeContext(name="t", asof="2026-01-10", run_dir=str(tmp_path / "run"), splits=splits,
                       fold_index=fold_index)


@pytest.fixture(scope="module")
def rows():
    return make_rows()


@pytest.fixture(scope="module")
def source(tmp_path_factory, rows):
    return build_store(tmp_path_factory.mktemp("table"), rows)


@pytest.fixture(scope="module")
def panel_dir(source, tmp_path_factory):
    node = TablePanelBuild("panel", build_params(source, tmp_path_factory.mktemp("panels")))
    return node.run(ctx(tmp_path_factory.mktemp("ctx")), {})["panel"]


@pytest.fixture(scope="module")
def panel(panel_dir):
    return TablePanel.open(panel_dir, verify=True)


# -- the build ----------------------------------------------------------------------------------


def test_the_panel_holds_exactly_the_bounded_complete_rows_in_member_order(panel, rows):
    want = expected_rows(rows)
    assert len(panel.time) == len(want) == panel.manifest["n_rows"]
    assert panel.columns == FEATURES and panel.features.dtype == np.float32
    assert panel.features.flags.c_contiguous and not panel.features.flags.writeable
    np.testing.assert_array_equal(
        panel.features, np.array([[r["x0"], r["x1"], float(r["b"])] for r in want], dtype=np.float32))
    np.testing.assert_array_equal(panel.label, [float(r["y"]) for r in want])
    np.testing.assert_array_equal(panel.time, [ms(date.fromisoformat(r["d"])) for r in want])
    np.testing.assert_array_equal(panel.column("e"), [ms(r["e"]) for r in want])
    np.testing.assert_array_equal(panel.column("n"), [r["n"] for r in want])
    np.testing.assert_array_equal(panel.column("scored"), [int(r["scored"]) for r in want])
    assert panel.categories == {"sym": list(GROUPS)}
    np.testing.assert_array_equal(panel.column("sym"), [GROUPS.index(r["sym"]) for r in want])


def test_the_manifest_counts_what_was_read_and_what_was_dropped(panel, rows):
    seal, e_seal = date.fromisoformat(SEAL), date(2023, 9, 1)
    bounded = [r for r in rows if date.fromisoformat(r["d"]) < seal and r["e"] < e_seal]
    assert panel.manifest["rows_read"] == len(bounded)
    assert panel.manifest["rows_missing"] == len(bounded) - len(expected_rows(rows)) == 5
    assert panel.manifest["dates"] == ["d", "e"] and panel.manifest["missing"] == "drop"
    assert panel.fingerprint()["identity"] == os.path.basename(panel.directory)


def test_no_batch_past_the_read_bound_ever_reaches_the_builder(source, tmp_path, monkeypatch):
    seen = []
    original = DateBoundedParquet.batches

    def spy(self, *args, **kwargs):
        for batch in original(self, *args, **kwargs):
            seen.extend(batch.column("d").to_pylist())
            yield batch

    monkeypatch.setattr(DateBoundedParquet, "batches", spy)
    monkeypatch.setattr(DateBoundedParquet, "read", lambda self: pytest.fail("whole-table read"))
    TablePanelBuild("panel", build_params(source, tmp_path / "p")).run(ctx(tmp_path), {})
    assert seen and max(seen) < SEAL


def test_a_tighter_bound_is_another_panel_with_fewer_rows(source, tmp_path, rows):
    tight = dict(source, read_bounds={"d": {"start": "2023-02-01", "end_before": "2023-03-01"}})
    out = TablePanelBuild("panel", build_params(tight, tmp_path / "p")).run(ctx(tmp_path), {})
    days = TablePanel.open(out["panel"]).time
    assert days.min() == ms(date(2023, 2, 1)) and days.max() == ms(date(2023, 2, 28))


def test_a_second_run_reuses_the_build_and_a_changed_knob_does_not(source, tmp_path, monkeypatch):
    params = build_params(source, tmp_path / "p")
    first = TablePanelBuild("panel", params).run(ctx(tmp_path), {})
    monkeypatch.setattr(TablePanelBuild, "_build", lambda *a, **k: pytest.fail("rebuilt"))
    again = TablePanelBuild("panel", dict(params, batch_rows=11)).run(ctx(tmp_path), {})
    assert again["panel"] == first["panel"] and again["manifest"] == first["manifest"]
    with pytest.raises(pytest.fail.Exception, match="rebuilt"):
        TablePanelBuild("panel", dict(params, features=["x1", "x0"])).run(ctx(tmp_path), {})


def test_batch_size_does_not_change_the_panel(source, tmp_path, panel):
    out = TablePanelBuild("panel", build_params(source, tmp_path / "p", batch_rows=13)).run(ctx(tmp_path), {})
    assert out["manifest"]["files"] == panel.manifest["files"]


def test_missing_refuse_is_the_default_and_names_the_count(source, tmp_path):
    params = build_params(source, tmp_path / "p")
    del params["missing"]
    with pytest.raises(ValueError, match="null or NaN feature or label"):
        TablePanelBuild("panel", params).run(ctx(tmp_path), {})
    assert not [name for name in os.listdir(tmp_path / "p") if not name.endswith(".lock")]


@pytest.mark.parametrize("over, message", [
    ({"keys": ["x0"], "features": ["x1"], "dates": ["d"]}, "expected an integer, boolean, timestamp or text"),
    ({"features": ["sym"], "keys": [], "dates": ["d"]}, "expected a boolean, integer or float"),
    ({"dates": ["d", "n"], "keys": ["n"]}, "expected a date column or ISO"),
    ({"max_categories": 1, "keys": ["sym"], "dates": ["d"]}, "max_categories=1"),
    ({"dates": ["e"]}, "expected an integer epoch-ms or timestamp"),          # a text time outside dates
    ({"time": "scored", "keys": ["e"], "dates": ["e"]}, "expected an integer epoch-ms or timestamp"),
])
def test_a_column_of_the_wrong_type_refuses_by_name(source, tmp_path, over, message):
    with pytest.raises(ValueError, match=message):
        TablePanelBuild("panel", build_params(source, tmp_path / "p", **over)).run(ctx(tmp_path), {})


def test_a_null_key_and_an_infinite_feature_refuse(tmp_path):
    column = tp._ArrowColumn(pa.array([1, None]), "k", "w")
    with pytest.raises(ValueError, match="holds 1 null"):
        column.integers(tp._Vocabulary("k", 9))
    with pytest.raises(ValueError, match="infinite"):
        tp._ArrowColumn(pa.array([1.0, float("inf")]), "f", "w").numbers(np.float32)
    with pytest.raises(ValueError, match="infinite"):          # finite as float64, inf once narrowed
        tp._ArrowColumn(pa.array([1e300]), "f", "w").numbers(np.float32)
    values, missing = tp._ArrowColumn(pa.array([True, None, False]), "f", "w").numbers(np.float32)
    assert values.tolist() == [1.0, 0.0, 0.0] and missing.tolist() == [False, True, False]
    stamps = pa.array([datetime(2023, 1, 2, 3, tzinfo=timezone.utc)], type=pa.timestamp("us", tz="UTC"))
    assert tp._ArrowColumn(stamps, "t", "w").instants().tolist() == [ms(date(2023, 1, 2)) + 3 * 3_600_000]
    assert tp._ArrowColumn(stamps, "t", "w").integers(tp._Vocabulary("t", 9)).tolist() == [
        ms(date(2023, 1, 2)) + 3 * 3_600_000]


@pytest.mark.parametrize("over, message", [
    ({"features": []}, "features must be a list"),
    ({"features": ["x0", "x0"]}, "features must be a list of distinct"),
    ({"keys": ["x0"]}, "named more than once"),
    ({"dates": ["x0"]}, "neither time nor a key"),
    ({"label": "absent"}, "does not project"),
    ({"missing": "impute"}, "missing must be one of"),
    ({"root": ""}, "root is required"),
    ({"batch_rows": 0}, "batch_rows"),
    ({"surprise": 1}, "surprise"),
])
def test_default_deny_and_shape_problems(source, over, message):
    problems = TablePanelBuild.validate_params(dict(build_params(source, "/nowhere"), **over))
    assert any(message in problem for problem in problems), problems


@pytest.mark.parametrize("key", ["where", "iso_fields"])
def test_the_record_grammar_of_a_source_is_refused(source, key):
    bad = dict(source, **{key: [{"field": "d", "op": "!=", "value": None}] if key == "where" else ["d"]})
    problems = TablePanelBuild.validate_params(build_params(bad, "/nowhere"))
    assert any(f"unknown key {key!r}" in problem for problem in problems), problems


@pytest.mark.parametrize("width", [None, 3])
def test_an_appended_file_is_a_plain_npy_of_exactly_the_rows_written(tmp_path, width):
    path = str(tmp_path / "a.npy")
    blocks = [np.arange(n * (width or 1), dtype=np.float64).reshape((n, width) if width else (n,)) + n
              for n in (5, 0, 1000, 7)]
    writer = tp._NpyAppender(np, path, "float32", width)
    for block in blocks:
        writer.append(block)
    writer.close()
    back = np.load(path)
    assert back.dtype == np.float32 and back.flags.c_contiguous
    np.testing.assert_array_equal(back, np.concatenate(blocks).astype(np.float32))
    mapped = np.load(path, mmap_mode="r")
    assert os.path.getsize(path) == mapped.offset + back.nbytes and mapped.shape == back.shape


def test_a_drifted_panel_file_fails_verification(source, tmp_path):
    out = TablePanelBuild("panel", build_params(source, tmp_path / "p")).run(ctx(tmp_path), {})
    with open(os.path.join(out["panel"], "label.npy"), "r+b") as handle:
        handle.seek(-8, os.SEEK_END)
        handle.write(b"\x01" * 8)
    with pytest.raises(ValueError, match="fails its sha256"):
        TablePanel.open(out["panel"], verify=True)


def test_gather_reads_any_rows_and_columns(panel):
    rows = np.array([0, 1, 2, 50, 51, 400, 999])
    np.testing.assert_array_equal(panel.gather(rows, [2, 0], chunk_rows=3), np.asarray(panel.features)[rows][:, [2, 0]])
    whole = panel.gather(np.arange(len(panel.time)), [0, 1, 2], chunk_rows=64)
    assert whole.flags.c_contiguous and whole.dtype == np.float32
    np.testing.assert_array_equal(whole, np.asarray(panel.features))
    assert panel.gather(np.array([], dtype=np.int64), [0]).shape == (0, 1)
    with pytest.raises(ValueError, match="no feature column"):
        panel.feature_indices(["nope"])
    with pytest.raises(ValueError, match="no key"):
        panel.column("nope")


def test_the_pack_registers_no_kind_and_imports_no_library_at_module_load():
    assert tp.NODE_KINDS == ()
    with open(tp.__file__, encoding="utf-8") as handle:
        top = [line for line in handle if line.startswith(("import ", "from "))]
    assert not [line for line in top if "numpy" in line or "pyarrow" in line]


# -- the row cut --------------------------------------------------------------------------------

CUT = ms(date(2023, 4, 1))
SPLITS = [
    TimeSplitConfig(train_end_ms=CUT - 1, val_end_ms=CUT + 30 * DAY_MS - 1, test_end_ms=CUT + 60 * DAY_MS),
    TimeSplitConfig(train_end_ms=CUT - 10 * DAY_MS - 1, val_start_ms=CUT, val_end_ms=CUT + 30 * DAY_MS - 1,
                    test_end_ms=CUT + 30 * DAY_MS),
    TimeSplitConfig(train_start_ms=CUT - 40 * DAY_MS, train_end_ms=CUT - 1, val_end_ms=CUT + 30 * DAY_MS - 1,
                    cal_start_ms=CUT + 20 * DAY_MS, test_end_ms=CUT + 45 * DAY_MS),
]


@pytest.mark.parametrize("splits", SPLITS)
def test_the_array_cut_is_split_of_row_by_row(panel, splits):
    cut = TableRows(panel, splits)
    owner = np.array([splits.split_of(SimpleNamespace(asof_ms=int(t), cluster=None)) for t in panel.time])
    for name in ("train", "val", "cal", "test"):
        np.testing.assert_array_equal(cut.rows(name), np.flatnonzero(owner == name), err_msg=name)


def test_purge_keeps_only_train_rows_whose_second_instant_precedes_the_train_end(panel):
    embargo = SPLITS[1]
    cut = TableRows(panel, embargo, purge="e")
    time, expiry = np.asarray(panel.time), np.asarray(panel.column("e"))
    want = np.flatnonzero((time <= embargo.train_end_ms) & (expiry <= embargo.train_end_ms))
    np.testing.assert_array_equal(cut.rows("train"), want)
    assert 0 < len(want) < len(TableRows(panel, embargo).rows("train"))
    assert (expiry[want] < CUT - 10 * DAY_MS).all()             # strictly before cutoff minus the embargo
    np.testing.assert_array_equal(cut.rows("val"), TableRows(panel, embargo).rows("val"))


def test_a_mask_narrows_any_split_to_its_nonzero_rows(panel):
    cut = TableRows(panel, SPLITS[0])
    scored = np.asarray(panel.column("scored")) != 0
    np.testing.assert_array_equal(cut.rows("val", mask="scored"), [r for r in cut.rows("val") if scored[r]])
    assert 0 < len(cut.rows("val", mask="scored")) < len(cut.rows("val"))


def drawn(panel, fraction, seed):
    """The documented sample rule restated: one uniform per panel row from ``default_rng(seed)``, kept below ``fraction``."""
    return np.random.default_rng(seed).random(len(panel.time)) < fraction


@pytest.mark.parametrize("splits", SPLITS)
def test_a_sample_keeps_the_rows_whose_one_draw_over_the_whole_panel_is_below_the_fraction(panel, splits):
    sample = {"fraction": 0.3, "seed": 11}
    keep = drawn(panel, 0.3, 11)
    for purge in (None, "e"):
        cut = TableRows(panel, splits, purge=purge)
        for name in ("train", "val", "cal", "test"):
            for mask in (None, "scored"):
                plain = cut.rows(name, mask=mask)
                np.testing.assert_array_equal(cut.rows(name, mask=mask, sample=sample), plain[keep[plain]],
                                              err_msg=f"{name} {mask} {purge}")
    train = TableRows(panel, splits).rows("train", sample=sample)
    assert 0 < len(train) < len(TableRows(panel, splits).rows("train"))


def test_a_rows_draw_does_not_depend_on_any_other_row_and_the_seed_and_fraction_move_it(panel):
    cut = TableRows(panel, None)
    every = cut.rows("train", sample={"fraction": 0.4, "seed": 3})
    np.testing.assert_array_equal(every, np.flatnonzero(drawn(panel, 0.4, 3)))
    masked = cut.rows("train", mask="scored", sample={"fraction": 0.4, "seed": 3})
    np.testing.assert_array_equal(masked, every[np.asarray(panel.column("scored"))[every] != 0])
    smaller = cut.rows("train", sample={"fraction": 0.2, "seed": 3})
    assert set(smaller) < set(every)                           # one draw per row: a lower fraction is a subset
    assert not np.array_equal(cut.rows("train", sample={"fraction": 0.4, "seed": 4}), every)
    np.testing.assert_array_equal(cut.rows("val", sample={"fraction": 1, "seed": 0}), cut.rows("val"))


@pytest.mark.parametrize("sample", [
    {"fraction": 0.0, "seed": 1}, {"fraction": 1.5, "seed": 1}, {"fraction": -0.1, "seed": 1},
    {"fraction": "0.5", "seed": 1}, {"fraction": True, "seed": 1}, {"fraction": float("nan"), "seed": 1},
    {"fraction": 0.5, "seed": 1.0}, {"fraction": 0.5, "seed": True}, {"fraction": 0.5, "seed": -1},
    {"fraction": 0.5}, {"seed": 1}, {"fraction": 0.5, "seed": 1, "replace": False}, [0.5, 1], 0.5,
])
def test_a_malformed_sample_refuses(panel, sample):
    assert TableRows.sample_problems(sample)
    with pytest.raises(ValueError, match="sample"):
        TableRows(panel, SPLITS[0]).rows("train", sample=sample)
    assert TableRows.sample_problems({"fraction": 1, "seed": 0}) == []
    assert TableRows.sample_problems({"fraction": 0.15, "seed": 20261208}) == []


def test_no_splits_puts_every_row_in_every_split_and_refuses_a_purge(panel):
    assert len(TableRows(panel, None).rows("val")) == len(panel.time)
    with pytest.raises(ValueError, match="purge needs a splits declaration"):
        TableRows(panel, None, purge="e")


def test_other_split_kinds_policies_and_names_refuse(panel):
    with pytest.raises(ValueError, match="'time' split"):
        TableRows(panel, RandomSplitConfig(train_frac=0.6, val_frac=0.2))
    with pytest.raises(ValueError, match="'record' policy"):
        TableRows(panel, TimeSplitConfig(train_end_ms=1, val_end_ms=2, test_end_ms=3, policy="event-close"))
    with pytest.raises(ValueError, match="split must be one of"):
        TableRows(panel, SPLITS[0]).rows("holdout")
    with pytest.raises(ValueError, match="no key"):
        TableRows(panel, SPLITS[0], purge="nope")


def test_a_key_keeps_one_kind_and_an_unsigned_64_bit_column_refuses():
    words = tp._Vocabulary("k", 9)
    assert tp._ArrowColumn(pa.array(["a", "b", "a"]), "k", "w").integers(words).tolist() == [0, 1, 0]
    assert tp._ArrowColumn(pa.array(["b", "c"]), "k", "w").integers(words).tolist() == [1, 2]
    with pytest.raises(ValueError, match="is number here but text in an earlier batch"):
        tp._ArrowColumn(pa.array([5, 7]), "k", "w").integers(words)
    numbers = tp._Vocabulary("n", 9)
    assert tp._ArrowColumn(pa.array([5, 7]), "n", "w").integers(numbers).tolist() == [5, 7] and not numbers.used
    with pytest.raises(ValueError, match="is text here but number in an earlier batch"):
        tp._ArrowColumn(pa.array(["a"]), "n", "w").integers(numbers)
    for call in (lambda c: c.integers(tp._Vocabulary("u", 9)), lambda c: c.instants()):
        with pytest.raises(ValueError, match="uint64 can wrap"):
            call(tp._ArrowColumn(pa.array([2 ** 63 + 5], type=pa.uint64()), "u", "w"))


@pytest.mark.parametrize("purge", ["n", "sym", "scored"])
def test_a_purge_column_that_is_not_an_instant_refuses(panel, purge):
    with pytest.raises(ValueError, match="is not an instant"):
        TableRows(panel, SPLITS[1], purge=purge)
    assert len(TableRows(panel, SPLITS[1], purge="d").rows("train")) == len(TableRows(panel, SPLITS[1]).rows("train"))


def test_a_null_label_or_a_null_late_feature_is_dropped_never_read_as_zero(panel, rows):
    kept = set(np.asarray(panel.column("n")).tolist())
    gone = {rows[at]["n"] for at in (*NULL_ROWS, NAN_ROW, NULL_LABEL_ROW, NULL_LATE_FEATURE_ROW)}
    assert len(gone) == 5 and not gone & kept
    for name, values in (("y", pa.array([1, None], type=pa.int8())), ("x1", pa.array([3, None]))):
        _numbers, missing = tp._ArrowColumn(values, name, "w").numbers(np.float64)
        assert missing.tolist() == [False, True]


def test_every_knob_and_the_read_bounds_move_the_panel_identity(source):
    base = build_params(source, "/nowhere")
    variants = [
        base,
        dict(base, sources=[dict(source, read_bounds={"d": {"end_before": "2023-06-01"}, "e": {"end_before": "2023-09-01"}})]),
        dict(base, sources=[dict(source, read_bounds={"d": {"end_before": SEAL}})]),
        dict(base, sources=[dict(source, columns=dict(COLUMNS, junk="junk"))]),
        dict(base, missing="refuse"),
        dict(base, keys=["e", "sym", "scored"]),
        dict(base, keys=["sym", "scored", "n"], time="e", dates=["e"]),
        dict(base, keys=["e", "sym", "scored", "n"], dates=["d", "e"], max_categories=7),
        dict(base, features=["x1", "x0", "b"]),
        dict(base, features=["x0", "x1"], label="b"),
    ]
    identities = []
    for params in variants:
        node = TablePanelBuild("panel", params)
        identities.append(node._panel_identity(node._snapshots()))
    assert len(set(identities)) == len(variants)
    again = TablePanelBuild("panel", dict(base, batch_rows=5, root="/elsewhere"))
    assert again._panel_identity(again._snapshots()) == identities[0]          # placement and batching are not identity


def test_a_tighter_bound_in_the_same_root_builds_another_panel(source, tmp_path):
    loose = TablePanelBuild("panel", build_params(source, tmp_path / "p")).run(ctx(tmp_path), {})
    sealed = dict(source, read_bounds={"d": {"end_before": "2023-03-01"}, "e": {"end_before": "2023-09-01"}})
    tight = TablePanelBuild("panel", build_params(sealed, tmp_path / "p")).run(ctx(tmp_path), {})
    assert tight["panel"] != loose["panel"]
    assert TablePanel.open(tight["panel"]).time.max() == ms(date(2023, 2, 28)) < TablePanel.open(loose["panel"]).time.max()


ON = ms(date(2023, 4, 1))                 # a row instant: rows are stamped at UTC midnight
ON_SPLITS = [
    TimeSplitConfig(train_end_ms=ON, val_end_ms=ON + 20 * DAY_MS, test_end_ms=ON + 30 * DAY_MS),
    TimeSplitConfig(train_start_ms=ON - 30 * DAY_MS, train_end_ms=ON, val_start_ms=ON + 5 * DAY_MS,
                    val_end_ms=ON + 20 * DAY_MS, cal_start_ms=ON + 10 * DAY_MS, test_end_ms=ON + 30 * DAY_MS),
]


@pytest.mark.parametrize("splits", ON_SPLITS)
def test_a_row_exactly_on_a_cut_lands_where_split_of_puts_it(panel, splits):
    time = np.asarray(panel.time)
    edges = [getattr(splits, name) for name in ("train_start_ms", "train_end_ms", "val_start_ms", "cal_start_ms",
                                                "val_end_ms", "test_end_ms") if getattr(splits, name) is not None]
    assert all((time == edge).any() for edge in edges)                 # every cut has rows exactly on it
    owner = np.array([splits.split_of(SimpleNamespace(asof_ms=int(t), cluster=None)) for t in time])
    cut = TableRows(panel, splits)
    for name in ("train", "val", "cal", "test"):
        np.testing.assert_array_equal(cut.rows(name), np.flatnonzero(owner == name), err_msg=name)
    assert (time[cut.rows("train")] == splits.train_end_ms).any()       # the bound itself trains
    assert (time[cut.rows("val")] > splits.train_end_ms).all()
    assert (time[cut.rows("test")] == splits.test_end_ms).any()


def test_a_purge_instant_exactly_on_the_train_end_still_trains_and_one_past_it_does_not(panel):
    splits = ON_SPLITS[0]
    expiry, time = np.asarray(panel.column("e")), np.asarray(panel.time)
    kept = TableRows(panel, splits, purge="e").rows("train")
    on = np.flatnonzero((expiry == splits.train_end_ms) & (time <= splits.train_end_ms))
    past = np.flatnonzero((expiry == splits.train_end_ms + DAY_MS) & (time <= splits.train_end_ms))
    assert len(on) and len(past) and set(on) <= set(kept) and not set(past) & set(kept)
    assert expiry[kept].max() == splits.train_end_ms


def test_label_time_dates_and_format_each_move_the_identity_alone(source, monkeypatch):
    def identity(**over):
        node = TablePanelBuild("panel", dict(build_params(source, "/nowhere"), **over))
        return node._panel_identity(node._snapshots())

    wide = [dict(source, columns=dict(COLUMNS, junk="junk"))]
    plain = {"features": ["x0", "b"], "keys": ["e", "sym"], "dates": []}
    pairs = [
        (identity(sources=wide), identity(sources=wide, label="junk")),                    # label only
        (identity(time="n", **plain), identity(time="x1", **plain)),                       # time only
        (identity(time="n", **plain), identity(time="n", **dict(plain, dates=["e"]))),     # dates only
    ]
    assert all(one != other for one, other in pairs)
    before = identity()
    monkeypatch.setattr(tp, "TABLE_FORMAT", tp.TABLE_FORMAT + 1)
    assert identity() != before
