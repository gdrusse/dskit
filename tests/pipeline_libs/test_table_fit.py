"""Fit and score from a table panel (ADR-0342): the sklearn doorway on memory-mapped rows.

The panel is the synthetic one of ``test_table_panel``. Expected matrices, statistics and losses are
restated with numpy and the per-row metric owners, never through the nodes under test.
"""

# ruff: noqa: F811  (pytest fixtures imported from the sibling module are re-bound as arguments)
import json
import os
import re
from datetime import date, timedelta

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from dskit.pipeline import metrics as row_metrics  # noqa: E402
from dskit.pipeline.base import TimeSplitConfig  # noqa: E402
from dskit.pipeline.document import PipelineDocument  # noqa: E402
from dskit.pipeline.driver import run_document, run_walk_forward  # noqa: E402
from dskit.pipeline.libs.sklearn import SklearnFit, SklearnPredict, StandardizedEstimator  # noqa: E402
from dskit.pipeline.libs.table_fit import (  # noqa: E402
    BinaryScores,
    PairedBinaryScore,
    SklearnTableFit,
    TableBinaryScore,
)
from dskit.pipeline.libs.table_panel import TablePanel  # noqa: E402
from tests.pipeline_libs.test_table_panel import (  # noqa: E402,F401  (shared fixtures)
    DAY_MS,
    FEATURES,
    GROUPS,
    build_params,
    ctx,
    ms,
    panel,
    panel_dir,
    rows,
    source,
)

LIB = "dskit.pipeline.libs"
LOGIT = "sklearn.linear_model.LogisticRegression"
STANDARD = f"{LIB}.sklearn.StandardizedEstimator"
CUT = ms(date(2023, 4, 1))
EMBARGO = 10
SPLITS = TimeSplitConfig(train_end_ms=CUT - EMBARGO * DAY_MS - 1, val_start_ms=CUT,
                         val_end_ms=CUT + 30 * DAY_MS - 1, test_end_ms=CUT + 30 * DAY_MS)
FOLDS = ["2023-03-01", "2023-04-01", "2023-05-01"]
VAL_DAYS = 30


SEEN = {}


class Spy(LogisticRegression):
    """A logistic regression that records the matrix it was handed (named by dotted path below)."""

    def fit(self, matrix, labels):
        SEEN.update(dtype=matrix.dtype, contiguous=matrix.flags.c_contiguous, shape=matrix.shape)
        return super().fit(matrix, labels)


class InplaceSpy(StandardizedEstimator):
    """A standardized estimator that records which fit door the node used and the matrix it left behind."""

    def fit(self, matrix, labels):
        SEEN["door"] = "fit"
        return super().fit(matrix, labels)

    def fit_inplace(self, matrix, labels, chunk_rows=262144):
        out = super().fit_inplace(matrix, labels, chunk_rows)
        SEEN.update(door="fit_inplace", dtype=matrix.dtype, column_means=matrix.mean(axis=0, dtype=float))
        return out


def fit_params(**over):
    """An L1-free logistic fit on standardized features, purged on the expiry key."""
    params = {"estimator": STANDARD, "estimator_params": {"estimator": LOGIT, "C": 0.5},
              "features": list(FEATURES), "label": "y", "predict_method": "predict_proba", "purge": "e"}
    params.update(over)
    return params


def train_rows(panel, splits=SPLITS, purge=True):
    """The fitted rows restated: quoted and (when purged) expired on or before the train end."""
    keep = np.asarray(panel.time) <= splits.train_end_ms
    if purge:
        keep &= np.asarray(panel.column("e")) <= splits.train_end_ms
    return np.flatnonzero(keep)


def val_rows(panel, splits=SPLITS, masked=False):
    time = np.asarray(panel.time)
    keep = (time >= splits.val_start_ms) & (time <= splits.val_end_ms)
    if masked:
        keep &= np.asarray(panel.column("scored")) != 0
    return np.flatnonzero(keep)


@pytest.fixture(scope="module")
def fitted(panel_dir, tmp_path_factory):
    frame = ctx(tmp_path_factory.mktemp("fit"), SPLITS)
    return frame, SklearnTableFit("model", fit_params()).run(frame, {"panel": panel_dir})


# -- StandardizedEstimator.fit_inplace ------------------------------------------------------------


def test_fit_inplace_learns_the_same_model_as_fit_and_overwrites_the_matrix():
    rng = np.random.default_rng(1)
    raw = np.column_stack([rng.normal(3.0, 2.0, 500), rng.normal(-1.0, 0.1, 500), np.full(500, 7.0)])
    labels = (raw[:, 0] + rng.normal(size=500) > 3.0).astype(float)
    matrix = raw.astype(np.float32)
    owner = StandardizedEstimator(estimator=LOGIT, C=0.5).fit(matrix.copy(), labels)
    inplace = StandardizedEstimator(estimator=LOGIT, C=0.5).fit_inplace(matrix, labels, chunk_rows=64)
    np.testing.assert_allclose(inplace.mean_, owner.mean_, rtol=1e-12)
    np.testing.assert_allclose(inplace.scale_, owner.scale_, rtol=1e-12)
    assert inplace.scale_[2] == 1.0                                   # a constant column scales by 1
    np.testing.assert_allclose(inplace.coef_, owner.coef_, atol=1e-4)
    np.testing.assert_allclose(matrix, (raw.astype(np.float32) - owner.mean_) / owner.scale_, atol=1e-6)
    fresh = raw.astype(np.float32)
    np.testing.assert_allclose(inplace.predict_proba(fresh), owner.predict_proba(fresh), atol=1e-4)
    np.testing.assert_array_equal(inplace.predict_proba(fresh),
                                  inplace.estimator_.predict_proba((fresh - inplace.mean_) / inplace.scale_))


@pytest.mark.parametrize("bad", [
    lambda: np.zeros((3, 2)), lambda: np.zeros((0, 2), dtype=np.float32), lambda: [[1.0]],
    lambda: np.zeros(3, dtype=np.float32)])
def test_fit_inplace_refuses_anything_but_a_writeable_float32_matrix(bad):
    with pytest.raises(ValueError, match="fit_inplace needs"):
        StandardizedEstimator(estimator=LOGIT).fit_inplace(bad(), [0.0, 1.0, 0.0])
    with pytest.raises(ValueError, match="predict_proba before fit"):
        StandardizedEstimator(estimator=LOGIT).predict_proba([[0.0]])


# -- the fit ------------------------------------------------------------------------------------


def test_the_fit_reads_exactly_the_purged_train_rows_and_scales_on_them_only(panel, fitted):
    _frame, out = fitted
    idx = train_rows(panel)
    assert out["metrics"] == {"loaded": 0.0, "n_features": 3.0, "n_rows": float(len(idx))}
    assert len(idx) < len(train_rows(panel, purge=False))
    model = out["signal"].estimator
    block = np.asarray(panel.features)[idx].astype(float)
    np.testing.assert_allclose(model.mean_, block.mean(axis=0), rtol=1e-12)
    np.testing.assert_allclose(model.scale_, block.std(axis=0), rtol=1e-12)
    everything = np.asarray(panel.features).astype(float)
    assert not np.allclose(model.mean_, everything.mean(axis=0), rtol=1e-6)
    scaled = ((block - model.mean_) / model.scale_).astype(np.float32)
    direct = LogisticRegression(C=0.5).fit(scaled, np.asarray(panel.label)[idx])
    np.testing.assert_allclose(model.coef_, direct.coef_, atol=1e-5)


def test_the_sidecar_is_an_ordinary_sklearn_artifact_plus_the_purge_and_the_panel(panel, fitted):
    _frame, out = fitted
    with open(out["artifact_path"] + ".json", encoding="utf-8") as handle:
        sidecar = json.load(handle)
    assert sidecar["purge"] == "e" and sidecar["panel"] == panel.manifest["identity"]
    assert sidecar["estimator"] == STANDARD and sidecar["n_rows"] == len(train_rows(panel))


def test_load_restores_the_model_and_refuses_another_purge(panel_dir, panel, fitted, tmp_path):
    _frame, out = fitted
    loaded = SklearnTableFit("model", fit_params(), mode="load", artifact=out["artifact_path"]).run(
        ctx(tmp_path, SPLITS), {})
    block = np.asarray(panel.features)[:50]
    np.testing.assert_array_equal(loaded["signal"].estimator.predict_proba(block),
                                  out["signal"].estimator.predict_proba(block))
    assert loaded["signal"].loaded and loaded["metrics"]["loaded"] == 1.0
    params = fit_params()
    del params["purge"]
    with pytest.raises(ValueError, match="purge: artifact carries 'e'"):
        SklearnTableFit("model", params, mode="load", artifact=out["artifact_path"]).run(ctx(tmp_path, SPLITS), {})


