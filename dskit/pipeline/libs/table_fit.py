"""Fit and score sklearn-style binary classifiers straight from a table panel (ADR-0342).

Two thin nodes over :mod:`dskit.pipeline.libs.table_panel`, wired by import path:

* :class:`SklearnTableFit` (role ``train``) is :class:`~dskit.pipeline.libs.sklearn.SklearnFit`
  with one hook replaced: the training matrix is gathered from the panel's memory-mapped float32
  features (the train rows of ``ctx.splits``, optionally purged on a second instant) instead of
  being built from one dict per row. The artifact, the sidecar, ``mode="load"`` and the signal are
  the parent's. An estimator exposing ``fit_inplace`` (the
  :class:`~dskit.pipeline.libs.sklearn.StandardizedEstimator` doorway) is fitted through it, so
  standardisation learns from the train rows only and makes no second copy of the matrix.
* :class:`TableBinaryScore` (role ``score``) scores the signal's positive-class probability on
  one split's rows (optionally only where a mask key is nonzero) and writes the per-row
  predictions as a Parquet file, all from arrays.

Both read rows through :class:`~dskit.pipeline.libs.table_panel.TableRows`, so the rows a model
was fitted on and the rows it is scored on are cut by one rule. :data:`NODE_KINDS` is empty.
"""

import json
import os

from dskit.pipeline.document import SPLIT_NAMES
from dskit.pipeline.libs.array_panel import DAY_MS, DEFAULT_CHUNK_ROWS
from dskit.pipeline.libs.sklearn import SklearnFit
from dskit.pipeline.libs.table_panel import TablePanel, TableRows
from dskit.pipeline.metrics import CLIP
from dskit.pipeline.node import Node, check_int_param, reject_unknown_params

__all__ = [
    "BinaryScores",
    "DEFAULT_SCORE_METRICS",
    "NODE_KINDS",
    "PREDICTIONS_FILE",
    "SklearnTableFit",
    "TableBinaryScore",
]

#: Wiring is by import path; this pack registers no kind.
NODE_KINDS = ()
#: The per-row predictions file inside a score node's artifact dir.
PREDICTIONS_FILE = "predictions.parquet"
#: The metrics a score node reports when the document names none; the first is ``metrics.loss``.
DEFAULT_SCORE_METRICS = ("logloss",)
#: Columns the predictions file adds beside the panel's own; a panel key may not use these names.
_ROW, _PREDICTION, _FOLD = "row", "prediction", "fold"


def _panel_problems(inputs):
    """Return a problem unless the wired ``panel`` is a directory path, else an empty list."""
    panel = inputs.get("panel")
    if isinstance(panel, str) and panel:
        return []
    return [f"panel must be a table-panel directory path (a TablePanelBuild 'panel' output), got {panel!r}"]


def _optional_name_problem(params, knob):
    """Return a problem list for an optional non-empty-string knob."""
    if knob in params and (not isinstance(params[knob], str) or not params[knob]):
        return [f"{knob} must be a non-empty panel column name, got {params[knob]!r}"]
    return []


