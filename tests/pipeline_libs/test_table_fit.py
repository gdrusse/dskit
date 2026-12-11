"""Fit and score from a table panel (ADR-0342): the sklearn doorway on memory-mapped rows.

The panel is the synthetic one of ``test_table_panel``. Expected matrices, statistics and losses are
restated with numpy and the per-row metric owners, never through the nodes under test.
"""

# ruff: noqa: F811  (pytest fixtures imported from the sibling module are re-bound as arguments)
import json
import os
from datetime import date

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sklearn")
pq = pytest.importorskip("pyarrow.parquet")

from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from dskit.pipeline import metrics as row_metrics  # noqa: E402
from dskit.pipeline.base import TimeSplitConfig  # noqa: E402
from dskit.pipeline.document import PipelineDocument  # noqa: E402
from dskit.pipeline.driver import run_document, run_walk_forward  # noqa: E402
from dskit.pipeline.libs.sklearn import SklearnFit, SklearnPredict, StandardizedEstimator  # noqa: E402
from dskit.pipeline.libs.table_fit import BinaryScores, SklearnTableFit, TableBinaryScore  # noqa: E402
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
    ({"split": "val", "metrics": []}, "metrics must be"),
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