def test_the_record_path_reads_the_same_belief_from_the_saved_model(panel, fitted, rows):
    _frame, out = fitted
    record = next(row for row in rows if row["x0"] is not None and row["x0"] == row["x0"])
    vector = np.array([[record["x0"], record["x1"], float(record["b"])]], dtype=np.float32)
    assert out["signal"].predict(record) == pytest.approx(
        float(out["signal"].estimator.predict_proba(vector)[0, 1]), abs=1e-6)


def test_an_estimator_without_fit_inplace_is_fitted_on_the_raw_float32_matrix(panel_dir, panel, tmp_path):
    params = fit_params(estimator="tests.pipeline_libs.test_table_fit.Spy", estimator_params={}, seed=3,
                        features=["b", "x0"])
    out = SklearnTableFit("model", params).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    idx = train_rows(panel)
    assert SEEN == {"dtype": np.float32, "contiguous": True, "shape": (len(idx), 2)}
    direct = LogisticRegression(random_state=3).fit(np.asarray(panel.features)[idx][:, [2, 0]],
                                                    np.asarray(panel.label)[idx])
    np.testing.assert_allclose(out["signal"].estimator.coef_, direct.coef_, atol=1e-6)


def test_a_lightgbm_classifier_fits_through_the_same_node(panel_dir, panel, tmp_path):
    lightgbm = pytest.importorskip("lightgbm")
    knobs = {"n_estimators": 8, "num_leaves": 4, "verbose": -1, "n_jobs": 1}
    params = fit_params(estimator="lightgbm.LGBMClassifier", estimator_params=knobs, seed=0)
    out = SklearnTableFit("model", params).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    idx = train_rows(panel)
    direct = lightgbm.LGBMClassifier(random_state=0, **knobs).fit(
        np.asarray(panel.features)[idx], np.asarray(panel.label)[idx])
    block = np.asarray(panel.features)[val_rows(panel)]
    np.testing.assert_allclose(out["signal"].estimator.predict_proba(block), direct.predict_proba(block), atol=1e-12)


@pytest.mark.parametrize("over, message", [
    ({"label": ["y", "z"]}, "panel's one label"),
    ({"purge": ""}, "purge must be a non-empty"),
    ({"chunk_rows": 0}, "chunk_rows"),
    ({"surprise": 1}, "surprise"),
])
def test_fit_params_are_default_deny(over, message):
    problems = SklearnTableFit.validate_params(fit_params(**over))
    assert any(message in problem for problem in problems), problems


def test_fit_refusals_name_the_cause(panel_dir, tmp_path):
    assert SklearnTableFit("model", fit_params()).validate_inputs({"rows": []})
    with pytest.raises(ValueError, match="not the panel's label"):
        SklearnTableFit("model", fit_params(label="x1")).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    with pytest.raises(ValueError, match="no feature column"):
        SklearnTableFit("model", fit_params(features=["nope"])).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    early = TimeSplitConfig(train_end_ms=1, val_end_ms=2, test_end_ms=3)
    with pytest.raises(ValueError, match="holds no panel row"):
        SklearnTableFit("model", fit_params()).run(ctx(tmp_path, early), {"panel": panel_dir})


def test_the_parent_fit_still_reads_rows_and_writes_no_panel_fields(tmp_path):
    data = [{"a": float(i), "t": float(i % 2)} for i in range(20)]
    out = SklearnFit("m", {"estimator": "sklearn.linear_model.Ridge", "features": ["a"], "label": "t"}).run(
        ctx(tmp_path), {"rows": data})
    with open(out["artifact_path"] + ".json", encoding="utf-8") as handle:
        sidecar = json.load(handle)
    assert out["metrics"]["n_rows"] == 20.0 and "purge" not in sidecar and "panel" not in sidecar
    assert SklearnPredict("p", {"artifact": out["artifact_path"]}).run(ctx(tmp_path), {})["signal"].loaded


# -- the score ----------------------------------------------------------------------------------


def test_scores_equal_the_per_row_owners_on_the_masked_validation_rows(panel_dir, panel, fitted, tmp_path):
    frame, out = fitted
    node = TableBinaryScore("val", {"split": "val", "metrics": ["logloss", "brier", "auc"], "mask": "scored",
                                    "chunk_rows": 37})
    got = node.run(ctx(tmp_path, SPLITS, fold_index=2), {"panel": panel_dir, "signal": out["signal"]})
    idx = val_rows(panel, masked=True)
    assert 0 < len(idx) < len(val_rows(panel))
    beliefs = out["signal"].estimator.predict_proba(np.asarray(panel.features)[idx])[:, 1]
    labels = np.asarray(panel.label)[idx]
    logloss = np.mean([row_metrics.logloss(float(q), float(y)) for q, y in zip(beliefs, labels)])
    brier = np.mean([row_metrics.brier(float(q), float(y)) for q, y in zip(beliefs, labels)])
    metrics = got["metrics"]
    assert metrics["logloss"] == pytest.approx(logloss, rel=1e-12) and metrics["loss"] == metrics["logloss"]
    assert metrics["brier"] == pytest.approx(brier, rel=1e-12)
    assert metrics["auc"] == pytest.approx(roc_auc_score(labels, beliefs), rel=1e-12)
    assert metrics["n"] == float(len(idx)) and metrics["base_rate"] == pytest.approx(labels.mean())
    assert 0.3 < metrics["logloss"] < 0.69 and metrics["auc"] > 0.6          # the model learned x0

    table = pq.read_table(got["predictions_path"])
    assert table.column_names == ["row", "d", "e", "sym", "scored", "n", "y", "prediction", "fold"]
    np.testing.assert_array_equal(table["row"].to_numpy(), idx)
    np.testing.assert_allclose(table["prediction"].to_numpy(), beliefs, rtol=1e-12)
    assert table["d"].to_pylist()[0] == date(2023, 4, 1) and table["d"].type == table["e"].type
    assert set(table["sym"].to_pylist()) == set(GROUPS) and set(table["fold"].to_pylist()) == {2}
    assert set(table["scored"].to_pylist()) == {1}


def test_the_clip_is_the_metric_owners(panel):
    q, y = np.array([0.0, 1.0, 1e-9, 0.3]), np.array([1.0, 0.0, 0.0, 1.0])
    want = np.mean([row_metrics.logloss(float(a), float(b)) for a, b in zip(q, y)])
    assert BinaryScores.logloss(q, y) == pytest.approx(want, rel=1e-12)


def test_the_first_metric_is_the_loss_and_predictions_can_be_off(panel_dir, fitted, tmp_path):
    _frame, out = fitted
    got = TableBinaryScore("val", {"split": "val", "metrics": ["brier", "logloss"], "predictions": False}).run(
        ctx(tmp_path, SPLITS), {"panel": panel_dir, "signal": out["signal"]})
    assert got["metrics"]["loss"] == got["metrics"]["brier"] and got["predictions_path"] == ""
    assert not os.path.exists(tmp_path / "run" / "artifacts" / "val")


def test_the_train_score_reads_the_fitted_rows_or_refuses(panel_dir, panel, fitted, tmp_path):
    _frame, out = fitted
    inputs = {"panel": panel_dir, "signal": out["signal"]}
    got = TableBinaryScore("train", {"split": "train", "purge": "e"}).run(ctx(tmp_path, SPLITS), inputs)
    assert got["metrics"]["n"] == float(len(train_rows(panel)))
    with pytest.raises(ValueError, match="differs from the model's 'e'"):
        TableBinaryScore("train", {"split": "train"}).run(ctx(tmp_path, SPLITS), inputs)


def test_score_refusals_name_the_cause(panel_dir, fitted, tmp_path):
    _frame, out = fitted
    inputs = {"panel": panel_dir, "signal": out["signal"]}
    with pytest.raises(ValueError, match="fewer than min_rows"):
        TableBinaryScore("val", {"split": "val", "min_rows": 10 ** 6}).run(ctx(tmp_path, SPLITS), inputs)
    with pytest.raises(ValueError, match="fewer than min_rows=1"):
        TableBinaryScore("val", {"split": "val"}).run(
            ctx(tmp_path, TimeSplitConfig(train_end_ms=1, val_end_ms=2, test_end_ms=3)), inputs)
    with pytest.raises(ValueError, match="no key"):
        TableBinaryScore("val", {"split": "val", "mask": "nope"}).run(ctx(tmp_path, SPLITS), inputs)
    node = TableBinaryScore("val", {"split": "val"})
    assert len(node.validate_inputs({"panel": 3, "signal": object()})) == 2
    assert node.validate_inputs(inputs) == []


