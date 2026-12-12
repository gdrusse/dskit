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
* :class:`PairedBinaryScore` (role ``report``: it reads no split) compares two probability
  columns of such predictions files, period by period.

Both read rows through :class:`~dskit.pipeline.libs.table_panel.TableRows`, so the rows a model
was fitted on and the rows it is scored on are cut by one rule. :data:`NODE_KINDS` is empty.
"""

import json
import os

from dskit.pipeline.document import SPLIT_NAMES
from dskit.pipeline.libs.array_panel import DAY_MS, DEFAULT_CHUNK_ROWS
from dskit.pipeline.libs.parquet import DateBoundedParquet
from dskit.pipeline.libs.sklearn import SklearnFit
from dskit.pipeline.libs.table_panel import TablePanel, TableRows
from dskit.pipeline.metrics import CLIP
from dskit.pipeline.node import Node, atomic_write, check_int_param, reject_unknown_params
from dskit.pipeline.stats import sign_flip_test

__all__ = [
    "BinaryScores",
    "DEFAULT_SCORE_METRICS",
    "NODE_KINDS",
    "PAIRED_REPORT_FILE",
    "PairedBinaryScore",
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
#: The report a paired score writes inside its artifact dir.
PAIRED_REPORT_FILE = "paired_score.json"
#: Calendar quarters: a quarter code is ``year * 4 + (month - 1) // 3``.
_QUARTERS_PER_YEAR, _MONTHS_PER_QUARTER = 4, 3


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
    def row_logloss(q, y):
        """Return each row's negative log-likelihood, beliefs clipped to ``[CLIP, 1 - CLIP]``."""
        import numpy as np

        qc = np.clip(q, CLIP, 1.0 - CLIP)
        return -np.where(y == 1.0, np.log(qc), np.log1p(-qc))

    @staticmethod
    def logloss(q, y):
        """Return the mean of :meth:`row_logloss`."""
        import numpy as np

        return float(np.mean(BinaryScores.row_logloss(q, y)))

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
    ``n`` rows scored and ``base_rate``; ``n`` alone when ``metrics`` is empty) and
    ``predictions_path`` (the Parquet file, or ``""``).

    Parameters
    ----------
    params : dict
        ``split`` (required): which split's rows are scored. ``metrics`` (list, default
        ``["logloss"]``): from ``logloss``, ``brier``, ``auc``; the first is ``metrics.loss``; an
        empty list computes no metric (predictions only, for rows that must not be scored) and
        refuses with ``predictions`` false.
        ``carry`` (list of str, optional): panel feature columns copied, as stored (float32), after
        the predictions file's own columns; an unknown name or one that collides refuses.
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

    _PARAMS = ("split", "metrics", "mask", "purge", "min_rows", "predictions", "chunk_rows", "carry")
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
        if (not isinstance(metrics, (list, tuple))
                or any(not isinstance(m, str) or m not in BinaryScores.TABLE for m in metrics)
                or len(set(metrics)) != len(metrics)):
            problems.append(f"metrics must be a list of distinct names from "
                            f"{sorted(BinaryScores.TABLE)}, got {metrics!r}")
        if "carry" in params:
            carry = params["carry"]
            if (not isinstance(carry, (list, tuple)) or not carry or len(set(carry)) != len(carry)
                    or any(not isinstance(name, str) or not name for name in carry)):
                problems.append(f"carry must be a non-empty list of distinct panel feature names, got {carry!r}")
            if not params.get("predictions", cls.DEFAULT_PREDICTIONS):
                problems.append("carry needs predictions true: carried columns go to the predictions file")
        problems += _optional_name_problem(params, "mask") + _optional_name_problem(params, "purge")
        if "purge" in params and split != "train":
            problems.append("purge narrows the train split only; drop it or score split 'train'")
        check_int_param(problems, "min_rows", params.get("min_rows", cls.DEFAULT_MIN_ROWS), ge=1)
        check_int_param(problems, "chunk_rows", params.get("chunk_rows", DEFAULT_CHUNK_ROWS), ge=1)
        if not isinstance(params.get("predictions", cls.DEFAULT_PREDICTIONS), bool):
            problems.append(f"predictions must be a bool, got {params.get('predictions')!r}")
        elif isinstance(metrics, (list, tuple)) and not metrics and not params.get("predictions",
                                                                                   cls.DEFAULT_PREDICTIONS):
            problems.append("metrics [] with predictions false would produce nothing: declare a metric or "
                            "write the predictions")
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
        carried = self._carried(panel)
        beliefs = self._beliefs(np, panel, signal, rows)
        labels = np.asarray(panel.label)[rows]
        if not np.isin(labels, (0.0, 1.0)).all():
            raise ValueError(f"{self.key}: the panel label must be exactly 0 or 1 on every scored row")
        names = list(self.params.get("metrics", DEFAULT_SCORE_METRICS))
        metrics = {name: BinaryScores.TABLE[name](beliefs, labels) for name in names}
        if names:
            metrics.update({"loss": metrics[names[0]], "n": float(len(rows)), "base_rate": float(labels.mean())})
        else:
            metrics["n"] = float(len(rows))
        path = ""
        if self.params.get("predictions", self.DEFAULT_PREDICTIONS):
            path = self._write_predictions(ctx, np, panel, rows, labels, beliefs, carried)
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

    def _carried(self, panel):
        """Return ``(name, panel feature index)`` of every ``carry`` column; refuse an unknown or colliding name."""
        names = list(self.params.get("carry", ()))
        indices = panel.feature_indices(names)
        taken = sorted(set(names) & {_ROW, _PREDICTION, _FOLD, panel.manifest["time"], panel.manifest["label"],
                                     *panel.keys})
        if taken:
            raise ValueError(f"{self.key}: carry column(s) {taken} collide with the predictions file's own columns")
        return list(zip(names, indices))

    def _write_predictions(self, ctx, np, panel, rows, labels, beliefs, carried=()):
        """Write one row per scored panel row (keys, time, label, belief, row and fold index, carried features)."""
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
        if carried:
            block = panel.gather(rows, [index for _name, index in carried],
                                 self.params.get("chunk_rows", DEFAULT_CHUNK_ROWS))
            for at, (name, _index) in enumerate(carried):
                columns[name] = pa.array(block[:, at], type=pa.float32())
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