class SklearnTableFit(SklearnFit):
    """Fit a sklearn-style estimator on the train rows of a table panel (role ``train``).

    Everything but the training source is :class:`~dskit.pipeline.libs.sklearn.SklearnFit`:
    the estimator by dotted path, ``estimator_params``, ``seed``, the ``model.joblib`` artifact
    and its sidecar, ``mode="load"``, and the ``signal`` output.

    Parameters
    ----------
    params : dict
        The parent's knobs (``estimator``, ``estimator_params``, ``features``, ``label``,
        ``predict_method``, ``seed``), where ``features`` are panel feature columns and
        ``label`` is the panel's one label, plus ``purge`` (str, optional): the panel's time
        column or a calendar-day key (one listed in the panel's ``dates``) whose instant must also be
        ``<= train_end_ms`` for a row to train, and
        ``chunk_rows`` (int ``>= 1``): rows gathered from the memmap per step, and ``sample``
        (optional ``{"fraction": f, "seed": s}``): fit on the train rows whose one seeded draw per
        panel row is below ``f`` (:meth:`~dskit.pipeline.libs.table_panel.TableRows.rows`); it is
        recorded in the sidecar, a load declaring another sample refuses, and a train-split score of
        a sampled fit refuses. An estimator whose ``fit`` declares ``feature_names`` receives the
        feature list (as from the parent).

    Examples
    --------
    An L1 logistic model on standardized train rows whose expiry precedes the train end::

        node = SklearnTableFit("model", {
            "estimator": "dskit.pipeline.libs.sklearn.StandardizedEstimator",
            "estimator_params": {"estimator": "sklearn.linear_model.LogisticRegression", "C": 0.1},
            "features": ["x0", "x1"], "label": "y", "predict_method": "predict_proba",
            "purge": "expiry"})
        out = node.run(ctx, {"panel": "/data/panels/<identity>"})
        out["metrics"]["n_rows"]   # -> rows fitted
    """

    _PARAMS = SklearnFit._PARAMS + ("purge", "chunk_rows", "sample")

    @classmethod
    def validate_params(cls, params):
        """Add the panel knobs to the parent's checks and refuse a multi-label fit.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken knob.
        """
        problems = super().validate_params(params)
        if "label" in params and not isinstance(params["label"], str):
            problems.append(f"label must be the panel's one label column name, got {params['label']!r}")
        problems += _optional_name_problem(params, "purge")
        check_int_param(problems, "chunk_rows", params.get("chunk_rows", DEFAULT_CHUNK_ROWS), ge=1)
        if "sample" in params:
            problems += TableRows.sample_problems(params["sample"])
        return problems

    def validate_train_inputs(self, inputs):
        """Require the wired ``panel`` path (a fit reads no ``rows``)."""
        return _panel_problems(inputs)

    def validate_load_inputs(self, inputs):
        """Accept any inputs: a load reads only the pinned artifact."""
        return []

    def _fit(self, ctx, inputs, estimator):
        """Gather the train rows as one float32 matrix and fit ``estimator`` on it.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; ``ctx.splits`` cuts the rows.
        inputs : dict
            ``panel``: the panel directory.
        estimator : object
            The constructed, seeded, unfitted estimator.

        Returns
        -------
        int
            The number of rows fitted.

        Raises
        ------
        ValueError
            A label that is not the panel's, a feature the panel lacks, or no train row.
        """
        import numpy as np

        panel = TablePanel.open(inputs["panel"])
        if self.params["label"] != panel.manifest["label"]:
            raise ValueError(f"{self.key}: label {self.params['label']!r} is not the panel's label "
                             f"{panel.manifest['label']!r}")
        rows = TableRows(panel, ctx.splits, purge=self.params.get("purge")).rows(
            "train", sample=self.params.get("sample"))
        if not len(rows):
            raise ValueError(f"{self.key}: the train split holds no panel row")
        features = list(self.params["features"])
        matrix = panel.gather(rows, panel.feature_indices(features),
                              self.params.get("chunk_rows", DEFAULT_CHUNK_ROWS))
        targets = np.asarray(panel.label)[rows]
        inplace = getattr(estimator, "fit_inplace", None)
        if inplace is not None:
            inplace(matrix, targets)
        else:
            estimator.fit(matrix, targets, **self._fit_kwargs(estimator))
        self._panel_identity = panel.manifest["identity"]
        return len(rows)

    def _sidecar_extras(self):
        """Record the purge column, the panel identity and (only when declared) the row sample."""
        extras = {"purge": self.params.get("purge"), "panel": getattr(self, "_panel_identity", None)}
        if self.params.get("sample") is not None:
            extras["sample"] = self.params["sample"]
        return extras

    def _load_mismatches(self, sidecar):
        """Add the purge column and the row sample to the parent's identity comparison."""
        out = super()._load_mismatches(sidecar)
        for knob in ("purge", "sample"):
            if sidecar.get(knob) != self.params.get(knob):
                out.append(f"{knob}: artifact carries {sidecar.get(knob)!r}, params declare "
                           f"{self.params.get(knob)!r}")
        return out


class BinaryScores:
    """Mean binary-outcome scores of a probability vector, on arrays.

    The array form of :mod:`dskit.pipeline.metrics` (same clip, same definitions), plus the
    area under the ROC curve from scikit-learn. :data:`TABLE` maps a metric name to its method;
    a new metric is a new entry, never a branch in the node.

    Examples
    --------
    Score three beliefs::

        BinaryScores.TABLE["brier"](np.array([0.2, 0.9, 0.5]), np.array([0.0, 1.0, 1.0]))
        # -> 0.1
    """

    @staticmethod
    def logloss(q, y):
        """Return the mean negative log-likelihood, beliefs clipped to ``[CLIP, 1 - CLIP]``."""
        import numpy as np

        qc = np.clip(q, CLIP, 1.0 - CLIP)
        return float(-np.mean(np.where(y == 1.0, np.log(qc), np.log1p(-qc))))

    @staticmethod
    def brier(q, y):
        """Return the mean squared error ``(q - y) ** 2``."""
        import numpy as np

        return float(np.mean((q - y) ** 2))

    @staticmethod
    def auc(q, y):
        """Return the area under the ROC curve; refuses when only one class is present."""
        from sklearn.metrics import roc_auc_score
        import numpy as np

        if len(np.unique(y)) < 2:
            raise ValueError("auc is undefined: the scored rows hold one class only (drop 'auc' or widen the rows)")

        return float(roc_auc_score(y, q))

    #: Metric name -> the method that computes it.
    TABLE = {"logloss": logloss, "brier": brier, "auc": auc}