@pytest.mark.parametrize("params, message", [
    ({}, "split must be one of"),
    ({"split": "val", "metrics": "logloss"}, "metrics must be"),
    ({"split": "val", "metrics": ["logloss", "logloss"]}, "metrics must be"),
    ({"split": "val", "metrics": ["rmse"]}, "metrics must be"),
    ({"split": "val", "purge": "e"}, "purge narrows the train split only"),
    ({"split": "val", "predictions": "yes"}, "predictions must be a bool"),
    ({"split": "val", "min_rows": 0}, "min_rows"),
    ({"split": "val", "surprise": 1}, "surprise"),
])
def test_score_params_are_default_deny(params, message):
    problems = TableBinaryScore.validate_params(params)
    assert any(message in problem for problem in problems), problems


# -- the score: no metric, and carried feature columns (ADR-0342 amendment 1, item 4) -------------


def test_an_empty_metric_list_writes_the_predictions_and_reports_n_only(panel_dir, panel, fitted, tmp_path):
    _frame, out = fitted
    assert TableBinaryScore.validate_params({"split": "val", "metrics": []}) == []
    got = TableBinaryScore("val", {"split": "val", "metrics": [], "mask": "scored"}).run(
        ctx(tmp_path, SPLITS), {"panel": panel_dir, "signal": out["signal"]})
    idx = val_rows(panel, masked=True)
    assert got["metrics"] == {"n": float(len(idx))}
    table = pq.read_table(got["predictions_path"])
    np.testing.assert_array_equal(table["row"].to_numpy(), idx)
    beliefs = out["signal"].estimator.predict_proba(np.asarray(panel.features)[idx])[:, 1]
    np.testing.assert_allclose(table["prediction"].to_numpy(), beliefs, rtol=1e-12)


def test_carry_copies_panel_feature_columns_beside_the_predictions(panel_dir, panel, fitted, tmp_path):
    _frame, out = fitted
    inputs = {"panel": panel_dir, "signal": out["signal"]}
    plain = TableBinaryScore("val", {"split": "val", "mask": "scored"}).run(
        ctx(tmp_path / "a", SPLITS, fold_index=1), inputs)
    carried = TableBinaryScore("val", {"split": "val", "mask": "scored", "carry": ["x1", "b"]}).run(
        ctx(tmp_path / "b", SPLITS, fold_index=1), inputs)
    assert carried["metrics"] == plain["metrics"]
    before, after = pq.read_table(plain["predictions_path"]), pq.read_table(carried["predictions_path"])
    assert after.column_names == before.column_names + ["x1", "b"]
    assert after.select(before.column_names).equals(before)
    idx = val_rows(panel, masked=True)
    features = np.asarray(panel.features)
    np.testing.assert_array_equal(after["x1"].to_numpy(), features[idx, 1])
    np.testing.assert_array_equal(after["b"].to_numpy(), features[idx, 2])


def test_without_carry_the_predictions_file_is_unchanged_byte_for_byte(panel_dir, fitted, tmp_path):
    _frame, out = fitted
    inputs = {"panel": panel_dir, "signal": out["signal"]}
    first = TableBinaryScore("val", {"split": "val"}).run(ctx(tmp_path / "a", SPLITS), inputs)
    second = TableBinaryScore("val", {"split": "val"}).run(ctx(tmp_path / "b", SPLITS), inputs)
    with open(first["predictions_path"], "rb") as one, open(second["predictions_path"], "rb") as two:
        assert one.read() == two.read()
    assert pq.read_table(first["predictions_path"]).column_names == ["row", "d", "e", "sym", "scored", "n", "y",
                                                                     "prediction"]


@pytest.mark.parametrize("carry, message", [
    (["nope"], "no feature column"),
    (["x0", "nope"], "no feature column"),
])
def test_carry_of_an_unknown_column_refuses_before_writing(panel_dir, fitted, tmp_path, carry, message):
    _frame, out = fitted
    with pytest.raises(ValueError, match=message):
        TableBinaryScore("val", {"split": "val", "carry": carry}).run(
            ctx(tmp_path, SPLITS), {"panel": panel_dir, "signal": out["signal"]})
    assert not os.path.exists(tmp_path / "run" / "artifacts" / "val" / "predictions.parquet")


def test_carry_colliding_with_a_predictions_column_refuses(source, fitted, tmp_path):
    from dskit.pipeline.libs.table_panel import TablePanelBuild

    _frame, out = fitted
    for name in ("prediction", "row", "fold"):
        renamed = dict(source, columns=dict(source["columns"], junk=name))
        built = TablePanelBuild("panel", build_params(renamed, tmp_path / name, features=["x0", "x1", "b", name])).run(
            ctx(tmp_path), {})
        inputs = {"panel": built["panel"], "signal": out["signal"]}
        TableBinaryScore("val", {"split": "val", "carry": ["x1"]}).run(ctx(tmp_path / f"ok-{name}", SPLITS), inputs)
        with pytest.raises(ValueError, match=rf"carry column\(s\) \['{name}'\] collide"):
            TableBinaryScore("val", {"split": "val", "carry": [name]}).run(ctx(tmp_path / name, SPLITS), inputs)
        assert not os.path.exists(tmp_path / name / "run" / "artifacts" / "val" / "predictions.parquet")


@pytest.mark.parametrize("params, message", [
    ({"split": "val", "carry": []}, "carry must be"),
    ({"split": "val", "carry": "x1"}, "carry must be"),
    ({"split": "val", "carry": ["x1", "x1"]}, "carry must be"),
    ({"split": "val", "carry": ["x1", ""]}, "carry must be"),
    ({"split": "val", "carry": ["x1"], "predictions": False}, "carry needs predictions"),
])
def test_carry_params_are_checked(params, message):
    problems = TableBinaryScore.validate_params(params)
    assert any(message in problem for problem in problems), problems
    assert TableBinaryScore.validate_params({"split": "val", "carry": ["x1", "b"]}) == []


@pytest.mark.parametrize("over", [{"metrics": []}, {"carry": ["x1"]}, {"carry": ["b"]}, {"carry": ["x1", "b"]}])
def test_metrics_and_carry_move_the_document_identity(over):
    def digest(params):
        return PipelineDocument.from_obj({"name": "s", "pipeline": {"s": {
            "uses": f"{LIB}.table_fit:TableBinaryScore", "params": params}},
            "splits": {"kind": "time", "train_end_ms": 1, "val_end_ms": 2, "test_end_ms": 3}}).hash

    assert digest(dict({"split": "val"}, **over)) != digest({"split": "val"})
    assert digest({"split": "val", "carry": ["x1", "b"]}) != digest({"split": "val", "carry": ["b", "x1"]})


# -- end to end: the unchanged runners ------------------------------------------------------------


def pipeline(source, panels):
    """Build, fit, and score train and validation: the node map both runners execute."""
    return {
        "data": {"uses": f"{LIB}.table_panel:TablePanelBuild", "params": build_params(source, panels)},
        "model": {"uses": f"{LIB}.table_fit:SklearnTableFit", "inputs": {"panel": "$data.panel"},
                  "params": fit_params()},
        "val_score": {"uses": f"{LIB}.table_fit:TableBinaryScore",
                      "inputs": {"panel": "$data.panel", "signal": "$model.signal"},
                      "params": {"split": "val", "metrics": ["logloss", "brier"], "mask": "scored"}},
        "train_score": {"uses": f"{LIB}.table_fit:TableBinaryScore",
                        "inputs": {"panel": "$data.panel", "signal": "$model.signal"},
                        "params": {"split": "train", "purge": "e", "mask": "scored", "predictions": False}},
    }


@pytest.fixture(scope="module")
def walk(source, tmp_path_factory):
    doc = PipelineDocument.from_obj({
        "name": "tablefit", "pipeline": pipeline(source, str(tmp_path_factory.mktemp("panels"))),
        "outputs": {"run_root": str(tmp_path_factory.mktemp("runs"))},
        "walkforward": {"objective": "$val_score.metrics.loss", "val_days": VAL_DAYS,
                        "embargo_days": EMBARGO, "folds": FOLDS, "select": "min"}})
    return run_walk_forward(doc, asof="2026-01-01")