class PairedBinaryScore(Node):
    """Score two probability columns against one label, period by period, with a clustered error (role ``report``).

    Each row's difference is ``delta = l(prediction) - l(reference)``, with ``l`` the log loss of
    :meth:`BinaryScores.row_logloss` (the metric owner's clip, ``CLIP``); negative means the
    prediction was better. Rows come from predictions files (as :class:`TableBinaryScore` writes
    them, carried columns included), one file per period, read through
    :class:`~dskit.pipeline.libs.parquet.DateBoundedParquet` under ``read_bounds`` at the read
    call. A projected column that may hold dates and that no bound covers refuses before any file
    is read.

    The statistic of a set of rows spread over ``P`` periods (those holding at least one of its
    rows), with ``n_p`` rows in period ``p``, is the equal-period mean
    ``mean = (1 / P) * sum_p mean_p(delta)``: every row weighs ``w_i = 1 / (P * n_p(i))``. Its
    standard error is the linearization clustered on ``cluster`` over all periods at once, so a
    cluster holding rows of two periods counts once: with ``u_i = w_i * (delta_i - mean_p(i))``,
    ``S_c = sum of u_i over the rows of cluster c`` and ``G`` clusters,
    ``se = sqrt(G / (G - 1) * sum_c S_c ** 2)``, and None (never zero) below two clusters. For one
    period this is ``sqrt(G / (G - 1) * sum_c (s_c - mean * m_c) ** 2) / n``, the error of
    :func:`dskit.pipeline.stats.cluster_bootstrap_t`. ``t = mean / se`` when ``se`` is positive.
    The error is asymptotic in the clusters: with few clusters, or few or tiny periods (a row of
    a tiny period weighs much more), it understates the uncertainty; read ``t`` with that in mind.

    Rows with a null or NaN prediction, reference or label, a probability outside ``[0, 1]``, a
    label other than 0 or 1, or a null (or, in a floating column, NaN) cluster, ``by`` or
    ``quarters_of`` value refuse with a count; nothing is filled or dropped. One file under two
    period labels refuses, and ``quarters_of`` must be a date or timestamp column. Rows whose
    probability the clip moved are counted (``clipped``).

    Outputs: ``metrics`` (``delta`` = the equal-period mean, ``n`` rows), ``report`` (below) and
    ``report_path`` (:data:`PAIRED_REPORT_FILE` in the node's artifact dir, the report as sorted
    JSON). ``report["files"]`` names every file and its sha256; ``report["all"]`` holds
    ``periods`` (per label: ``n``, ``clusters``, ``logloss_prediction``, ``logloss_reference``,
    ``delta``, ``se``, ``t``, ``clipped``) and ``mean`` (the same over the periods, with
    ``periods``); with ``by``, ``report["by"][value]`` repeats both for the rows of each value;
    with ``quarters_of``, each scope adds ``quarters`` (calendar quarter of that date column:
    ``n`` and plain mean ``delta`` over the rows of every period in it), ``worst_quarter`` (the
    highest ``delta``), ``quarters_above_zero``, ``n_quarters`` and ``quarter_test``: the
    quarterly ``delta`` values through :func:`dskit.pipeline.stats.sign_flip_test`, each quarter
    weighing the same (``n``, ``mean``, ``sd``, ``t`` on ``df = n - 1``, the exact two-sided
    ``sign_flip_p`` over all ``2 ** n`` sign patterns, and ``sign_flip_note``; None where
    undefined, and ``sign_flip_p`` None with the reason above
    :data:`~dskit.pipeline.stats.SIGN_FLIP_MAX_PERIODS` quarters). Calendar quarters only
    approximate independent periods; the clustered ``t`` above can overstate the evidence when a
    common shock drives a quarter, which the quarter test reads instead.

    Parameters
    ----------
    params : dict
        ``files`` (dict, required): period label -> predictions Parquet path. ``prediction``,
        ``reference``, ``label``, ``cluster`` (str, required): column names. ``by`` (str,
        optional): a column whose values split the rows. ``quarters_of`` (str, optional): a date
        column whose calendar quarters are reported. ``read_bounds`` (dict, required): the
        :class:`~dskit.pipeline.libs.parquet.DateBoundedParquet` bounds.

    Examples
    --------
    A model against a reference probability over two years, clustered by an expiry-week column::

        node = PairedBinaryScore("paired", {
            "files": {"2021": "w2021/predictions.parquet", "2022": "w2022/predictions.parquet"},
            "prediction": "prediction", "reference": "p_ref", "label": "y", "cluster": "week",
            "by": "side", "quarters_of": "d",
            "read_bounds": {"d": {"end_before": "2023-01-01"}}})
        out = node.run(ctx, {})
        out["report"]["all"]["mean"]["se"]   # -> the clustered error of the equal-period mean
    """

    role = "report"
    outputs = ("metrics", "report", "report_path")

    _PARAMS = ("files", "prediction", "reference", "label", "cluster", "by", "quarters_of", "read_bounds")
    _PROBABILITIES = ("prediction", "reference")
    _REQUIRED_NAMES = ("prediction", "reference", "label", "cluster")
    _KEYS = ("cluster", "by", "quarters_of")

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
        files = params.get("files")
        if (not isinstance(files, dict) or not files
                or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in files.items())):
            problems.append(f"files must map non-empty period labels to predictions file paths, got {files!r}")
        for knob in cls._REQUIRED_NAMES + ("by", "quarters_of"):
            if (knob in params or knob in cls._REQUIRED_NAMES) and (
                    not isinstance(params.get(knob), str) or not params.get(knob)):
                problems.append(f"{knob} must be a non-empty column name, got {params.get(knob)!r}")
        scored = [params.get(knob) for knob in cls._PROBABILITIES + ("label",)]
        keys = [params.get(knob) for knob in cls._KEYS if knob in params]
        if len(set(scored)) != len(scored) or set(keys) & set(scored):
            problems.append("prediction, reference and label must be distinct columns, and cluster, by and "
                            "quarters_of distinct from them")
        problems += DateBoundedParquet.problems(params.get("read_bounds"))
        return problems

    def run(self, ctx, inputs):
        """Read every period's rows under the bounds, score both columns and write the report.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; the report lands in the node's artifact dir.
        inputs : dict
            Unused: the files are params.

        Returns
        -------
        dict
            ``metrics``, ``report`` and ``report_path``.

        Raises
        ------
        ValueError
            A missing file, an unbounded projected date column, a period with no row inside the
            bounds, or an unscoreable row (with its count).
        """
        import numpy as np

        from dskit.pipeline.workflow import path_hash

        labels = sorted(self.params["files"])
        readers = self._readers(labels)
        files, frame = {}, _PairedRows(np, self)
        for at, label in enumerate(labels):
            path = self.params["files"][label]
            files[label] = {"path": path, "sha256": path_hash(path)}
            frame.add(at, label, readers[label].read())
        rows = frame.close(labels)
        report = {"files": files, "all": rows.scope(None)}
        if "by" in self.params:
            report["by"] = {value: rows.scope(rows.by == code) for code, value in rows.by_values()}
        path = os.path.join(self.artifact_dir(ctx), PAIRED_REPORT_FILE)
        atomic_write(path, json.dumps(report, sort_keys=True, indent=1, allow_nan=False).encode("utf-8"))
        mean = report["all"]["mean"]
        self.log.info("paired score over %d period(s), %d row(s): delta %s se %s", len(labels), mean["n"],
                      mean["delta"], mean["se"])
        return {"metrics": {"delta": mean["delta"], "n": float(mean["n"])}, "report": report, "report_path": path}

    def _columns(self):
        """Return the projected columns, each once, in declaration order."""
        names = [self.params[knob] for knob in self._REQUIRED_NAMES + ("by", "quarters_of") if knob in self.params]
        return list(dict.fromkeys(names))

    def _readers(self, labels):
        """Return label -> bounded reader, refusing a repeated or missing file or an unbounded date before any read."""
        readers, seen = {}, {}
        for label in labels:
            path = self.params["files"][label]
            real = os.path.realpath(path)
            if real in seen:
                raise ValueError(f"{self.key}: periods {seen[real]!r} and {label!r} name the same file "
                                 f"{path}; give each period its own predictions file")
            seen[real] = label
            if not os.path.isfile(path):
                raise ValueError(f"{self.key}: period {label!r}: no predictions file at {path}")
            reader = DateBoundedParquet(path, self._columns(), self.params["read_bounds"])
            unbounded = reader.unbounded_dates()
            if unbounded:
                raise ValueError(f"{self.key}: period {label!r} projects date column(s) {unbounded} that no "
                                 "read_bounds entry covers; bound them or leave them out")
            readers[label] = reader
        return readers