class TableBinaryScore(Node):
    """Score a binary classifier on one split of a table panel and write its predictions (role ``score``).

    Inputs: ``panel`` (the directory) and ``signal`` (a fitted
    :class:`~dskit.pipeline.libs.sklearn.SklearnSignal` whose estimator has ``predict_proba``).
    The belief of a row is the probability of the second class, as the signal's own record path
    reads it. Labels must be exactly 0 or 1.

    Outputs: ``metrics`` (``loss`` = the first declared metric, each declared metric by name,
    ``n`` rows scored and ``base_rate``) and ``predictions_path`` (the Parquet file, or ``""``).

    Parameters
    ----------
    params : dict
        ``split`` (required): which split's rows are scored. ``metrics`` (list, default
        ``["logloss"]``): from ``logloss``, ``brier``, ``auc``; the first is ``metrics.loss``.
        ``mask`` (str, optional): a key column; only rows where it is nonzero are scored.
        ``purge`` (str, optional, ``split="train"`` only): the fit node's purge column, so the
        train score reads the fitted rows; it must equal the purge in the model's sidecar. A train
        score of a model whose sidecar records a row ``sample`` refuses.
        ``min_rows`` (int ``>= 1``, default 1): fewer scored rows refuses. ``predictions``
        (bool, default True): write the per-row file. ``chunk_rows`` (int ``>= 1``).

    Examples
    --------
    Validation log loss and Brier score on the masked rows::

        node = TableBinaryScore("val_score", {
            "split": "val", "metrics": ["logloss", "brier"], "mask": "scored"})
        out = node.run(ctx, {"panel": panel_dir, "signal": signal})
        out["metrics"]["loss"]   # -> mean log loss
    """

    role = "score"
    outputs = ("metrics", "predictions_path")

    _PARAMS = ("split", "metrics", "mask", "purge", "min_rows", "predictions", "chunk_rows")
    DEFAULT_MIN_ROWS = 1
    DEFAULT_PREDICTIONS = True

    @classmethod
    def validate_params(cls, params):
        """Default-deny the knobs and hold each to its type.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken knob.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        split = params.get("split")
        if not isinstance(split, str) or split not in SPLIT_NAMES:
            problems.append(f"split must be one of {SPLIT_NAMES}, got {split!r}")
        metrics = params.get("metrics", list(DEFAULT_SCORE_METRICS))
        if (not isinstance(metrics, (list, tuple)) or not metrics
                or any(not isinstance(m, str) or m not in BinaryScores.TABLE for m in metrics)
                or len(set(metrics)) != len(metrics)):
            problems.append(f"metrics must be a non-empty list of distinct names from "
                            f"{sorted(BinaryScores.TABLE)}, got {metrics!r}")
        problems += _optional_name_problem(params, "mask") + _optional_name_problem(params, "purge")
        if "purge" in params and split != "train":
            problems.append("purge narrows the train split only; drop it or score split 'train'")
        check_int_param(problems, "min_rows", params.get("min_rows", cls.DEFAULT_MIN_ROWS), ge=1)
        check_int_param(problems, "chunk_rows", params.get("chunk_rows", DEFAULT_CHUNK_ROWS), ge=1)
        if not isinstance(params.get("predictions", cls.DEFAULT_PREDICTIONS), bool):
            problems.append(f"predictions must be a bool, got {params.get('predictions')!r}")
        return problems

    def validate_inputs(self, inputs):
        """Require a panel path and a signal whose estimator has ``predict_proba``."""
        problems = _panel_problems(inputs)
        signal = inputs.get("signal")
        if not callable(getattr(getattr(signal, "estimator", None), "predict_proba", None)) or not getattr(
                signal, "features", None):
            problems.append(f"signal must carry features and an estimator with predict_proba, got {signal!r}")
        return problems

    def run(self, ctx, inputs):
        """Predict the split's rows in chunks, score them, and write the predictions file.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; ``ctx.splits`` cuts the rows and ``ctx.fold_index`` stamps them.
        inputs : dict
            ``panel`` and ``signal``.

        Returns
        -------
        dict
            ``metrics`` and ``predictions_path``.

        Raises
        ------
        ValueError
            A purge that differs from the model's sidecar, a train score of a sampled fit, fewer
            than ``min_rows`` rows, a
            label that is not 0 or 1, or an estimator that does not return two classes.
        """
        import numpy as np

        panel = TablePanel.open(inputs["panel"])
        signal = inputs["signal"]
        self._refuse_other_train_rows(signal)
        rows = TableRows(panel, ctx.splits, purge=self.params.get("purge")).rows(
            self.params["split"], mask=self.params.get("mask"))
        floor = self.params.get("min_rows", self.DEFAULT_MIN_ROWS)
        if len(rows) < floor:
            raise ValueError(f"{self.key}: split {self.params['split']!r} holds {len(rows)} scoreable row(s), "
                             f"fewer than min_rows={floor}")
        beliefs = self._beliefs(np, panel, signal, rows)
        labels = np.asarray(panel.label)[rows]
        if not np.isin(labels, (0.0, 1.0)).all():
            raise ValueError(f"{self.key}: the panel label must be exactly 0 or 1 on every scored row")
        names = list(self.params.get("metrics", DEFAULT_SCORE_METRICS))
        metrics = {name: BinaryScores.TABLE[name](beliefs, labels) for name in names}
        metrics.update({"loss": metrics[names[0]], "n": float(len(rows)), "base_rate": float(labels.mean())})
        path = ""
        if self.params.get("predictions", self.DEFAULT_PREDICTIONS):
            path = self._write_predictions(ctx, np, panel, rows, labels, beliefs)
        self.log.info("scored %d row(s) of split %s: %s", len(rows), self.params["split"], metrics)
        return {"metrics": metrics, "predictions_path": path}

    def _refuse_other_train_rows(self, signal):
        """Refuse a train score whose rows are not the fitted ones: another purge, or a sampled fit."""
        if self.params["split"] != "train":
            return
        sidecar = str(getattr(signal, "artifact_path", "")) + ".json"
        if not os.path.isfile(sidecar):
            return
        with open(sidecar, "r", encoding="utf-8") as handle:
            fitted = json.load(handle)
        if fitted.get("purge") != self.params.get("purge"):
            raise ValueError(f"{self.key}: purge {self.params.get('purge')!r} differs from the model's "
                             f"{fitted.get('purge')!r}; the train score would not read the fitted rows")
        if fitted.get("sample") is not None:
            raise ValueError(f"{self.key}: the model was fitted on a sampled subset of the train rows "
                             f"({fitted['sample']!r}); a train score would not read the fitted rows")

    def _beliefs(self, np, panel, signal, rows):
        """Return the positive-class probability of every row, predicted ``chunk_rows`` at a time."""
        columns = panel.feature_indices(list(signal.features))
        chunk = self.params.get("chunk_rows", DEFAULT_CHUNK_ROWS)
        beliefs = np.empty(len(rows), dtype=np.float64)
        for start in range(0, len(rows), chunk):
            piece = rows[start:start + chunk]
            proba = np.asarray(signal.estimator.predict_proba(panel.gather(piece, columns, chunk)))
            if proba.ndim != 2 or proba.shape[1] != 2:
                raise ValueError(f"{self.key}: predict_proba returned shape {proba.shape}; the score is binary-only")
            beliefs[start:start + len(piece)] = proba[:, 1]
        if not np.isfinite(beliefs).all() or (beliefs < 0.0).any() or (beliefs > 1.0).any():
            raise ValueError(f"{self.key}: a predicted probability is not a finite number in [0, 1]")
        return beliefs

    def _write_predictions(self, ctx, np, panel, rows, labels, beliefs):
        """Write one row per scored panel row (keys, time, label, belief, row and fold index) as Parquet."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        time, label = panel.manifest["time"], panel.manifest["label"]
        taken = sorted({_ROW, _PREDICTION, _FOLD} & {time, label, *panel.keys})
        if taken:
            raise ValueError(f"{self.key}: panel column(s) {taken} collide with the predictions file's own columns")
        columns = {_ROW: pa.array(rows, type=pa.int64())}
        for name in (time, *panel.keys):
            columns[name] = self._key_array(np, pa, panel, name, rows)
        columns[label] = pa.array(labels, type=pa.float64())
        columns[_PREDICTION] = pa.array(beliefs, type=pa.float64())
        if ctx.fold_index is not None:
            columns[_FOLD] = pa.array(np.full(len(rows), ctx.fold_index, dtype=np.int32))
        path = os.path.join(self.artifact_dir(ctx), PREDICTIONS_FILE)
        pq.write_table(pa.table(columns), path + ".pending")
        os.replace(path + ".pending", path)
        return path

    @staticmethod
    def _key_array(np, pa, panel, name, rows):
        """Return one key (or the time) of the scored rows: a date, a dictionary of text, or int64."""
        values = np.asarray(panel.column(name))[rows]
        if name in panel.dates:
            return pa.array((values // DAY_MS).astype(np.int32), type=pa.int32()).cast(pa.date32())
        if name in panel.categories:
            return pa.DictionaryArray.from_arrays(pa.array(values.astype(np.int32)), pa.array(panel.categories[name]))
        return pa.array(values, type=pa.int64())