def test_a_walk_forward_scores_every_fold_and_its_aggregate_is_the_fold_mean(walk, panel):
    assert walk.state == "ran" and [fold["cutoff"] for fold in walk.folds] == FOLDS
    scores = []
    for number, fold in enumerate(walk.folds):
        cut = ms(date.fromisoformat(fold["cutoff"]))
        table = pq.read_table(os.path.join(fold["run_dir"], "artifacts", "val_score", "predictions.parquet"))
        stamps = np.array([ms(day) for day in table["d"].to_pylist()])
        assert stamps.min() == cut and stamps.max() == cut + (VAL_DAYS - 1) * DAY_MS
        assert set(table["fold"].to_pylist()) == {number} and set(table["scored"].to_pylist()) == {1}
        beliefs, labels = table["prediction"].to_numpy(), table["y"].to_numpy()
        scores.append(np.mean([row_metrics.logloss(float(q), float(y)) for q, y in zip(beliefs, labels)]))
        assert fold["score"] == pytest.approx(scores[-1], rel=1e-12)
        with open(os.path.join(fold["run_dir"], "artifacts", "model", "model.joblib.json"), encoding="utf-8") as fh:
            fitted_rows = json.load(fh)["n_rows"]
        end = cut - EMBARGO * DAY_MS
        want = int(((np.asarray(panel.time) < end) & (np.asarray(panel.column("e")) < end)).sum())
        assert fitted_rows == want > 0
    assert walk.aggregate["mean"] == pytest.approx(np.mean(scores), rel=1e-12)
    with open(os.path.join(walk.summary_dir, "walkforward.json"), encoding="utf-8") as handle:
        assert json.load(handle)["aggregate"]["mean"] == pytest.approx(np.mean(scores), rel=1e-12)


def test_the_folds_expand_and_share_one_panel_build(walk):
    fitted_rows, panels = [], set()
    for fold in walk.folds:
        with open(os.path.join(fold["run_dir"], "artifacts", "model", "model.joblib.json"), encoding="utf-8") as fh:
            sidecar = json.load(fh)
        fitted_rows.append(sidecar["n_rows"])
        panels.add(sidecar["panel"])
    assert fitted_rows == sorted(fitted_rows) and len(set(fitted_rows)) == len(FOLDS) and len(panels) == 1


def test_a_final_refit_scores_a_later_window_through_run(source, panel, tmp_path):
    end = ms(date(2023, 5, 1)) - 1
    doc = PipelineDocument.from_obj({
        "name": "tablefit-final", "pipeline": pipeline(source, str(tmp_path / "panels")),
        "outputs": {"run_root": str(tmp_path / "runs")},
        "splits": {"kind": "time", "train_end_ms": end, "val_end_ms": end + 40 * DAY_MS,
                   "test_end_ms": end + 40 * DAY_MS + 1}})
    result = run_document(doc, asof="2026-01-01")
    assert result.state == "ran", result.error
    time, expiry = np.asarray(panel.time), np.asarray(panel.column("e"))
    assert result.outputs["model"]["metrics"]["n_rows"] == float(((time <= end) & (expiry <= end)).sum())
    scored = np.asarray(panel.column("scored")) != 0
    assert result.outputs["val_score"]["metrics"]["n"] == float(
        ((time > end) & (time <= end + 40 * DAY_MS) & scored).sum())
    assert result.outputs["train_score"]["metrics"]["loss"] > 0.0
    assert TablePanel.open(result.outputs["data"]["panel"]).manifest["identity"] == panel.manifest["identity"]


def test_the_node_fits_through_fit_inplace_and_leaves_the_matrix_standardized(panel_dir, tmp_path):
    SEEN.clear()
    params = fit_params(estimator="tests.pipeline_libs.test_table_fit.InplaceSpy")
    SklearnTableFit("model", params).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    assert SEEN["door"] == "fit_inplace" and SEEN["dtype"] == np.float32
    np.testing.assert_allclose(SEEN["column_means"], 0.0, atol=1e-5)      # the float32 matrix was overwritten


def test_a_label_that_is_not_binary_refuses_the_score(source, fitted, tmp_path):
    from dskit.pipeline.libs.table_panel import TablePanelBuild

    _frame, out = fitted
    odd = TablePanelBuild("panel", build_params(source, tmp_path / "p", label="x1", features=["x0", "y", "b"])).run(
        ctx(tmp_path), {})
    signal = type("Signal", (), {"estimator": out["signal"].estimator, "features": ("x0", "y", "b"),
                                 "artifact_path": ""})()
    with pytest.raises(ValueError, match="exactly 0 or 1"):
        TableBinaryScore("val", {"split": "val"}).run(ctx(tmp_path, SPLITS), {"panel": odd["panel"], "signal": signal})


def test_a_pinned_model_loads_through_a_document_and_scores_the_same(source, tmp_path):
    panels, runs = str(tmp_path / "panels"), str(tmp_path / "runs")
    splits = {"kind": "time", "train_end_ms": SPLITS.train_end_ms, "val_start_ms": SPLITS.val_start_ms,
              "val_end_ms": SPLITS.val_end_ms, "test_end_ms": SPLITS.test_end_ms}
    nodes = pipeline(source, panels)
    first = run_document(PipelineDocument.from_obj(
        {"name": "tablefit-train", "pipeline": nodes, "outputs": {"run_root": runs}, "splits": splits}),
        asof="2026-01-01")
    assert first.state == "ran", first.error
    nodes = pipeline(source, panels)
    nodes["model"].update(mode="load", artifact=first.outputs["model"]["artifact_path"])
    again = run_document(PipelineDocument.from_obj(
        {"name": "tablefit-load", "pipeline": nodes, "outputs": {"run_root": runs}, "splits": splits}),
        asof="2026-01-01")
    assert again.state == "ran", again.error
    assert again.outputs["model"]["metrics"]["loaded"] == 1.0
    assert again.outputs["val_score"]["metrics"] == first.outputs["val_score"]["metrics"]


def test_auc_on_one_class_refuses_instead_of_reporting_nan():
    with pytest.raises(ValueError, match="auc is undefined"):
        BinaryScores.auc(np.array([0.2, 0.4]), np.array([0.0, 0.0]))
    assert BinaryScores.auc(np.array([0.2, 0.4]), np.array([0.0, 1.0])) == 1.0


# -- the seeded fit sample (ADR-0342 amendment 1, item 3) --------------------------------------------

SAMPLE = {"fraction": 0.4, "seed": 20261208}


class Recorder(LogisticRegression):
    """A logistic regression that keeps a copy of the matrix and labels it was fitted on."""

    def fit(self, matrix, labels):
        SEEN.update(matrix=np.array(matrix), labels=np.array(labels))
        return super().fit(matrix, labels)


def sampled_rows(panel, sample=SAMPLE, splits=SPLITS):
    """The documented rule restated with numpy: the purged train rows whose one draw is below the fraction."""
    draw = np.random.default_rng(sample["seed"]).random(len(panel.time))
    idx = train_rows(panel, splits)
    return idx[draw[idx] < sample["fraction"]]


@pytest.fixture(scope="module")
def sampled(panel_dir, tmp_path_factory):
    params = fit_params(estimator="tests.pipeline_libs.test_table_fit.Recorder", estimator_params={}, sample=SAMPLE)
    SEEN.clear()
    out = SklearnTableFit("model", params).run(ctx(tmp_path_factory.mktemp("sampled"), SPLITS), {"panel": panel_dir})
    return params, out, dict(SEEN)


def test_a_sampled_fit_reads_exactly_the_rows_the_documented_rule_selects(panel, sampled):
    _params, out, seen = sampled
    idx = sampled_rows(panel)
    assert 0 < len(idx) < len(train_rows(panel)) and out["metrics"]["n_rows"] == float(len(idx))
    np.testing.assert_array_equal(seen["matrix"], np.asarray(panel.features)[idx])
    np.testing.assert_array_equal(seen["labels"], np.asarray(panel.label)[idx])


def test_the_sidecar_records_the_sample_and_an_unsampled_sidecar_has_no_sample_field(sampled, fitted):
    _params, out, _seen = sampled
    with open(out["artifact_path"] + ".json", encoding="utf-8") as handle:
        assert json.load(handle)["sample"] == SAMPLE
    with open(fitted[1]["artifact_path"] + ".json", encoding="utf-8") as handle:
        assert "sample" not in json.load(handle)


def test_a_load_with_another_sample_refuses(sampled, fitted, tmp_path):
    params, out, _seen = sampled
    loaded = SklearnTableFit("model", params, mode="load", artifact=out["artifact_path"]).run(ctx(tmp_path, SPLITS), {})
    assert loaded["metrics"]["loaded"] == 1.0
    for other in ({"fraction": 0.5, "seed": SAMPLE["seed"]}, {"fraction": SAMPLE["fraction"], "seed": 1}):
        with pytest.raises(ValueError, match="sample: artifact carries"):
            SklearnTableFit("model", dict(params, sample=other), mode="load", artifact=out["artifact_path"]).run(
                ctx(tmp_path, SPLITS), {})
    bare = {k: v for k, v in params.items() if k != "sample"}
    with pytest.raises(ValueError, match="sample: artifact carries"):
        SklearnTableFit("model", bare, mode="load", artifact=out["artifact_path"]).run(ctx(tmp_path, SPLITS), {})
    with pytest.raises(ValueError, match="sample: artifact carries None"):
        SklearnTableFit("model", fit_params(sample=SAMPLE), mode="load", artifact=fitted[1]["artifact_path"]).run(
            ctx(tmp_path, SPLITS), {})