class _PairedRows:
    """The rows of :class:`PairedBinaryScore` gathered over the periods, then scored by scope."""

    def __init__(self, np, node):
        self.np, self.node, self.params = np, node, node.params
        self.parts = {"period": [], "loss_prediction": [], "loss_reference": [], "clipped": []}
        self.keys = {knob: [] for knob in PairedBinaryScore._KEYS if knob in self.params}

    def add(self, at, label, table):
        """Check one period's bounded table and keep its per-row losses and key arrays."""
        import pyarrow as pa
        import pyarrow.compute as pc

        np, where = self.np, f"{self.node.key}: period {label!r}"
        if not table.num_rows:
            raise ValueError(f"{self.node.key}: period {label!r} holds no row inside read_bounds")
        values = {}
        for knob in PairedBinaryScore._PROBABILITIES + ("label",):
            name = self.params[knob]
            column = pc.cast(table.column(name), pa.float64()).to_numpy()
            if np.isnan(column).any():
                raise ValueError(f"{where}: {int(np.isnan(column).sum())} row(s) with a null or NaN {name!r}")
            values[knob] = column
        for knob in self.keys:
            name = self.params[knob]
            column = table.column(name)
            if column.null_count:
                raise ValueError(f"{where}: {column.null_count} row(s) with a null {name!r}")
            if pa.types.is_floating(column.type):
                nan = int(pc.sum(pc.is_nan(column)).as_py() or 0)
                if nan:
                    raise ValueError(f"{where}: {nan} row(s) with a NaN {name!r}")
        for knob in PairedBinaryScore._PROBABILITIES:
            outside = int(((values[knob] < 0.0) | (values[knob] > 1.0)).sum())
            if outside:
                raise ValueError(f"{where}: {outside} row(s) whose {self.params[knob]!r} is outside [0, 1]")
        odd = int((~np.isin(values["label"], (0.0, 1.0))).sum())
        if odd:
            raise ValueError(f"{where}: {odd} row(s) whose {self.params['label']!r} is not 0 or 1")
        y = values["label"]
        self.parts["period"].append(np.full(table.num_rows, at, dtype=np.int64))
        for knob in PairedBinaryScore._PROBABILITIES:
            self.parts["loss_" + knob].append(BinaryScores.row_logloss(values[knob], y))
        self.parts["clipped"].append(np.logical_or.reduce([(values[k] < CLIP) | (values[k] > 1.0 - CLIP)
                                                           for k in PairedBinaryScore._PROBABILITIES]))
        for knob in self.keys:
            chunks = table.column(self.params[knob]).chunks
            plain = [c.dictionary_decode() if pa.types.is_dictionary(c.type) else c for c in chunks]
            self.keys[knob].append(pa.concat_arrays(plain))

    def close(self, labels):
        """Return the scored rows: losses, deltas and integer codes of the periods and keys."""
        import pyarrow as pa
        import pyarrow.compute as pc

        np = self.np
        self.labels = labels
        self.period = np.concatenate(self.parts["period"])
        self.loss_prediction = np.concatenate(self.parts["loss_prediction"])
        self.loss_reference = np.concatenate(self.parts["loss_reference"])
        self.delta = self.loss_prediction - self.loss_reference
        self.clipped = np.concatenate(self.parts["clipped"])
        coded = {}
        for knob, arrays in self.keys.items():
            try:
                whole = pa.concat_arrays(arrays)
            except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError) as exc:
                raise ValueError(f"{self.node.key}: column {self.params[knob]!r} cannot be read as one key "
                                 f"over the periods: {exc}") from exc
            if knob == "quarters_of":
                if not (pa.types.is_date(whole.type) or pa.types.is_timestamp(whole.type)):
                    raise ValueError(f"{self.node.key}: quarters_of column {self.params[knob]!r} is "
                                     f"{whole.type}; it must be a date or timestamp column")
                year = pc.year(whole).to_numpy().astype(np.int64)
                month = pc.month(whole).to_numpy().astype(np.int64)
                coded[knob] = year * _QUARTERS_PER_YEAR + (month - 1) // _MONTHS_PER_QUARTER
                continue
            encoded = pc.dictionary_encode(whole)
            coded[knob] = (encoded.indices.to_numpy().astype(np.int64), encoded.dictionary.to_pylist())
        self.cluster = coded["cluster"][0]
        self.by, self.by_dictionary = coded["by"] if "by" in coded else (None, None)
        self.quarter = coded.get("quarters_of")
        return self

    def by_values(self):
        """Return ``(code, value as str)`` of every ``by`` value, sorted by the text."""
        return sorted(((code, str(value)) for code, value in enumerate(self.by_dictionary)
                       if (self.by == code).any()), key=lambda item: item[1])

    def scope(self, keep):
        """Return the per-period cells, the equal-period mean and the quarters of the rows ``keep`` selects."""
        np = self.np
        index = np.arange(len(self.delta)) if keep is None else np.flatnonzero(keep)
        periods = {}
        for at, label in enumerate(self.labels):
            mine = index[self.period[index] == at]
            if len(mine):
                periods[label] = dict(self.summary(mine), clipped=int(self.clipped[mine].sum()))
        out = {"periods": periods, "mean": self.summary(index)}
        if self.quarter is not None:
            out.update(self.quarters(index))
        return out

    def summary(self, index):
        """Return n, clusters, both equal-period log losses, the equal-period delta, its clustered se and t."""
        np = self.np
        present, period = np.unique(self.period[index], return_inverse=True)
        counts = np.bincount(period).astype(np.float64)
        weight = 1.0 / (len(present) * counts[period])

        def mean(values):
            return np.bincount(period, weights=values) / counts

        means = mean(self.delta[index])
        influence = weight * (self.delta[index] - means[period])
        _clusters, members = np.unique(self.cluster[index], return_inverse=True)
        sums = np.bincount(members, weights=influence)
        groups = len(sums)
        se = float(np.sqrt(groups / (groups - 1) * float(sums @ sums))) if groups >= 2 else None
        delta = float(means.mean())
        return {"n": int(len(index)), "periods": int(len(present)), "clusters": int(groups),
                "logloss_prediction": float(mean(self.loss_prediction[index]).mean()),
                "logloss_reference": float(mean(self.loss_reference[index]).mean()),
                "delta": delta, "se": se, "t": delta / se if se else None}

    def quarters(self, index):
        """Return each quarter's rows and mean delta, the worst quarter, the count above zero and the quarter test."""
        np = self.np
        codes, members = np.unique(self.quarter[index], return_inverse=True)
        counts = np.bincount(members)
        means = np.bincount(members, weights=self.delta[index]) / counts
        cells = {f"{code // _QUARTERS_PER_YEAR}Q{code % _QUARTERS_PER_YEAR + 1}": {"n": int(n), "delta": float(m)}
                 for code, n, m in zip(codes, counts, means)}
        worst = int(np.argmax(means))
        return {"quarters": cells, "n_quarters": len(cells), "quarters_above_zero": int((means > 0.0).sum()),
                "quarter_test": sign_flip_test([float(m) for m in means]),
                "worst_quarter": {"quarter": list(cells)[worst], "n": int(counts[worst]),
                                  "delta": float(means[worst])}}