def test_a_train_score_of_a_sampled_fit_refuses_and_other_splits_score(panel_dir, sampled, tmp_path):
    _params, out, _seen = sampled
    inputs = {"panel": panel_dir, "signal": out["signal"]}
    with pytest.raises(ValueError, match="sampled"):
        TableBinaryScore("train", {"split": "train", "purge": "e"}).run(ctx(tmp_path, SPLITS), inputs)
    got = TableBinaryScore("val", {"split": "val", "predictions": False}).run(ctx(tmp_path, SPLITS), inputs)
    assert got["metrics"]["n"] > 0


@pytest.mark.parametrize("sample", [{"fraction": 0, "seed": 1}, {"fraction": 0.5}, {"fraction": 0.5, "seed": 1, "x": 1},
                                    {"fraction": 0.5, "seed": "1"}, "0.5"])
def test_a_malformed_sample_is_a_plan_problem(sample):
    problems = SklearnTableFit.validate_params(fit_params(sample=sample))
    assert any("sample" in problem for problem in problems), problems
    assert SklearnTableFit.validate_params(fit_params(sample=SAMPLE)) == []


def test_the_sample_moves_the_document_identity(source, tmp_path):
    def doc(**over):
        nodes = pipeline(source, str(tmp_path / "panels"))
        nodes["model"]["params"].update(over)
        splits = {"kind": "time", "train_end_ms": SPLITS.train_end_ms, "val_start_ms": SPLITS.val_start_ms,
                  "val_end_ms": SPLITS.val_end_ms, "test_end_ms": SPLITS.test_end_ms}
        return PipelineDocument.from_obj({"name": "tablefit", "pipeline": nodes, "splits": splits,
                                          "outputs": {"run_root": str(tmp_path / "runs")}})

    base = doc().hash
    assert doc(sample=SAMPLE).hash != base
    assert doc(sample=dict(SAMPLE, seed=1)).hash != doc(sample=SAMPLE).hash
    assert doc(sample=dict(SAMPLE, fraction=0.5)).hash != doc(sample=SAMPLE).hash


# -- feature names and the offset classifier through the panel nodes (ADR-0342 amendment 1, item 2) ----


def test_the_table_fit_forwards_feature_names_only_where_fit_declares_them(panel_dir, tmp_path):
    from tests.pipeline_libs import test_sklearn as sibling

    for estimator, want in (("_DeclaresNames", {"feature_names": ["x1", "b"]}), ("_OnlyVarKwargs", {})):
        sibling.SEEN_FIT_KWARGS.clear()
        params = fit_params(estimator=f"tests.pipeline_libs.test_sklearn.{estimator}", estimator_params={},
                            features=["x1", "b"], predict_method="predict")
        SklearnTableFit("model", params).run(ctx(tmp_path / estimator, SPLITS), {"panel": panel_dir})
        assert sibling.SEEN_FIT_KWARGS == [want]


def test_an_offset_classifier_fits_on_a_sample_and_scores_through_the_panel_nodes(panel_dir, panel, tmp_path):
    lightgbm = pytest.importorskip("lightgbm")
    from scipy.special import expit

    knobs = {"n_estimators": 8, "num_leaves": 4, "min_child_samples": 5, "verbose": -1, "n_jobs": 1,
             "random_state": 0}
    wrapper = {"estimator": "lightgbm.LGBMClassifier", "estimator_params": knobs, "fit_offset": "x0",
               "predict_offset": "x0", "share_by": "b", "shares": {"0": 0.0, "1": 1.0},
               "fit_keyword": "init_score", "predict_keywords": {"raw_score": True}}
    params = fit_params(estimator=f"{LIB}.sklearn.OffsetClassifier", estimator_params=wrapper, sample=SAMPLE)
    out = SklearnTableFit("model", params).run(ctx(tmp_path, SPLITS), {"panel": panel_dir})
    features = np.asarray(panel.features)                  # columns x0, x1, b
    idx = sampled_rows(panel)
    assert out["metrics"]["n_rows"] == float(len(idx))
    direct = lightgbm.LGBMClassifier(**knobs).fit(features[idx][:, [1, 2]], np.asarray(panel.label)[idx],
                                                  init_score=features[idx, 0].astype(np.float64))
    got = TableBinaryScore("val", {"split": "val", "metrics": ["logloss"]}).run(
        ctx(tmp_path, SPLITS), {"panel": panel_dir, "signal": out["signal"]})
    table = pq.read_table(got["predictions_path"])
    rows = table["row"].to_numpy()
    np.testing.assert_array_equal(rows, val_rows(panel))
    raw = direct.predict(features[rows][:, [1, 2]], raw_score=True)
    np.testing.assert_allclose(out["signal"].estimator.estimator_.predict(features[rows][:, [1, 2]], raw_score=True),
                               raw, rtol=0, atol=1e-12)
    offset, share = features[rows, 0].astype(np.float64), features[rows, 2].astype(np.float64)
    beliefs = table["prediction"].to_numpy()
    np.testing.assert_allclose(beliefs, expit(offset + share * raw), rtol=0, atol=1e-15)
    zero = share == 0.0
    assert zero.any() and (~zero).any()
    np.testing.assert_array_equal(beliefs[zero], expit(offset[zero]))


# -- the paired score (ADR-0342 amendment 1, item 5) ----------------------------------------------

PAIRED_BOUNDS = {"d": {"end_before": "2023-01-01"}, "e": {"end_before": "2024-01-01"}}
PERIOD_SIZES = {"2021": 360, "2022": 90}             # unequal on purpose: the equal-period mean is not the pooled one
PERIOD_WEEKS = {"2021": range(0, 12), "2022": range(9, 16)}   # weeks 9, 10, 11 hold rows of both periods


def paired_rows(label, seed, late=0, n=None, weeks=None):
    """Synthetic predictions of one period: two probabilities, a 0/1 label, a week cluster, a side and two dates."""
    rng = np.random.default_rng(seed)
    n, year = PERIOD_SIZES[label] if n is None else n, int(label)
    weeks = rng.choice(np.array(PERIOD_WEEKS[label] if weeks is None else weeks), n)
    quote = [date(year, 1, 1) + timedelta(days=int(day)) for day in rng.integers(0, 365, n)]
    score = rng.normal(size=n)
    y = (rng.random(n) < 1.0 / (1.0 + np.exp(-score))).astype(np.int8)
    p = 1.0 / (1.0 + np.exp(-(score + rng.normal(0.0, 0.8, n))))
    r = 1.0 / (1.0 + np.exp(-(0.6 * score + 0.1 * weeks / 16)))
    frame = {"d": quote, "e": [day + timedelta(days=20) for day in quote],
             "wk": weeks.astype(np.int64), "side": rng.choice(np.array(["c", "p"]), n), "y": y.astype(float),
             "p": p, "r": r}
    for _ in range(late):                                                   # rows the bounds must exclude
        for key, value in (("d", date(2023, 3, 1)), ("e", date(2023, 3, 21)), ("wk", 99), ("side", "c"),
                           ("y", 1.0), ("p", 0.5), ("r", 0.5)):
            frame[key] = list(frame[key]) + [value]
    return frame


def write_paired(folder, frames, side_type=None):
    """Write each period's frame as one Parquet file (small row groups); return label -> path."""
    os.makedirs(folder, exist_ok=True)
    paths = {}
    for label, frame in frames.items():
        table = pa.table({key: pa.array(list(value), type=pa.date32()) if key in ("d", "e")
                          else pa.array(list(value) if not isinstance(value, np.ndarray) else value)
                          for key, value in frame.items()})
        if side_type is not None:
            table = table.set_column(table.schema.get_field_index("side"), "side", table["side"].cast(side_type))
        paths[label] = str(folder / f"{label}.parquet")
        pq.write_table(table, paths[label], row_group_size=64)
    return paths




@pytest.fixture(scope="module")
def paired(tmp_path_factory):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    return frames, write_paired(tmp_path_factory.mktemp("paired"), frames)


def paired_params(files, **over):
    params = {"files": files, "prediction": "p", "reference": "r", "label": "y", "cluster": "wk",
              "read_bounds": PAIRED_BOUNDS}
    params.update(over)
    return params


def restated(frames, keep=None):
    """The per-row deltas restated with the per-row metric owner, one pandas frame over every period."""
    import pandas as pd

    parts = []
    for label, frame in frames.items():
        part = pd.DataFrame({key: list(value) for key, value in frame.items()})
        part["period"] = label
        parts.append(part)
    rows = pd.concat(parts, ignore_index=True)
    rows = rows[rows["d"] < date(2023, 1, 1)]
    if keep is not None:
        rows = rows[keep(rows)]
    rows["lp"] = [row_metrics.logloss(float(q), float(y)) for q, y in zip(rows["p"], rows["y"])]
    rows["lr"] = [row_metrics.logloss(float(q), float(y)) for q, y in zip(rows["r"], rows["y"])]
    rows["delta"] = rows["lp"] - rows["lr"]
    return rows


def clustered(rows, weight):
    """Linearized clustered SE: sqrt(G/(G-1) * sum over clusters of (sum weight * (d - period mean))^2)."""
    centred = rows["delta"] - rows.groupby("period")["delta"].transform("mean")
    sums = (weight * centred).groupby(rows["wk"]).sum()
    count = len(sums)
    return float(np.sqrt(count / (count - 1) * (sums ** 2).sum())) if count > 1 else None


def test_paired_score_equals_an_independent_recomputation(paired, tmp_path):
    frames, files = paired
    got = PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path), {})
    report = got["report"]
    rows = restated(frames)
    for label, part in rows.groupby("period"):
        cell = report["all"]["periods"][label]
        assert cell["n"] == len(part) == PERIOD_SIZES[label]
        assert cell["clusters"] == part["wk"].nunique()
        assert cell["logloss_prediction"] == pytest.approx(part["lp"].mean(), rel=1e-12)
        assert cell["logloss_reference"] == pytest.approx(part["lr"].mean(), rel=1e-12)
        assert cell["delta"] == pytest.approx(part["delta"].mean(), rel=1e-12, abs=1e-15)
        assert cell["se"] == pytest.approx(clustered(part, 1.0 / len(part)), rel=1e-10)
        assert cell["t"] == pytest.approx(cell["delta"] / cell["se"], rel=1e-12)
    sizes = rows["period"].map(rows["period"].value_counts())
    equal = rows.groupby("period")["delta"].mean().mean()
    pooled = rows["delta"].mean()
    mean = report["all"]["mean"]
    assert abs(equal - pooled) > 1e-3                                        # the two means are told apart
    assert mean["delta"] == pytest.approx(equal, rel=1e-12) and got["metrics"]["delta"] == mean["delta"]
    assert mean["se"] == pytest.approx(clustered(rows, 1.0 / (len(PERIOD_SIZES) * sizes)), rel=1e-10)
    assert mean["clusters"] == rows["wk"].nunique() < sum(part["wk"].nunique() for _, part in rows.groupby("period"))
    assert mean["n"] == len(rows) and mean["periods"] == 2 and got["metrics"]["n"] == float(len(rows))
    assert mean["logloss_prediction"] == pytest.approx(rows.groupby("period")["lp"].mean().mean(), rel=1e-12)
    assert mean["logloss_reference"] == pytest.approx(rows.groupby("period")["lr"].mean().mean(), rel=1e-12)
    naive = clustered(rows.assign(period="all"), 1.0 / len(rows))
    assert mean["se"] != pytest.approx(naive, rel=1e-3)                      # not the pooled-mean error


def test_one_period_error_is_the_cluster_bootstrap_t_owners(paired, tmp_path):
    from dskit.pipeline.stats import cluster_bootstrap_t

    frames, files = paired
    got = PairedBinaryScore("paired", paired_params({"2021": files["2021"]})).run(ctx(tmp_path), {})
    rows = restated({"2021": frames["2021"]})
    scores = {str(week): list(part["delta"]) for week, part in rows.groupby("wk")}
    owner = cluster_bootstrap_t(scores, 1, 0)
    assert got["report"]["all"]["mean"]["se"] == pytest.approx(owner["se"], rel=1e-10)
    assert got["report"]["all"]["periods"]["2021"]["se"] == pytest.approx(owner["se"], rel=1e-10)
    assert got["report"]["all"]["mean"]["delta"] == pytest.approx(owner["mean"], rel=1e-12)


@pytest.mark.parametrize("side_type", [None, pa.dictionary(pa.int32(), pa.string())])
def test_by_repeats_every_number_per_value(paired, tmp_path, side_type):
    frames, files = paired
    if side_type is not None:
        files = write_paired(tmp_path / "dict", frames, side_type)
    report = PairedBinaryScore("paired", paired_params(files, by="side")).run(ctx(tmp_path), {})["report"]
    assert sorted(report["by"]) == ["c", "p"]
    for value in ("c", "p"):
        rows = restated(frames, keep=lambda frame, value=value: frame["side"] == value)
        sizes = rows["period"].map(rows["period"].value_counts())
        cell = report["by"][value]
        assert cell["mean"]["delta"] == pytest.approx(rows.groupby("period")["delta"].mean().mean(), rel=1e-12)
        assert cell["mean"]["se"] == pytest.approx(clustered(rows, 1.0 / (2 * sizes)), rel=1e-10)
        assert cell["mean"]["n"] == len(rows)
        for label, part in rows.groupby("period"):
            assert cell["periods"][label]["n"] == len(part)
            assert cell["periods"][label]["delta"] == pytest.approx(part["delta"].mean(), rel=1e-12)


def test_quarters_report_the_worst_and_the_count_above_zero(paired, tmp_path):
    frames, files = paired
    report = PairedBinaryScore("paired", paired_params(files, quarters_of="d", by="side")).run(
        ctx(tmp_path), {})["report"]
    for scope, keep in (("all", None), ("c", lambda frame: frame["side"] == "c")):
        rows = restated(frames, keep=keep)
        label = rows["d"].map(lambda day: f"{day.year}Q{(day.month - 1) // 3 + 1}")
        means = rows.groupby(label)["delta"].mean()
        cell = report["all"] if scope == "all" else report["by"][scope]
        assert sorted(cell["quarters"]) == sorted(means.index) and len(means) == 8
        for quarter, value in means.items():
            assert cell["quarters"][quarter]["delta"] == pytest.approx(value, rel=1e-12)
            assert cell["quarters"][quarter]["n"] == int((label == quarter).sum())
        assert cell["worst_quarter"]["quarter"] == means.idxmax()
        assert cell["worst_quarter"]["delta"] == pytest.approx(means.max(), rel=1e-12)
        assert cell["quarters_above_zero"] == int((means > 0).sum()) and cell["n_quarters"] == 8
    plain = PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path / "q"), {})["report"]
    assert "quarters" not in plain["all"] and "by" not in plain


def test_every_quarter_scope_carries_the_quarter_test_of_its_deltas(paired, tmp_path):
    import statistics

    from dskit.pipeline.stats import sign_flip_test

    frames, files = paired
    got = PairedBinaryScore("paired", paired_params(files, quarters_of="d", by="side")).run(ctx(tmp_path), {})
    report = got["report"]
    scopes = [report["all"]] + [report["by"][value] for value in ("c", "p")]
    assert sorted(report["by"]) == ["c", "p"]
    for cell in scopes:
        deltas = [quarter["delta"] for quarter in cell["quarters"].values()]
        test = cell["quarter_test"]
        assert test == sign_flip_test(deltas)                                # the stats owner's numbers, not a copy
        assert test["n"] == cell["n_quarters"] == 8 and test["df"] == 7
        assert test["mean"] == pytest.approx(statistics.fmean(deltas), rel=1e-12)
        assert test["sd"] == pytest.approx(statistics.stdev(deltas), rel=1e-12)
        assert test["t"] == pytest.approx(test["mean"] / (test["sd"] / 8 ** 0.5), rel=1e-12)
        assert 0.0 < test["sign_flip_p"] <= 1.0 and test["sign_flip_note"] is None
    json.dumps(report, allow_nan=False)                                      # serializable, no NaN


def test_a_one_quarter_scope_carries_a_p_of_one_and_no_t(paired, tmp_path):
    frames, files = paired
    bounds = {"d": {"end_before": "2021-04-01"}, "e": {"end_before": "2024-01-01"}}
    report = PairedBinaryScore("paired", paired_params({"2021": files["2021"]}, quarters_of="d",
                                                       read_bounds=bounds)).run(ctx(tmp_path), {})["report"]
    assert list(report["all"]["quarters"]) == ["2021Q1"]
    test = report["all"]["quarter_test"]
    assert test["n"] == 1 and test["mean"] == report["all"]["quarters"]["2021Q1"]["delta"]
    assert test["sd"] is None and test["t"] is None and test["df"] is None
    assert test["sign_flip_p"] == 1.0 and test["sign_flip_note"] is None


def test_the_quarter_test_leaves_every_existing_output_unchanged(paired, tmp_path):
    frames, files = paired
    quartered = PairedBinaryScore("paired", paired_params(files, quarters_of="d", by="side")).run(ctx(tmp_path), {})
    plain = PairedBinaryScore("paired", paired_params(files, by="side")).run(ctx(tmp_path / "p"), {})
    assert quartered["metrics"] == plain["metrics"]
    added = {"quarters", "worst_quarter", "quarters_above_zero", "n_quarters", "quarter_test"}
    for value in (None, "c", "p"):
        cell = quartered["report"]["all"] if value is None else quartered["report"]["by"][value]
        base = plain["report"]["all"] if value is None else plain["report"]["by"][value]
        assert set(cell) == set(base) | added
        assert {key: cell[key] for key in base} == base


def test_rows_outside_the_read_bounds_never_count(tmp_path):
    frames = {label: paired_rows(label, seed, late=5) for seed, label in enumerate(PERIOD_SIZES)}
    files = write_paired(tmp_path / "late", frames)
    report = PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path), {})["report"]
    assert {label: cell["n"] for label, cell in report["all"]["periods"].items()} == PERIOD_SIZES
    unbounded = paired_params(files, read_bounds={"d": {"end_before": "2024-01-01"},
                                                  "e": {"end_before": "2024-01-01"}})
    wide = PairedBinaryScore("paired", unbounded).run(ctx(tmp_path / "w"), {})["report"]
    assert wide["all"]["periods"]["2021"]["n"] == PERIOD_SIZES["2021"] + 5


def test_a_projected_date_without_a_bound_refuses_before_any_read(paired, tmp_path, monkeypatch):
    from dskit.pipeline.libs import parquet as parquet_pack

    _frames, files = paired
    monkeypatch.setattr(parquet_pack.DateBoundedParquet, "read",
                        lambda self: (_ for _ in ()).throw(AssertionError("read before the refusal")))
    for over in ({"cluster": "e", "read_bounds": {"d": {"end_before": "2023-01-01"}}},
                 {"quarters_of": "d", "read_bounds": {"e": {"end_before": "2024-01-01"}}}):
        with pytest.raises(ValueError, match="no read_bounds entry covers"):
            PairedBinaryScore("paired", paired_params(files, **over)).run(ctx(tmp_path), {})


def poisoned(tmp_path, column, at, value):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    for row in at:
        values = list(frames["2022"][column])
        values[row] = value
        frames["2022"][column] = values
    return write_paired(tmp_path / f"{column}-{len(at)}", frames)


@pytest.mark.parametrize("column, value, message", [
    ("p", None, "2 row(s) with a null or NaN 'p'"),
    ("p", float("nan"), "2 row(s) with a null or NaN 'p'"),
    ("r", None, "2 row(s) with a null or NaN 'r'"),
    ("y", None, "2 row(s) with a null or NaN 'y'"),
    ("wk", None, "2 row(s) with a null 'wk'"),
    ("p", 1.5, "2 row(s) whose 'p' is outside [0, 1]"),
    ("r", -0.1, "2 row(s) whose 'r' is outside [0, 1]"),
    ("y", 0.5, "2 row(s) whose 'y' is not 0 or 1"),
])
def test_unscoreable_rows_refuse_with_a_count(tmp_path, column, value, message):
    files = poisoned(tmp_path, column, (3, 40), value)
    with pytest.raises(ValueError, match=re.escape(f"period '2022': {message}")):
        PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path), {})


def test_null_by_or_quarter_values_refuse_with_a_count(tmp_path):
    files = poisoned(tmp_path, "side", (1, 2, 3), None)
    with pytest.raises(ValueError, match=r"3 row\(s\) with a null 'side'"):
        PairedBinaryScore("paired", paired_params(files, by="side")).run(ctx(tmp_path), {})
    assert PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path / "ok"), {})["report"]


def test_certain_wrong_beliefs_take_the_owners_clip_and_are_counted(tmp_path):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    frames["2022"]["p"] = np.where(frames["2022"]["y"] == 1.0, 0.0, 1.0)            # certain and always wrong
    files = write_paired(tmp_path / "clip", frames)
    report = PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path), {})["report"]
    rows = restated(frames)
    cell = report["all"]["periods"]["2022"]
    assert cell["delta"] == pytest.approx(rows[rows["period"] == "2022"]["delta"].mean(), rel=1e-12)
    assert np.isfinite(cell["delta"]) and cell["clipped"] == PERIOD_SIZES["2022"]
    assert report["all"]["periods"]["2021"]["clipped"] == 0
    assert BinaryScores.logloss(np.array([0.0]), np.array([1.0])) == pytest.approx(-np.log(row_metrics.CLIP))


def test_fewer_than_two_clusters_leave_the_error_null(tmp_path):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    frames["2022"]["wk"] = np.full(PERIOD_SIZES["2022"], 3, dtype=np.int64)
    files = write_paired(tmp_path / "one", frames)
    got = PairedBinaryScore("paired", paired_params(files)).run(ctx(tmp_path), {})
    cell = got["report"]["all"]["periods"]["2022"]
    assert cell["clusters"] == 1 and cell["se"] is None and cell["t"] is None
    assert got["report"]["all"]["mean"]["se"] is not None
    json.dumps(got["report"], allow_nan=False)


def test_the_report_is_deterministic_and_written_beside_the_node(paired, tmp_path):
    _frames, files = paired
    params = paired_params(files, by="side", quarters_of="d")
    first = PairedBinaryScore("paired", params).run(ctx(tmp_path / "a"), {})
    second = PairedBinaryScore("paired", params).run(ctx(tmp_path / "b"), {})
    with open(first["report_path"], "rb") as one, open(second["report_path"], "rb") as two:
        assert one.read() == two.read()
    with open(first["report_path"], encoding="utf-8") as handle:
        assert json.load(handle) == first["report"]
    from dskit.pipeline.workflow import path_hash

    assert first["report"]["files"] == {label: {"path": path, "sha256": path_hash(path)}
                                        for label, path in files.items()}


def test_a_missing_file_or_an_empty_period_refuses(paired, tmp_path):
    _frames, files = paired
    with pytest.raises(ValueError, match="no predictions file"):
        PairedBinaryScore("paired", paired_params(dict(files, x=str(tmp_path / "nope.parquet")))).run(
            ctx(tmp_path), {})
    with pytest.raises(ValueError, match="period '2022' holds no row inside read_bounds"):
        PairedBinaryScore("paired", paired_params(files, read_bounds={"d": {"end_before": "2022-01-01"},
                                                                      "e": {"end_before": "2024-01-01"}})).run(
            ctx(tmp_path), {})


@pytest.mark.parametrize("over, message", [
    ({"files": {}}, "files must map"),
    ({"files": ["a.parquet"]}, "files must map"),
    ({"files": {"": "a.parquet"}}, "files must map"),
    ({"files": {"x": ""}}, "files must map"),
    ({"prediction": ""}, "prediction must be"),
    ({"reference": None}, "reference must be"),
    ({"label": 3}, "label must be"),
    ({"cluster": ""}, "cluster must be"),
    ({"by": ""}, "by must be"),
    ({"quarters_of": 1}, "quarters_of must be"),
    ({"reference": "p"}, "distinct"),
    ({"cluster": "y"}, "distinct"),
    ({"read_bounds": {}}, "read_bounds"),
    ({"surprise": 1}, "surprise"),
])
def test_paired_params_are_default_deny(over, message):
    problems = PairedBinaryScore.validate_params(dict(paired_params({"x": "a.parquet"}), **over))
    assert any(message in problem for problem in problems), problems
    assert PairedBinaryScore.validate_params(paired_params({"x": "a.parquet"}, by="s", quarters_of="d")) == []
    for knob in ("files", "prediction", "reference", "label", "cluster", "read_bounds"):
        params = paired_params({"x": "a.parquet"})
        del params[knob]
        assert PairedBinaryScore.validate_params(params), knob


@pytest.mark.parametrize("over", [
    {"files": {"x": "b.parquet"}}, {"files": {"y": "a.parquet"}}, {"files": {"x": "a.parquet", "y": "b.parquet"}},
    {"prediction": "q"}, {"reference": "s"}, {"label": "z"}, {"cluster": "e"}, {"by": "side"},
    {"quarters_of": "d"}, {"read_bounds": {"d": {"end_before": "2022-01-01"}}},
])
def test_every_paired_param_moves_the_document_identity(over):
    def digest(params):
        return PipelineDocument.from_obj({"name": "s", "pipeline": {"s": {
            "uses": f"{LIB}.table_fit:PairedBinaryScore", "params": params}}}).hash

    base = paired_params({"x": "a.parquet"})
    assert digest(dict(base, **over)) != digest(base)
    assert set(PairedBinaryScore._PARAMS) == {"files", "prediction", "reference", "label", "cluster", "by",
                                              "quarters_of", "read_bounds"}


def test_a_table_score_with_carried_columns_feeds_the_paired_score(panel_dir, fitted, tmp_path):
    _frame, out = fitted
    scored = TableBinaryScore("val", {"split": "val", "metrics": [], "carry": ["b"]}).run(
        ctx(tmp_path, SPLITS), {"panel": panel_dir, "signal": out["signal"]})
    bounds = {"d": {"end_before": "2023-07-01"}, "e": {"end_before": "2023-09-01"}}
    report = PairedBinaryScore("paired", {
        "files": {"val": scored["predictions_path"]}, "prediction": "prediction", "reference": "b", "label": "y",
        "cluster": "e", "by": "sym", "quarters_of": "d", "read_bounds": bounds}).run(ctx(tmp_path), {})["report"]
    table = pq.read_table(scored["predictions_path"])
    q, b, y = (table[name].to_numpy().astype(float) for name in ("prediction", "b", "y"))
    delta = [row_metrics.logloss(float(a), float(t)) - row_metrics.logloss(float(c), float(t))
             for a, c, t in zip(q, b, y)]
    assert report["all"]["mean"]["delta"] == pytest.approx(np.mean(delta), rel=1e-12)
    assert report["all"]["periods"]["val"]["clipped"] == len(q)
    assert sorted(report["by"]) == sorted(GROUPS)


# -- the paired score: planned and run by the real runner, and its refusals -----------------------


def test_the_paired_score_plans_and_runs_through_the_runner(paired, tmp_path):
    from dskit.pipeline.planner import plan

    frames, files = paired
    doc = PipelineDocument.from_obj({
        "name": "paired", "outputs": {"run_root": str(tmp_path / "runs")},
        "pipeline": {"paired": {"uses": f"{LIB}.table_fit:PairedBinaryScore", "params": paired_params(files)}}})
    assert plan(doc).order == ("paired",)
    result = run_document(doc, asof="2026-01-01")
    assert result.state == "ran", result.error
    with open(result.outputs["paired"]["report_path"], encoding="utf-8") as handle:
        mean = json.load(handle)["all"]["mean"]
    rows = restated(frames)
    sizes = rows["period"].map(rows["period"].value_counts())
    assert mean["delta"] == pytest.approx(rows.groupby("period")["delta"].mean().mean(), rel=1e-12)
    assert mean["se"] == pytest.approx(clustered(rows, 1.0 / (len(PERIOD_SIZES) * sizes)), rel=1e-10)
    assert mean["n"] == len(rows) and result.outputs["paired"]["metrics"]["delta"] == mean["delta"]


def test_one_file_under_two_period_labels_refuses_naming_both(paired, tmp_path):
    _frames, files = paired
    twice = dict(files, again=os.path.join(os.path.dirname(files["2022"]), ".", os.path.basename(files["2022"])))
    with pytest.raises(ValueError, match="periods '2022' and 'again' name the same file"):
        PairedBinaryScore("paired", paired_params(twice)).run(ctx(tmp_path), {})


def test_a_score_with_no_metric_and_no_predictions_is_a_plan_problem():
    problems = TableBinaryScore.validate_params({"split": "val", "metrics": [], "predictions": False})
    assert any("would produce nothing" in problem for problem in problems), problems
    assert TableBinaryScore.validate_params({"split": "val", "metrics": []}) == []
    assert TableBinaryScore.validate_params({"split": "val", "predictions": False}) == []


@pytest.mark.parametrize("over", [{}, {"cluster": "side", "by": "wk"}])
def test_nan_in_a_float_key_refuses_with_a_count(tmp_path, over):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    for frame in frames.values():
        frame["wk"] = frame["wk"].astype(np.float64)                         # one float key type in every period
    frames["2022"]["wk"][[3, 40]] = np.nan
    files = write_paired(tmp_path / "nan", frames)
    with pytest.raises(ValueError, match=re.escape("period '2022': 2 row(s) with a NaN 'wk'")):
        PairedBinaryScore("paired", paired_params(files, **over)).run(ctx(tmp_path), {})


@pytest.mark.parametrize("values, kind", [
    (lambda frame: np.arange(len(frame["y"]), dtype=np.int32), "int32"),
    (lambda frame: [day.isoformat() for day in frame["d"]], "string"),
], ids=["int32", "string"])
def test_quarters_of_accepts_only_a_date_or_timestamp_column(tmp_path, values, kind):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    for frame in frames.values():
        frame["q"] = values(frame)
    files = write_paired(tmp_path / kind, frames)
    bounds = dict(PAIRED_BOUNDS, q={"end_before": "2023-01-01"}) if kind == "string" else PAIRED_BOUNDS
    with pytest.raises(ValueError, match=f"quarters_of column 'q' is {kind}"):
        PairedBinaryScore("paired", paired_params(files, quarters_of="q", read_bounds=bounds)).run(ctx(tmp_path), {})


# -- the paired score: cases the mutation probes showed untested ----------------------------------

FIVE = {"2016": 40, "2017": 75, "2018": 120, "2019": 31, "2020": 200}      # unequal sizes


def test_five_unequal_periods_take_the_mean_and_a_by_value_counts_only_its_periods(tmp_path):
    frames = {label: paired_rows(label, seed, n=n, weeks=range(0, 12)) for seed, (label, n) in enumerate(FIVE.items())}
    for label, frame in frames.items():
        frame["side"] = np.where(np.arange(FIVE[label]) % 4 == 0, "rare", "c") if label in ("2017", "2019") \
            else np.full(FIVE[label], "c")
    report = PairedBinaryScore("paired", paired_params(write_paired(tmp_path / "five", frames), by="side")).run(
        ctx(tmp_path), {})["report"]
    rows = restated(frames)
    means = rows.groupby("period")["delta"].mean()
    assert abs(means.mean() - means.median()) > 1e-4                         # the mean is told from the median
    assert report["all"]["mean"]["delta"] == pytest.approx(means.mean(), rel=1e-12)
    assert report["all"]["mean"]["periods"] == 5
    rare = rows[rows["side"] == "rare"]
    sizes = rare["period"].map(rare["period"].value_counts())
    cell = report["by"]["rare"]
    assert sorted(cell["periods"]) == ["2017", "2019"] and cell["mean"]["periods"] == 2
    assert cell["mean"]["delta"] == pytest.approx(rare.groupby("period")["delta"].mean().mean(), rel=1e-12)
    assert cell["mean"]["se"] == pytest.approx(clustered(rare, 1.0 / (2 * sizes)), rel=1e-10)


def test_a_prediction_better_on_every_row_has_a_negative_t(tmp_path):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    for seed, frame in enumerate(frames.values()):
        sure = np.random.default_rng(seed).uniform(0.6, 0.95, len(frame["y"]))
        frame["p"] = np.where(np.asarray(frame["y"]) == 1.0, sure, 1.0 - sure)   # always on the right side
        frame["r"] = np.full(len(frame["y"]), 0.5)
    report = PairedBinaryScore("paired", paired_params(write_paired(tmp_path / "neg", frames))).run(
        ctx(tmp_path), {})["report"]
    assert (restated(frames)["delta"] < 0).all()
    for cell in [*report["all"]["periods"].values(), report["all"]["mean"]]:
        assert cell["delta"] < 0 and cell["se"] > 0
        assert cell["t"] == pytest.approx(cell["delta"] / cell["se"], rel=1e-12) and cell["t"] < 0


def test_two_clusters_give_a_finite_error(tmp_path):
    frames = {label: paired_rows(label, seed, weeks=(4, 7)) for seed, label in enumerate(PERIOD_SIZES)}
    report = PairedBinaryScore("paired", paired_params(write_paired(tmp_path / "two", frames))).run(
        ctx(tmp_path), {})["report"]
    rows = restated(frames)
    for label, part in rows.groupby("period"):
        cell = report["all"]["periods"][label]
        assert cell["clusters"] == 2 and cell["se"] == pytest.approx(clustered(part, 1.0 / len(part)), rel=1e-10)
        assert np.isfinite(cell["se"]) and cell["t"] is not None


def test_a_row_where_both_columns_clip_counts_once(tmp_path):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    p, r = np.array(frames["2022"]["p"]), np.array(frames["2022"]["r"])
    p[:5], r[:5] = 0.0, 1.0                                                   # both clip
    p[5:7] = 1.0                                                              # the prediction alone clips
    r[7] = 0.0                                                                # the reference alone clips
    frames["2022"]["p"], frames["2022"]["r"] = p, r
    report = PairedBinaryScore("paired", paired_params(write_paired(tmp_path / "both", frames))).run(
        ctx(tmp_path), {})["report"]
    assert report["all"]["periods"]["2022"]["clipped"] == 8


def test_a_key_typed_differently_across_files_refuses(tmp_path):
    frames = {label: paired_rows(label, seed) for seed, label in enumerate(PERIOD_SIZES)}
    frames["2022"]["wk"] = [f"w{week}" for week in frames["2022"]["wk"]]
    with pytest.raises(ValueError, match="column 'wk' cannot be read as one key over the periods"):
        PairedBinaryScore("paired", paired_params(write_paired(tmp_path / "typed", frames))).run(ctx(tmp_path), {})
