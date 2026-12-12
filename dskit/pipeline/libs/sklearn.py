"""The scikit-learn library pack — the generic estimator doorway (D-146 tier 2).

Four Nodes and one signal object, docs/25 §2 row 2:

* :class:`SklearnFit` (role ``train``) — imports ANY estimator class by
  dotted path (``"sklearn.linear_model.Ridge"``), fits it on feature
  rows, persists the fitted model via joblib next to a provenance
  sidecar, and hands it downstream as a :class:`SklearnSignal`.
  ``mode="load"`` REALLY loads (docs/25 §2): sklearn persists, unlike
  the causal-beta family, so refusing would be wrong here — the pinned
  artifact is restored (hash-verified, identity-matched against this
  node's params) and NEVER refitted.
* :class:`SklearnPredict` (role ``signal``) — inference only, from a
  pinned ``params.artifact``. No mode gymnastics: it always loads, and a
  missing or unprovenanced artifact is refused by name.
* :class:`SklearnSelect` (role ``fitted_transform``) — ADR-0042 doorway:
  a :class:`~dskit.pipeline.fitted.FeatureSelector` whose rule is a
  dotted selector path (and optional inner ``estimator``).

* :class:`SklearnExpandingRefit` (role ``transform``, ADR-0264) — a fresh
  fit per time block on the rows whose label was already known, predicting
  that block into a row field; see its docstring.

Plus one plain estimator wrapper, not a Node: :class:`ColumnSubsetEstimator`
(ADR-0108) fits any estimator — named the same dotted way — on a declared
``drop``/``keep`` subset of columns, so a feature MASK is an ordinary
``estimator_params`` knob beside a candidate's hyperparameters rather than a
second feature pipeline upstream. It forwards the surviving column names
(as ``feature_names`` or, failing that, LightGBM's own singular
``feature_name``) and ``categorical_feature`` to the inner estimator,
RE-INDEXED to the surviving columns, so a native categorical such as
``symbol_code`` stays declared correctly after masking shifts its
position. It needs a CALLER that forwards those two kwargs into its own
``fit``: :class:`SklearnFit` forwards ``feature_names`` (never
``categorical_feature``) to an estimator whose ``fit`` declares that
keyword by name (ADR-0342 amendment 1); ``intraday_equities``'s
``NoInformationScan`` forwards both.

:class:`OffsetClassifier` (ADR-0342 amendment 1) is the other plain
wrapper that reads ``feature_names``: a binary classifier started from a
per-row score column, its learned raw score added at a fixed share per
row (``sigmoid(offset + share x raw)``).

This is a DOORWAY, not a model registry: the estimator is named by the
document, constructed from the document's own ``estimator_params``, and
nothing here hard-codes a family. A project's own problem-specific model
stacks are not forked by this pack — a document that wants one of those
wraps it in an adapter Node; this pack serves the plain "fit X, predict
with X" shape any project has.

The artifact format (``sklearn-joblib-v1``)::

    <dir>/model.joblib        # joblib.dump of the fitted estimator
    <dir>/model.joblib.json   # the sidecar: estimator path, constructor
                              # params, features, label, seed,
                              # predict_method, sha256 (see below),
                              # n_rows, library_version

**What ``sha256`` covers (S2-A):** the model bytes AND the sidecar's own
schema-bearing fields — sha256 over the ``.joblib`` bytes, a NUL byte,
then the canonical JSON (sorted keys, compact separators) of every
sidecar field except ``sha256`` itself (it cannot cover its own value)
and ``library_version`` (provenance, never identity — a version drift
logs and still restores). The sidecar IS schema: it supplies the feature
ORDER and the predict method :class:`SklearnPredict` serves with, so a
digest over the model file alone left the two exploits this fold closes
— a foreign estimator relabelled to pass as the declared one, and a
reordered feature list that silently transposed every prediction. Any
sidecar edit now fails the hash exactly like a model-file edit, refused
by name. Older ``sklearn-joblib-v1`` sidecars written under the
bytes-only digest no longer verify: refit to re-pin them.

The sidecar is what makes ``mode="load"`` honest: the loader refuses a
missing file, a missing sidecar, a content-hash mismatch, a restored
object that is not an instance of the estimator class the sidecar
declares, and any identity field that contradicts the loading node's
params — so a document can never claim it restored a model it did not.
Note that a joblib artifact is CODE (pickle): load only artifacts you
wrote.

Two knob caveats, stated up front:

* ``estimator_params`` is passed verbatim to the constructor. A typo'd
  KEY inside it ([[I-227]] territory — nested knobs are opaque to the
  plan-time validator) is caught by the constructor itself at fit time,
  refused with the estimator's own message; it cannot be caught at plan
  without importing the library.
* ``seed`` is honored only where the estimator accepts ``random_state``;
  a seed the estimator would never read is refused at run, by name — a
  recorded knob nothing consumed is a config lie.

Rows are the plain feature-row shape (list of dicts, or objects with
attributes): every declared ``features`` key and the ``label`` key must
be a finite number on every row — a row that cannot be trained on is
refused by name, never silently dropped. Any split/causality cut is the
DOCUMENT's job (an upstream ``filter`` node someone can read); this pack
fits exactly what was wired in.

**The estimator cookbook.** Because ``estimator`` is a declared param on
a ``train``-role node, a search space over ``model.estimator`` IS a model
sweep — ``examples/pipeline/model-sweep.json`` sweeps the six
``sklearn.`` rows below (the seventh needs an extra, so the shipped
example leaves it out) and picks a winner on the val split, fitting on
train rows only through a ``filter`` node the document declares. There
is deliberately no registry of per-model classes: each would re-do what
the doorway already does, and be one more place to drift. Spell the
estimator as a DOTTED import path (``module.ClassName``), never a colon
— and note WHERE the two spellings part company: a colon in a node's own
``estimator`` param is a plan-time shape problem, while a colon inside a
search SPACE is not (the planner never builds trial params), so that
document plans, hashes, and dies mid-run on the offending trial. Both
answers are pinned in ``tests/pipeline_libs/test_sklearn.py``.

| estimator | family | reach for it when |
|---|---|---|
| ``sklearn.linear_model.LinearRegression`` | linear | you want the honest baseline every other row must beat |
| ``sklearn.linear_model.Ridge`` | linear, penalized | features are collinear or wide relative to the row count |
| ``sklearn.ensemble.RandomForestRegressor`` | bagged trees | interactions and non-linearity, with little tuning |
| ``sklearn.ensemble.GradientBoostingRegressor`` | boosted trees | the same, traded for accuracy over fit time |
| ``sklearn.svm.SVR`` | kernel | few rows, smooth structure, features already scaled |
| ``sklearn.neighbors.KNeighborsRegressor`` | instance-based | local structure with no global form to assume |
| ``lightgbm.LGBMRegressor`` | boosted trees | many rows or many features — needs the ``lightgbm`` extra, no pack |

The ``lightgbm`` row is the only non-sklearn extra declared today; it is
the shape any other sklearn-compatible library WOULD take (declare the
extra in ``pyproject.toml``, then name the class — no pack, no wrapper),
which is how xgboost and catboost would enter. Do not reach for an extra
that is not in ``pyproject.toml``: the prose here is pinned against the
declared list. Classifier counterparts (``LogisticRegression``,
``RandomForestClassifier``, …) swap in the same way with
``predict_method="predict_proba"`` — but that seam is binary-only (it
serves ``P(classes_[1])``), and a third class is refused at PREDICT
time, long after the document planned and fitted.

One params block serves every candidate in a sweep, so it may carry only
knobs they ALL accept: ``estimator_params`` and ``seed`` are omitted from
the example on purpose (``LinearRegression``/``SVR``/``KNeighbors`` take
no ``random_state``, and this pack refuses a seed the estimator would
never read).

A sweep is only as honest as its cut. Because this pack fits exactly what
was wired in, a document that wires the FULL stream into the candidates
and scores them on its own val rows selects in-sample, and the ranking it
reports is a memorisation ranking — on the cookbook's synthetic market
that inverts the result outright (measured and pinned: the forest "wins"
at ~0.03 leaky and trails at 0.22-0.26 honest — the envelope measured
over 65 runs, quoted to two decimals, not a point, because that
candidate is unseeded, and usually last: the odd run edges it past the
boosted trees — while the plain linear baseline it beat becomes the
winner). Put the train cut upstream, in a node.

The metric rule is tier-1's, not this pack's: binary venues score
``logloss``/``brier``, mark-to-market venues the unbounded pair
(``dskit/pipeline/metrics.py``, ADR-0025). The cookbook is the
DOCUMENTED EXCEPTION to that rule, and here is its mechanism: raw
regressor ``predict`` beliefs are unclipped, and ``brier``'s domain
guard refuses any belief outside [0, 1] — on nearby data SVR emits
~1.025 (measured), so one such trial kills the whole sweep mid-run.
Until a calibration/clipping step exists between fit and validate, an
uncalibrated-regressor sweep on a binary venue scores ``squared_error``;
a ``predict_proba`` document keeps the venue rule as written, as
``examples/pipeline/sklearn-fit.json`` does with ``brier``.

**Feature selection comes through the same doorway** (``sklearn-select``,
ADR-0042). ``selector`` names the class — ``VarianceThreshold``,
``SelectKBest``, ``SelectPercentile``, ``RFE``, ``SelectFromModel``, or
one this file has never heard of — and the only requirement is that it
can say which columns survived, which in sklearn is ``get_support``. So
there are no per-selector wrapper classes here either, for the same
reason there are no per-model ones.

Two of sklearn's selector arguments cannot be spelled inside a JSON
kwargs block, because one is an estimator OBJECT and the other a
FUNCTION. Each therefore gets its OWN dotted-path knob on the node:
``estimator``/``estimator_params`` for the wrapper selectors (``RFE``,
``SelectFromModel``) and ``score_func`` for the univariate ones
(``mutual_info_regression``, ``f_regression``). A ``selector_params``
entry restating either is refused by name — two spellings of one
constructor argument would disagree, and a search space addressing the
node's knob would tune the loser. Supervision is DECLARED: ``label``
names the target column, and a selector that needs one when the document
declared none is refused with the library's own words quoted, because
sklearn's ``fit`` signature cannot be asked (``SelectKBest.fit`` spells
``y=None`` exactly as ``VarianceThreshold.fit`` does).

**Segmentation is the family's other member here** (``sklearn-segment``,
ADR-0160), and it is the one place this pack CLOSES a catalog instead of
opening a doorway. The reason is the state: it persists EXTRACTED centers
and labels as JSON rather than a pickled estimator, and only ``KMeans``,
``MiniBatchKMeans`` and ``Birch`` are known to expose them. Everything
else follows from that — assignment is a nearest-center rule this module
owns (ties to the lowest center index), proven against each member's own
``predict``; ``segment_model_id`` is the canonical digest of the state
that assigned a row, on the row AND as a port; and no cluster score is
reported, so nothing here hands a search an objective to rank
segmentations by.

The cut is fitted on the declared split and nothing else — the family's
rule, inherited, not restated — and the surviving list is an artifact, so
serving projects the identical columns. The model BELOW reads it as
``"features": "$select.features"``: which columns survive is the fit's
answer, so no document can state it in advance.

Import cost: stdlib + ``dskit.pipeline`` only. sklearn and joblib are
imported inside the run path exclusively (``tests/pipeline/test_purity.py``
enforces it) so documents plan on machines without them.
"""

from __future__ import annotations

import hashlib
import json
import math
import operator
import os
import re
import sys
from abc import ABC, abstractmethod
from bisect import bisect_left
from collections import Counter
from collections.abc import Mapping

from dskit.pipeline.fitted import FeatureSelector, FittedTransform
from dskit.pipeline.kinds_flow import _mapping_row
from dskit.pipeline.node import (
    DEFAULT_NODE_KINDS,
    Node,
    TrainableNode,
    atomic_write,
    reject_unknown_params,
)
from dskit.pipeline.records import number_ok

__all__ = [
    "StandardizedEstimator",
    "TwoStageResidualEstimator",
    "OffsetClassifier",
    "ColumnSubsetEstimator",
    "DEFAULT_LOGIT_CLIP",
    "DEFAULT_REFIT_ESTIMATOR_PARAMS",
    "DEFAULT_REFIT_PREDICT_METHOD",
    "EstimatorBundle",
    "FEATURE_TRANSFORMS",
    "FeatureTransform",
    "IdentityTransform",
    "LogitTransform",
    "NODE_KINDS",
    "REFIT_FITS_FILE",
    "REFIT_STATUSES",
    "REFIT_STATUS_SUFFIX",
    "SEGMENT_SCHEMA",
    "SklearnExpandingRefit",
    "SklearnFit",
    "SklearnPredict",
    "SklearnReduction",
    "SklearnSegment",
    "SklearnSelect",
    "SklearnSignal",
    "load_bundle",
    "register",
    "write_bundle",
]

#: The on-disk artifact format this pack writes and the only one it loads.
_ARTIFACT_FORMAT = "sklearn-joblib-v1"

#: How a :class:`SklearnSignal` asks the estimator for a belief. Tuple,
#: not set: membership by equality never raises on unhashable junk.
_PREDICT_METHODS = ("predict", "predict_proba")

#: Sidecar keys the loader cannot proceed without.
_SIDECAR_REQUIRED = (
    "estimator",
    "features",
    "label",
    "n_rows",
    "predict_method",
    "sha256",
)

#: What a selector class must be able to do: fit, then say which columns
#: survived. sklearn spells the second one ``get_support``.
_SELECTOR_METHODS = ("fit", "get_support")

#: The example a missing/malformed ``selector`` path is refused against.
_SELECTOR_EXAMPLE = "sklearn.feature_selection.SelectKBest"

#: The tag a segment state carries, and the only one a load accepts. The
#: ``_ARTIFACT_FORMAT`` precedent: an identity a reader can refuse by name
#: beats a shape it has to guess at.
SEGMENT_SCHEMA = "dskit.sklearn-segment/v1"

#: The closed catalog :class:`SklearnSegment` fits. An arbitrary import
#: path is deliberately excluded: this node EXTRACTS centers and labels
#: into JSON, and only these three are known to expose them.
_SEGMENT_ALGORITHMS = ("birch", "kmeans", "minibatch_kmeans")

#: Catalog member -> the dotted path it resolves through, the same
#: doorway :class:`SklearnFit` opens for an estimator.
_SEGMENT_PATHS = {
    "birch": "sklearn.cluster.Birch",
    "kmeans": "sklearn.cluster.KMeans",
    "minibatch_kmeans": "sklearn.cluster.MiniBatchKMeans",
}

#: The seed a seeded member fits under when the document declares none.
#: Named once: a literal in both the validator and the fit path is how a
#: run comes to be seeded by a number nothing recorded.
DEFAULT_SEGMENT_SEED = 0

#: Which members consume a ``random_state``. ``birch`` does not, so a
#: ``seed`` declared beside it would be provenance nothing consumed.
_SEEDED_SEGMENT_ALGORITHMS = ("kmeans", "minibatch_kmeans")

#: The fitted attributes each member's extracted state is read from:
#: ``(centers, labels)``. KMeans-family labels are positional and derived,
#: Birch's are a separate attribute whose values repeat by design.
_SEGMENT_ATTRIBUTES = {
    "birch": ("subcluster_centers_", "subcluster_labels_"),
    "kmeans": ("cluster_centers_", None),
    "minibatch_kmeans": ("cluster_centers_", None),
}

#: The two row keys :class:`SklearnSegment` writes. A row already carrying
#: one is refused rather than overwritten — the input is evidence.
_SEGMENT_OUTPUT_KEYS = ("segment", "segment_model_id")

#: Exactly what a segment state carries — no more, no fewer. A load reads
#: it verbatim, so an unrecognised key is a state this version cannot
#: honour rather than one it may ignore.
_SEGMENT_STATE_KEYS = ("algorithm", "center_labels", "centers", "features", "schema")

#: The ONE split a segmentation may be learned from. Named once here and
#: pinned to the vocabulary by ``test_sklearn.py``; both gates ask
#: :func:`_non_train_fit_split_problem`, never their own copy of it.
_TRAIN_SPLIT = "train"

#: The selector constructor arguments that CANNOT be spelled in a JSON
#: kwargs block — one is an estimator OBJECT, the other a FUNCTION — so
#: each gets its own dotted-path knob on the node, mapped here to the
#: example its refusal quotes. Being the node's own knobs is what makes
#: them addressable by a search space; being listed HERE is what makes
#: ``selector_params`` refuse a second spelling of either.
_SELECTOR_PATH_KNOBS = {
    "estimator": "sklearn.linear_model.Ridge",
    "score_func": "sklearn.feature_selection.f_regression",
}

#: numpy's seed range — refusing outside it at PLAN beats a RandomState
#: ValueError after the feature matrix is already built.
_SEED_MAX = 2**32

#: Sidecar fields the content hash does NOT cover: ``sha256`` is where the
#: hash is recorded (covering it would chase its own tail), and
#: ``library_version`` is provenance the loader logs but never enforces.
#: EVERYTHING else — estimator, estimator_params, features, label,
#: predict_method, seed, n_rows, format — is hash material (S2-A).
_UNHASHED_SIDECAR_FIELDS = ("sha256", "library_version")

# ---------------------------------------------------------------------------
# Dimensionality reduction (ADR-0149) — the closed-catalog state constants
# ---------------------------------------------------------------------------

#: The tag a reduction state carries, and the only one a load accepts. The
#: ``_ARTIFACT_FORMAT`` precedent: an identity a reader can refuse by name
#: beats a shape it has to guess at.
REDUCTION_SCHEMA = "dskit.sklearn-reduction/v1"

#: The closed catalog :class:`SklearnReduction` fits. An arbitrary import
#: path is deliberately excluded: this node EXTRACTS ``components_`` (and,
#: for pca, ``mean_``) into JSON, and only these two expose that extraction
#: behind a projection that is a plain matrix multiply.
_REDUCTION_ALGORITHMS = ("pca", "svd")

#: Catalog member -> the dotted path it resolves through, the same
#: doorway :class:`SklearnFit` opens for an estimator.
_REDUCTION_PATHS = {
    "pca": "sklearn.decomposition.PCA",
    "svd": "sklearn.decomposition.TruncatedSVD",
}

#: The fitted attributes each member's extracted state is read from:
#: ``(components, mean)``. TruncatedSVD never centres, so its mean is
#: ``None`` and the state omits the key — the omission IS the record.
_REDUCTION_ATTRIBUTES = {
    "pca": ("components_", "mean_"),
    "svd": ("components_", None),
}

#: The seed a fit runs under when the document declares none. Named once:
#: a literal in both the validator and the fit path is how a run comes to
#: be seeded by a number nothing recorded.
DEFAULT_REDUCTION_SEED = 0

#: The prefix of the projected columns an output row gains. One name, so
#: the writer and the collision refusal agree on what the columns are
#: called; a knob to rename it is out of ADR-0149's scope.
_COMPONENT_PREFIX = "component"

#: The field naming the projection's identity on every output row, and the
#: port :meth:`SklearnReduction.state_outputs` publishes. One name, so the
#: writer and the collision refusal agree (``segment_model_id``'s rule).
_MODEL_ID_FIELD = "reduction_model_id"

#: The constructor knobs this node already owns, spelled a second way
#: inside ``algorithm_params``, mapped to the reason each is refused. Two
#: spellings of one argument would disagree, and a search space addressing
#: the node's knob would tune the loser — so ``n_components`` refuses a
#: second spelling of the top-level knob, and ``random_state``/``seed``
#: both refuse a second spelling of the node's ``seed`` (which threads as
#: ``random_state``). ``whiten`` is refused for a different reason: it
#: changes PCA's projection to need ``singular_values_`` in the state,
#: which this node does not store. The validator reads THIS table — one
#: owner, so a name added here is refused the same day, and a name dropped
#: here stops being refused.
_REDUCTION_SHADOWED_KNOBS = {
    "n_components": "declare params.n_components instead, the one knob this "
                    "node threads and records",
    "random_state": "declare params.seed instead, the one knob this node "
                    "threads as random_state",
    "seed": "declare params.seed instead, the one knob this node threads as "
            "random_state",
    "whiten": "whitened PCA projects with components_.T scaled by the "
              "singular values, which this node does not store — it computes "
              "a plain matrix multiply",
}


def _reduction_number(value):
    """A component/mean coordinate as a finite ``float``, or ``None``.

    The envelope's own number rule (:func:`~dskit.pipeline.records.number_ok`,
    which excludes ``bool``) plus the conversion the JSON state stores.
    ``numpy.float64`` passes because it IS a ``float`` subclass; a narrower
    scalar coming back would mean the estimator invented a precision this
    node never gave it, and refusing by name beats storing a value the JSON
    state cannot round-trip.
    """
    return float(value) if number_ok(value) else None


def _reduction_rows(value):
    """``value`` as a list of lists (numpy rows included), or ``None``.

    A string is iterable but is not a list of points, so both the outer
    and the inner shape must be a sequence rather than merely iterable.
    """
    if isinstance(value, (str, bytes, Mapping)):
        return None
    try:
        rows = list(value)
    except TypeError:
        return None
    out = []
    for row in rows:
        if isinstance(row, (str, bytes, Mapping)):
            return None
        try:
            out.append(list(row))
        except TypeError:
            return None
    return out


def _reduction_flat(value):
    """``value`` as a flat list of scalars (a numpy 1-D row), or ``None``."""
    if isinstance(value, (str, bytes, Mapping)):
        return None
    try:
        return list(value)
    except TypeError:
        return None


def _reduction_geometry_problems(components, mean, width, n_components, *, mean_expected):
    """Ways a ``(components, mean)`` pair is not a usable reduction.

    ONE rule asked TWICE: of what a fit just extracted from an estimator,
    and of what a load restored from JSON. A second copy is exactly where a
    state this version writes and the next refuses would come from.

    Parameters
    ----------
    components : list of list, or None
        The component points, already normalized by :func:`_reduction_rows`;
        ``None`` means the value was not a list of points at all.
    mean : object
        The centering vector RAW. Ignored when ``mean_expected`` is false.
    width : int
        The number of declared features every component and the mean span.
    n_components : int
        The declared projected width the components must equal.
    mean_expected : bool
        Whether a mean is required (``pca``) — when true, ``mean`` must
        flatten to a width-length list of finite numbers, and a ``None`` or
        scalar is refused rather than conflated with an absent one.

    Returns
    -------
    list of str
        One problem per broken invariant; empty when the pair is usable.
    """
    if components is None:
        return ["components is not a list of points"]
    problems = []
    if len(components) != n_components:
        problems.append(
            f"components has {len(components)} row(s), n_components is "
            f"{n_components} — sklearn clamps a too-large n_components to "
            "the sample count, and a silent clamp would emit fewer columns "
            "than the document declared"
        )
    for i, row in enumerate(components):
        if len(row) != width:
            problems.append(
                f"components[{i}] has {len(row)} value(s), not the {width} "
                "declared feature(s)"
            )
        for j, value in enumerate(row):
            if _reduction_number(value) is None:
                problems.append(
                    f"components[{i}][{j}] is {value!r}, not a finite number"
                )
    if mean_expected:
        mean_flat = _reduction_flat(mean)
        if mean_flat is None:
            problems.append(f"mean is {mean!r}, not a list of numbers")
        else:
            if len(mean_flat) != width:
                problems.append(
                    f"mean has {len(mean_flat)} value(s), not the {width} "
                    "declared feature(s)"
                )
            for j, value in enumerate(mean_flat):
                if _reduction_number(value) is None:
                    problems.append(
                        f"mean[{j}] is {value!r}, not a finite number"
                    )
    return problems

# ---------------------------------------------------------------------------
# The multi-head bundle artifact (ADR-0114 Phase 2) — one joblib file
# holding a NAMED MAPPING of fitted estimators, plus one JSON manifest.
# S2-A generalized: the digest covers the joblib bytes AND every
# schema-bearing manifest field, exactly as :func:`_content_hash` does for
# one estimator (see the module docstring's own description of that
# rule) — this section is the same doorway, widened from one estimator
# to a named ORDERED set of them, for the ten-head final-model release
# (`children/intraday_equities/intraday_equities/final_model.py`).
# ---------------------------------------------------------------------------

#: The on-disk multi-head bundle format this pack writes and the only one
#: it loads. Distinct from :data:`_ARTIFACT_FORMAT`: one estimator and a
#: named mapping of them share the joblib+sidecar SHAPE but not the
#: schema, so the two formats are never confused for each other.
_BUNDLE_FORMAT = "sklearn-bundle-joblib-v1"

#: A head name must be a plain identifier — letters, digits, ``_`` or
#: ``-``, 1..64 characters. Refused rather than merely discouraged: a
#: head name is the one caller-supplied string this doorway threads
#: through untouched, and while nothing here builds a filesystem path
#: FROM one today, refusing ``/``/``..`` components outright means no
#: future caller of ``write_bundle`` can be tricked into escaping the
#: bundle's own directory through one (ADR-0114 Phase 2's "path escape"
#: refusal).
_HEAD_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

#: Manifest keys the bundle loader cannot proceed without.
_BUNDLE_MANIFEST_REQUIRED = (
    "categorical_encoding",
    "feature_order",
    "format",
    "head_params",
    "heads",
    "predict_checksum",
    "predict_fixture",
    "surviving_features",
    "training_identities",
)

#: Manifest fields the content digest does NOT cover: ``sha256`` records
#: the digest itself (it cannot cover its own value), and
#: ``library_versions`` is provenance the loader never enforces — the
#: same S2-A exclusion :data:`_UNHASHED_SIDECAR_FIELDS` makes for the
#: single-estimator artifact's ``library_version``. EVERYTHING else —
#: ``heads``, ``head_params``, ``feature_order``, ``surviving_features``,
#: ``categorical_encoding``, ``training_identities``, ``predict_fixture``,
#: ``predict_checksum``, ``format`` — is hash material.
_UNHASHED_BUNDLE_FIELDS = ("sha256", "library_versions")


# ---------------------------------------------------------------------------
# Validation helpers (total: return problems, never raise)
# ---------------------------------------------------------------------------


#: Default-deny on this class's own knobs. One definition, in ``node.py``
#: beside the ``validate_params`` protocol it serves.
_reject_unknown = reject_unknown_params


def _import_path_problems(name, value, *, example):
    """Problems with a dotted import-path STRING — shape only, checked at
    plan; whether it imports is the run's question (the library may not
    exist on the planning machine, by design)."""
    if not isinstance(value, str) or not value:
        return [
            f"{name} must be a dotted import path string like {example!r}, got {value!r}"
        ]
    parts = value.split(".")
    if len(parts) < 2 or not all(p.isidentifier() for p in parts):
        return [
            f"{name} must be a dotted import path (module.ClassName) like "
            f"{example!r}, got {value!r}"
        ]
    return []


def _feature_list_problems(name, value):
    """Problems with a feature-key list — non-empty, distinct, non-empty
    strings. Duplicates would silently double a column's weight."""
    if not isinstance(value, list) or not value:
        return [f"{name} must be a non-empty list of row keys, got {value!r}"]
    problems, seen, dupes = [], set(), set()
    for item in value:
        if not isinstance(item, str) or not item:
            problems.append(f"{name} entries must be non-empty strings, got {item!r}")
            continue
        if item in seen:
            dupes.add(item)
        seen.add(item)
    if dupes:
        problems.append(
            f"{name} repeats {sorted(dupes)} — feature keys must be distinct"
        )
    return problems


def _seed_problems(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return [
            f"seed must be an int (omit the key for an unseeded fit), got {value!r}"
        ]
    if not 0 <= value < _SEED_MAX:
        return [f"seed must lie in [0, 2**32), got {value!r}"]
    return []


def _kwargs_problems(name, value):
    """Shape only: a dict with string keys. What is INSIDE is the
    constructor's contract — a typo'd nested key ([[I-227]]) surfaces as
    the constructor's own refusal at fit time, wrapped by name.

    One rule for every kwargs block this pack forwards to a library
    constructor (``estimator_params``, ``selector_params``,
    ``algorithm_params``): the shape question is identical, and a second
    copy would be the place they drifted.

    Deliberately NOT tightened to require a non-EMPTY key, though no
    callable can take ``**{"": 1}``. This rule is also what
    :func:`load_bundle` grades a written manifest by
    (``_bundle_head_params_problems``), and ``head_params`` is hash
    material — so narrowing what it accepts would strand multi-head
    bundles that already exist on disk, with no repair path: editing the
    manifest to remove the key moves the content hash. A member that
    wants the stricter rule narrows it for ITSELF
    (:meth:`SklearnSegment._algorithm_problems`), which reaches no stored
    artifact.
    """
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        return [
            f"{name} must be a dict of constructor kwargs with "
            f"string keys, got {value!r}"
        ]
    return []


def _segment_number(value):
    """A center coordinate as a finite ``float``, or ``None``.

    The envelope's own number rule (:func:`~dskit.pipeline.records.number_ok`,
    which excludes ``bool``) plus the conversion the JSON state stores.

    ``numpy.float64`` passes because it IS a ``float`` subclass; a
    ``float32`` or an ``int64`` would not, and that is deliberate rather
    than lucky. The matrix handed to the estimator is built from Python
    floats by :func:`_design_matrix`, so every catalog member answers
    ``float64`` centers — a narrower scalar coming back would mean the
    estimator invented a precision this node never gave it, and refusing
    by name beats storing a value the JSON state cannot round-trip.
    """
    return float(value) if number_ok(value) else None


def _segment_label(value):
    """A center label as an exact non-negative ``int``, or ``None``.

    THREE independent conditions, and an ``or``-combined implementation
    could half-satisfy any of them: exact integrality (``0.5`` names no
    center), ``bool``-exclusion (``True`` is an ``int`` in Python and
    would otherwise pass as the label ``1`` — ``records.number_ok``'s own
    documented hazard), and non-negativity. ``__index__`` is what lets a
    numpy integer — which sklearn's ``subcluster_labels_`` is made of —
    answer as the exact int it is, while a float never does.
    """
    if isinstance(value, bool):
        return None
    try:
        exact = value.__index__()
    except (AttributeError, TypeError, ValueError):
        return None
    return exact if exact >= 0 else None


def _segment_rows(value):
    """``value`` as a list of lists (numpy rows included), or ``None``.

    A string is iterable but is not a list of points, so both the outer
    and the inner shape must be a sequence rather than merely iterable.
    """
    if isinstance(value, (str, bytes, Mapping)):
        return None
    try:
        rows = list(value)
    except TypeError:
        return None
    out = []
    for row in rows:
        if isinstance(row, (str, bytes, Mapping)):
            return None
        try:
            out.append(list(row))
        except TypeError:
            return None
    return out


def _segment_geometry_problems(centers, labels, width):
    """Ways a ``(centers, center_labels)`` pair is not a usable segmentation.

    ONE rule asked TWICE: of what a fit just extracted from an estimator,
    and of what a load restored from JSON. A second copy is exactly where
    a state this version writes and the next refuses would come from.

    Parameters
    ----------
    centers : list of list, or None
        The center points, already normalized by :func:`_segment_rows`;
        ``None`` means the value was not a list of points at all.
    labels : list, or None
        One label per center; ``None`` means the value was not a list.
    width : int
        How many coordinates a center must carry — the declared feature
        count.

    Returns
    -------
    list of str
        One problem per broken invariant; empty when every row can be
        assigned from these centers.
    """
    problems = []
    if not centers:
        problems.append(
            f"centers must be a non-empty list of points — there are no "
            f"centers to assign from, got {centers!r}"
        )
    else:
        for i, center in enumerate(centers):
            if len(center) != width:
                problems.append(
                    f"centers[{i}] has width {len(center)}, not the {width} "
                    "the declared features need — every center is a point in "
                    "the SAME space"
                )
                continue
            problems += [
                f"centers[{i}][{j}] is {value!r}, not a finite real number"
                for j, value in enumerate(center)
                if _segment_number(value) is None
            ]
    if not labels:
        problems.append(
            f"center_labels must be a non-empty list, one per center, got "
            f"{labels!r}"
        )
        return problems
    problems += [
        f"center_labels[{i}] is {label!r}, not an exact non-negative "
        "integer (a bool is not one)"
        for i, label in enumerate(labels)
        if _segment_label(label) is None
    ]
    if centers and len(labels) != len(centers):
        problems.append(
            f"center_labels carries {len(labels)} entr(ies) for "
            f"{len(centers)} center(s) — exactly one label per center"
        )
    return problems


def _non_train_fit_split_problem(split):
    """The literal-``"train"`` rule, or ``None`` — asked at BOTH gates.

    A segmentation fitted on val, cal or test leaks exactly the way the
    fitted family exists to prevent, and the family's own
    ``validate_params`` cannot refuse it: that classmethod is mode-blind,
    so it must keep accepting every ``SPLIT_NAMES`` value (a load-mode
    document lawfully restates the split its artifact saw). The narrowing
    therefore lives downstream, where mode IS known, at the two places
    that can reach a fit — and it is ONE function so the two cannot drift
    into disagreeing about what "train" means.
    """
    if split == _TRAIN_SPLIT:
        return None
    return (
        f"fit_split is {split!r}, but a segmentation may only be LEARNED "
        f"from {_TRAIN_SPLIT!r} — every other split is held out, and a "
        "segment fitted on one of them would carry held-out structure "
        "into the rows a model is scored on"
    )


def _predict_method_problems(value):
    if not isinstance(value, str) or value not in _PREDICT_METHODS:
        return [
            f"predict_method must be one of {list(_PREDICT_METHODS)}, got {value!r}"
        ]
    return []


# ---------------------------------------------------------------------------
# Row access + the feature matrix
# ---------------------------------------------------------------------------


def _row_value(row, name):
    """``(present, value)`` for one field — mappings by KEY, everything
    else by attribute. Mapping-first is load-bearing: a dict row with a
    feature named ``"items"`` must yield the VALUE, never the bound
    ``dict.items`` method an attr-first lookup would find."""
    if isinstance(row, Mapping):
        if name in row:
            return True, row[name]
        return False, None
    if hasattr(row, name):
        return True, getattr(row, name)
    return False, None


def _finite_number(value):
    """``float(value)`` when value is a finite real number (bools count,
    as 0/1); ``None`` otherwise. Strings are NOT coerced — ``"0.5"`` in a
    numeric column is corruption to report, not data to launder."""
    if not isinstance(value, (bool, int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _row_vector(row, index, columns, where):
    """One row's finite numbers for ``columns``, or a refusal naming the
    row and the key. Silently dropping a row would make ``n_rows`` a lie
    about what the library saw."""
    vector = []
    # The _row_value + _finite_number rules, inlined: this runs once per
    # cell of the fit matrix. The mapping test is per row (a row does not
    # change kind between its columns), and an exact finite float is
    # already what _finite_number would return (float(x) is x).
    mapping = isinstance(row, Mapping)
    for name in columns:
        if mapping:
            present = name in row
            value = row[name] if present else None
        else:
            present = hasattr(row, name)
            value = getattr(row, name) if present else None
        if not present or value is None:
            raise ValueError(
                f"{where}: row {index} carries no {name!r} — every row must "
                "carry every column the fit reads (cut or repair the stream "
                "upstream; a silently dropped row would misreport the fit)"
            )
        if type(value) is float and math.isfinite(value):
            vector.append(value)
            continue
        number = _finite_number(value)
        if number is None:
            raise ValueError(
                f"{where}: row {index} field {name!r} is {value!r}, not a "
                "finite number — corrupt input, refused by name"
            )
        vector.append(number)
    return vector


def _refuse_zero_rows(rows, where):
    """Refuse an empty fit stream by name."""
    if not rows:
        raise ValueError(
            f"{where}: cannot fit on zero rows — wire a non-empty rows input"
        )


def _label_keys(label):
    """One label key or a tuple of keys (ADR-0049)."""
    if isinstance(label, str):
        return (label,)
    return tuple(label)


def _fit_matrix(rows, features, label, where):
    """``(X, y)`` from the wired rows — every feature and the label, on
    every row, or a refusal naming the row and the key."""
    _refuse_zero_rows(rows, where)
    keys = _label_keys(label)
    columns = (*features, *keys)
    matrix, targets = [], []
    for i, row in enumerate(rows):
        vector = _row_vector(row, i, columns, where)
        matrix.append(vector[:-len(keys)])
        chunk = vector[-len(keys):]
        targets.append(chunk if len(keys) > 1 else chunk[0])
    return matrix, targets


def _design_matrix(rows, features, where):
    """``X`` alone, by the same row rule — what an UNSUPERVISED fit reads
    (a variance threshold has no target to be given)."""
    _refuse_zero_rows(rows, where)
    return [_row_vector(row, i, features, where) for i, row in enumerate(rows)]


# ---------------------------------------------------------------------------
# The run-path imports (heavy, function-local by doctrine)
# ---------------------------------------------------------------------------


def _import_object(path, where, subject="estimator"):
    """The object behind a dotted path — or a refusal naming the path.

    Import errors here are the honest 'library not installed / path typo'
    answer, delivered at execute where the library is due. ``subject``
    names what the document was pointing at, because a pack that resolves
    THREE kinds of path (an estimator class, a selector class, a scoring
    FUNCTION) must say which one it could not find.
    """
    import importlib

    module_name, _, attr_name = path.rpartition(".")
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ValueError(
            f"{where}: cannot import {subject} {path!r} ({exc}) — is the "
            "library installed on this machine, and the path spelled as "
            "module.ClassName?"
        ) from exc
    obj = getattr(module, attr_name, None)
    if obj is None:
        raise ValueError(
            f"{where}: module {module_name!r} has no attribute {attr_name!r} — "
            f"{subject} {path!r} does not exist"
        )
    return obj


def _import_estimator(path, where):
    """The estimator CLASS behind a dotted path — or a refusal naming the
    path. An estimator is a thing that fits."""
    est_cls = _import_object(path, where)
    if not callable(getattr(est_cls, "fit", None)):
        raise ValueError(f"{where}: {path!r} has no fit method — not an estimator")
    return est_cls


def _import_selector(path, where):
    """The selector CLASS behind a dotted path — or a refusal naming the
    path and the method it lacks.

    A selector is an estimator that also REPORTS which columns survived,
    which in sklearn is spelled ``get_support``. Every selector in the
    library has it (``VarianceThreshold``, ``SelectKBest``, ``RFE``,
    ``SelectFromModel``, …), so requiring it is how this doorway stays a
    doorway instead of a registry of the classes someone remembered.
    """
    cls_ = _import_object(path, where, subject="selector")
    for method in _SELECTOR_METHODS:
        if not callable(getattr(cls_, method, None)):
            raise ValueError(
                f"{where}: {path!r} has no {method} method — a feature "
                f"selector must fit and then report which columns survived "
                f"({'/'.join(_SELECTOR_METHODS)}); {path!r} is not one"
            )
    return cls_


def _import_callable(path, where, subject):
    """The FUNCTION behind a dotted path — or a refusal naming it. A
    scoring function is passed to the selector, never instantiated."""
    obj = _import_object(path, where, subject=subject)
    if not callable(obj):
        raise ValueError(
            f"{where}: {subject} {path!r} is not callable — it must be a "
            "function the selector can score columns with"
        )
    return obj


def _construct(cls_, kwargs, path, where, kwargs_name):
    """Instantiate ``cls_`` with ``kwargs`` — or refuse naming the path
    and the block the kwargs came from."""
    try:
        return cls_(**kwargs)
    except TypeError as exc:
        raise ValueError(
            f"{where}: {path} rejected {kwargs_name} ({exc}) — a typo'd "
            "nested knob is caught here, by the constructor, not at plan "
            "(I-227)"
        ) from exc


def _apply_seed(estimator, seed, path, where):
    """Thread ``seed`` into ``random_state`` — or refuse by name when the
    estimator would never read it (a knob nothing consumes is a config
    lie). A ``seed`` of ``None`` is a no-op. Shared by every node here that
    fits an estimator from a document."""
    if seed is None:
        return
    get_params = getattr(estimator, "get_params", None)
    if callable(get_params) and "random_state" in get_params():
        estimator.set_params(random_state=seed)
        return
    raise ValueError(
        f"{where}: seed={seed} but {path} accepts no random_state — "
        "drop the seed, or choose an estimator that takes one (a seed "
        "the estimator never reads is a config lie)"
    )


def _library_version(path):
    """The top-level library version behind a dotted path, when knowable —
    provenance only, never identity. Shared by :class:`SklearnFit` (its
    single-estimator sidecar) and the bundle writer below (its per-library
    ``library_versions`` map) — one owner, never two copies of the same
    ``sys.modules`` lookup."""
    module = sys.modules.get(path.split(".", 1)[0])
    version = getattr(module, "__version__", None)
    return version if isinstance(version, str) else None


def _canonical_digest(value):
    """Lowercase sha256 of a value's canonical JSON.

    Sorted keys, compact separators, NaN and Infinity refused (they are not
    JSON, and a digest some writers can produce and others cannot is not an
    identity), UTF-8 encoded. A reduction's ``reduction_model_id`` asks this
    of its state; the bundle's prediction checksum asks the same question of
    a different payload and reuses the recipe.
    """
    canon = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _content_hash(path, sidecar):
    """The artifact's identity: model bytes + the sidecar's schema (S2-A).

    sha256 over the ``.joblib`` bytes, a NUL separator, then the canonical
    JSON of every sidecar field outside
    :data:`_UNHASHED_SIDECAR_FIELDS`. Folding the sidecar in is what makes
    a relabelled estimator or a reordered feature list fail verification
    instead of loading clean — the sidecar IS the schema this pack serves
    with, so it must be as tamper-evident as the model file.
    """
    material = {k: v for k, v in sidecar.items() if k not in _UNHASHED_SIDECAR_FIELDS}
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    digest.update(b"\0")
    digest.update(
        json.dumps(
            material, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    )
    return digest.hexdigest()


def _load_artifact(artifact, where):
    """``(estimator, sidecar)`` from a pinned artifact — or a refusal
    naming exactly what is wrong. Every refusal names the artifact (and
    the load), so a document can never half-load in silence."""
    if not isinstance(artifact, str) or not artifact:
        raise ValueError(
            f"{where}: loading requires a pinned artifact path, got {artifact!r}"
        )
    if not os.path.isfile(artifact):
        raise ValueError(
            f"{where}: artifact {artifact!r} does not exist — nothing to load"
        )
    sidecar_path = artifact + ".json"
    if not os.path.isfile(sidecar_path):
        raise ValueError(
            f"{where}: artifact sidecar {sidecar_path!r} is missing — refusing "
            "to load a model whose provenance cannot be verified"
        )
    try:
        with open(sidecar_path, encoding="utf-8") as fh:
            sidecar = json.load(fh)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"{where}: artifact sidecar {sidecar_path!r} is not readable JSON "
            f"({exc}) — refusing to load"
        ) from exc
    if not isinstance(sidecar, dict) or sidecar.get("format") != _ARTIFACT_FORMAT:
        raise ValueError(
            f"{where}: artifact {artifact!r} sidecar declares format "
            f"{sidecar.get('format') if isinstance(sidecar, dict) else sidecar!r}, "
            f"this pack loads {_ARTIFACT_FORMAT!r} only"
        )
    missing = [k for k in _SIDECAR_REQUIRED if k not in sidecar]
    if missing:
        raise ValueError(
            f"{where}: artifact {artifact!r} sidecar is missing {missing} — "
            "refusing to load an under-described model"
        )
    problems = _feature_list_problems("features", sidecar["features"])
    problems += _predict_method_problems(sidecar["predict_method"])
    # Shape-checked BEFORE it is imported below: the estimator path is now
    # read on the load path too, and junk there must refuse by name rather
    # than crash inside the importer.
    problems += _import_path_problems(
        "estimator", sidecar["estimator"], example="sklearn.linear_model.Ridge"
    )
    n_rows = sidecar["n_rows"]
    if isinstance(n_rows, bool) or not isinstance(n_rows, int) or n_rows < 0:
        problems.append(f"n_rows must be a non-negative int, got {n_rows!r}")
    if problems:
        raise ValueError(
            f"{where}: artifact {artifact!r} sidecar is malformed: "
            + "; ".join(problems)
        )
    actual = _content_hash(artifact, sidecar)
    if actual != sidecar["sha256"]:
        raise ValueError(
            f"{where}: artifact {artifact!r} content hash {actual[:16]}… does "
            f"not match its sidecar ({str(sidecar['sha256'])[:16]}…) — the "
            "model file or its sidecar changed since it was written (the "
            "hash covers both); refusing to load"
        )
    declared = _import_estimator(sidecar["estimator"], where)
    import joblib

    try:
        estimator = joblib.load(artifact)
    except Exception as exc:  # noqa: BLE001 - any unpickling failure is the answer
        raise ValueError(
            f"{where}: artifact {artifact!r} failed to load ({exc}) — the "
            "file is not a joblib model this environment can restore"
        ) from exc
    if not isinstance(estimator, declared):
        raise ValueError(
            f"{where}: artifact {artifact!r} restored a "
            f"{type(estimator).__name__}, but its sidecar declares "
            f"{sidecar['estimator']!r} — refusing a relabelled model (the "
            "estimator class is identity, not a label)"
        )
    return estimator, sidecar


def _identity_mismatches(sidecar, params):
    """Fields where the pinned artifact contradicts the loading node's
    params — a load that ran anyway would be a document lying about which
    model it used."""
    declared = {
        "estimator": params.get("estimator"),
        "estimator_params": params.get("estimator_params") or {},
        "features": list(params.get("features") or []),
        "label": params.get("label"),
        "predict_method": params.get("predict_method", "predict"),
        "seed": params.get("seed"),
    }
    out = []
    for name, want in declared.items():
        got = sidecar.get(name)
        if got != want:
            out.append(f"{name}: artifact carries {got!r}, params declare {want!r}")
    return out


# ---------------------------------------------------------------------------
# The multi-head bundle artifact (ADR-0114 Phase 2)
# ---------------------------------------------------------------------------


def _exact_head_keys_problems(label, heads, mapping):
    """Problems where ``mapping``'s keys do not exactly equal ``heads``.

    One rule shared by ``estimators``, ``head_params``, ``surviving_features``
    and ``training_identities`` — each is a per-head mapping, and a caller
    who forgot a head, duplicated one under a second name, or carried an
    extra must be told BY NAME which mapping and which head, never merely
    "shapes differ"."""
    if not isinstance(mapping, Mapping):
        return [f"{label} must be a mapping keyed by every declared head name"]
    declared = list(heads)
    missing = [h for h in declared if h not in mapping]
    extra = sorted(k for k in mapping if k not in declared)
    problems = []
    if missing:
        problems.append(f"{label} is missing declared head(s) {missing!r}")
    if extra:
        problems.append(f"{label} carries undeclared head(s) {extra!r}")
    return problems


def _bundle_head_list_problems(heads):
    """Problems with the declared, ORDERED head-name list itself: a
    non-empty list of distinct, path-safe identifiers."""
    if not isinstance(heads, (list, tuple)) or not heads:
        return ["heads must be a non-empty list of head-name strings"]
    problems = []
    seen = set()
    for name in heads:
        if not isinstance(name, str) or not _HEAD_NAME_RE.match(name):
            problems.append(
                f"head name {name!r} must be a non-empty string of letters, "
                "digits, '_' or '-' (at most 64 chars) — no path separators "
                "or '.' components, so a head name can never be used to "
                "escape the bundle's own directory"
            )
            continue
        if name in seen:
            problems.append(f"heads repeats {name!r} — head names must be distinct")
        seen.add(name)
    return problems


def _bundle_head_params_problems(heads, head_params):
    """Problems with the per-head constructor-identity mapping: each head
    names its own ``estimator`` (dotted path — this is what a LOAD-time
    isinstance check verifies against, per head) and its own
    ``estimator_params`` kwargs — no more, no fewer."""
    problems = _exact_head_keys_problems("head_params", heads, head_params)
    if problems:
        return problems
    for name in heads:
        entry = head_params.get(name)
        if not isinstance(entry, Mapping) or set(entry) != {
            "estimator", "estimator_params",
        }:
            problems.append(
                f"head_params[{name!r}] must be exactly "
                "{'estimator': <dotted path>, 'estimator_params': <dict>}, "
                f"got {entry!r}"
            )
            continue
        problems += _import_path_problems(
            f"head_params[{name!r}].estimator", entry["estimator"],
            example="sklearn.linear_model.Ridge",
        )
        problems += _kwargs_problems(
            f"head_params[{name!r}].estimator_params", entry["estimator_params"]
        )
    return problems


def _bundle_surviving_features_problems(heads, feature_order, surviving_features):
    """Problems with the per-head surviving-column list: each must be a
    non-empty, distinct list of names that are actually IN
    ``feature_order`` — nothing here requires every head to agree (a
    generic caller's heads may mask differently), only that what survives
    was a real candidate."""
    problems = _exact_head_keys_problems(
        "surviving_features", heads, surviving_features
    )
    if problems:
        return problems
    order_set = set(feature_order) if isinstance(feature_order, list) else set()
    for name in heads:
        value = surviving_features.get(name)
        problems += _feature_list_problems(f"surviving_features[{name!r}]", value)
        if isinstance(value, list) and order_set:
            unknown = [f for f in value if f not in order_set]
            if unknown:
                problems.append(
                    f"surviving_features[{name!r}] names {unknown} not "
                    "present in feature_order"
                )
    return problems


def _bundle_categorical_encoding_problems(feature_order, categorical_encoding):
    """Problems with the category map: a JSON-safe mapping whose keys are
    all actual candidate columns."""
    if not isinstance(categorical_encoding, Mapping):
        return ["categorical_encoding must be a mapping of feature name -> encoding"]
    order_set = set(feature_order) if isinstance(feature_order, list) else set()
    problems = [
        f"categorical_encoding names {key!r}, not present in feature_order"
        for key in categorical_encoding
        if order_set and key not in order_set
    ]
    try:
        json.dumps(dict(categorical_encoding), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        problems.append("categorical_encoding must be canonical-JSON-safe")
    return problems


def _bundle_training_identities_problems(heads, training_identities):
    """Problems with the per-head training-identity/cuts mapping: a
    JSON-safe dict per head — the caller's own cuts/seed/row-count
    vocabulary, opaque to this generic doorway."""
    problems = _exact_head_keys_problems(
        "training_identities", heads, training_identities
    )
    if problems:
        return problems
    for name in heads:
        value = training_identities.get(name)
        if not isinstance(value, Mapping):
            problems.append(f"training_identities[{name!r}] must be a mapping")
            continue
        try:
            json.dumps(dict(value), sort_keys=True, allow_nan=False)
        except (TypeError, ValueError):
            problems.append(
                f"training_identities[{name!r}] must be canonical-JSON-safe"
            )
    return problems


def _bundle_predict_fixture_problems(feature_order, predict_fixture):
    """Problems with the deterministic prediction fixture: a non-empty
    list of rows, each carrying one finite number per declared feature —
    the same row shape :func:`_row_vector` already enforces for a fit
    stream, restated here because this fixture never passes through
    that function (it is replayed through already-fitted estimators)."""
    width = len(feature_order) if isinstance(feature_order, list) else None
    if not isinstance(predict_fixture, list) or not predict_fixture:
        return ["predict_fixture must be a non-empty list of rows"]
    problems = []
    for i, row in enumerate(predict_fixture):
        if not isinstance(row, (list, tuple)) or (
            width is not None and len(row) != width
        ):
            problems.append(
                f"predict_fixture row {i} must carry {width} value(s), one "
                "per feature_order column"
            )
            continue
        if any(_finite_number(value) is None for value in row):
            problems.append(
                f"predict_fixture row {i} carries a non-finite or "
                "non-numeric value"
            )
    return problems


def _bundle_content_hash(path, manifest):
    """The bundle's identity: joblib bytes + the manifest's schema (S2-A,
    generalized from :func:`_content_hash` to a named mapping of heads).
    sha256 over the ``.joblib`` bytes, a NUL separator, then the canonical
    JSON of every manifest field outside :data:`_UNHASHED_BUNDLE_FIELDS`."""
    material = {
        k: v for k, v in manifest.items() if k not in _UNHASHED_BUNDLE_FIELDS
    }
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    digest.update(b"\0")
    digest.update(
        json.dumps(
            material, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    )
    return digest.hexdigest()


def _bundle_predictions(heads, estimators, predict_fixture):
    """Each head's prediction vector over ``predict_fixture``, in head
    order — the raw material :func:`_bundle_predict_checksum` hashes."""
    import numpy as np

    matrix = np.asarray(predict_fixture, dtype=float)
    predictions = {}
    for name in heads:
        raw = estimators[name].predict(matrix)
        predictions[name] = [float(v) for v in np.ravel(raw)]
    return predictions


def _canonical_digest(value):
    """Lowercase sha256 of a value's canonical JSON — this pack's ONE recipe.

    Sorted keys, compact separators, NaN and Infinity refused (they are
    not JSON, and a digest some writers can produce and others cannot is
    not an identity), UTF-8 encoded. The multi-head bundle's prediction
    checksum and a segmentation's ``segment_model_id`` are the same
    question about different payloads, so they ask one function rather
    than keeping two copies that drift the day either loosens.
    """
    canon = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _bundle_predict_checksum(predictions):
    """sha256 of the canonical JSON of a ``{head: [prediction, ...]}`` map —
    the DETERMINISTIC prediction checksum the plan names: replaying the
    same fixture through the same (or a restored) mapping always yields
    the same digest, so a load can PROVE it reproduced write-time beliefs,
    not merely that the bytes on disk are unchanged."""
    return _canonical_digest(predictions)


def _dump_bundle_joblib(path, mapping):
    """Write ``mapping`` to ``path`` as one joblib file, ATOMICALLY: dump
    to memory first, then land the bytes via :func:`atomic_write` — the
    fix for the gap the module docstring calls out (:class:`SklearnFit`'s
    own ``joblib.dump(estimator, model_path)`` writes the final path
    directly and is NOT atomic; this doorway does not repeat that)."""
    import io

    import joblib

    buffer = io.BytesIO()
    joblib.dump(mapping, buffer)
    atomic_write(path, buffer.getvalue())


def _refuse_bundle_clobber(path, overwrite):
    """Refuse an existing bundle file unless the caller explicitly means
    to replace it — the same clobber-refusal convention
    ``kinds_table.FileWrite`` uses for every document-declared writer,
    restated here for a caller-declared path (this doorway is not a
    ``Node``, so there is no document param to read it from)."""
    if overwrite:
        return
    existing = [p for p in (path, path + ".json") if os.path.isfile(p)]
    if existing:
        raise ValueError(
            f"write_bundle: refusing to overwrite existing {existing} — "
            "pass overwrite=True to replace a bundle deliberately"
        )


def write_bundle(
    path,
    heads,
    estimators,
    *,
    head_params,
    feature_order,
    surviving_features,
    categorical_encoding,
    training_identities,
    predict_fixture,
    overwrite=False,
):
    """Persist a named mapping of fitted sklearn-shaped estimators as one
    joblib file plus one JSON manifest, atomically (ADR-0114 Phase 2).

    Generalizes :class:`SklearnFit`'s single-estimator artifact
    (``sklearn-joblib-v1``) to an ORDERED, NAMED set of them sharing one
    file: the ten-lead final-model release is the motivating caller
    (``children/intraday_equities/intraday_equities/final_model.py``),
    but nothing here is lead- or LightGBM-specific — ``heads`` is any
    caller-declared, path-safe name list. The digest covers the joblib
    bytes AND every schema-bearing manifest field (S2-A, the same rule
    :func:`_content_hash` already enforces for one estimator), so a
    relabelled head, a reordered feature list, a rewritten cut, or a
    changed checksum all fail LOAD, never merely a changed model file.

    Parameters
    ----------
    path : str
        Destination for the joblib file; the manifest is written beside
        it at ``path + ".json"``. Both are written atomically
        (same-directory temp file, fsync, replace) — an interrupted
        write leaves the previous pair intact or neither file at all,
        never a half-written one.
    heads : list of str
        The bundle's ordered, distinct head names — plain identifiers
        (letters/digits/``_``/``-``, <= 64 chars) so a head name can
        never be used to escape ``path``'s directory.
    estimators : dict
        ``head name -> fitted estimator``, keyed by EXACTLY ``heads`` —
        a missing or extra key refuses by name.
    head_params : dict
        ``head name -> {"estimator": <dotted path>, "estimator_params":
        <dict>}`` — the per-head constructor identity a LOAD-time
        isinstance check verifies each restored object against.
    feature_order : list of str
        The full candidate feature column order every head was built
        against.
    surviving_features : dict
        ``head name -> list of str``, each a subset of ``feature_order``
        naming that head's surviving columns (heads may differ).
    categorical_encoding : dict
        Feature name -> JSON-safe encoding descriptor, for columns of
        ``feature_order`` carrying a native categorical encoding.
    training_identities : dict
        ``head name -> JSON-safe dict`` of that head's own training
        identity (cuts, seed, row count, ...) — opaque to this doorway.
    predict_fixture : list
        Rows (each ``len(feature_order)`` finite numbers) replayed
        through every head to produce the deterministic
        ``predict_checksum``, and replayed again at load to verify the
        restored heads reproduce it.
    overwrite : bool
        Replace an existing bundle at ``path``/``path + ".json"``
        deliberately. Default ``False`` — an existing pair refuses.

    Returns
    -------
    dict
        The written manifest (the same object :func:`load_bundle` reads
        back and verifies).

    Raises
    ------
    ValueError
        A malformed ``heads``/``estimators``/mapping argument, an
        existing bundle with ``overwrite`` false, or a head name that
        cannot be validated as directory-safe.
    OSError
        The atomic write itself fails (open, write, fsync, or replace) —
        propagated unchanged from :func:`dskit.pipeline.node.atomic_write`.

    Examples
    --------
    Persist two tiny fitted Ridge heads sharing one feature order::

        manifest = write_bundle(
            "bundle.joblib",
            ["h01", "h02"],
            {"h01": ridge_a, "h02": ridge_b},
            head_params={
                "h01": {"estimator": "sklearn.linear_model.Ridge",
                         "estimator_params": {"alpha": 1e-6}},
                "h02": {"estimator": "sklearn.linear_model.Ridge",
                         "estimator_params": {"alpha": 1e-6}},
            },
            feature_order=["x0", "x1"],
            surviving_features={"h01": ["x0", "x1"], "h02": ["x0", "x1"]},
            categorical_encoding={},
            training_identities={"h01": {"n_rows": 4}, "h02": {"n_rows": 4}},
            predict_fixture=[[0.5, 0.5]],
        )
        manifest["heads"]
        # -> ["h01", "h02"]
    """
    where = "write_bundle"
    problems = _bundle_head_list_problems(heads)
    problems += _exact_head_keys_problems("estimators", heads, estimators)
    problems += _bundle_head_params_problems(heads, head_params)
    problems += _feature_list_problems("feature_order", feature_order)
    problems += _bundle_surviving_features_problems(
        heads, feature_order, surviving_features
    )
    problems += _bundle_categorical_encoding_problems(
        feature_order, categorical_encoding
    )
    problems += _bundle_training_identities_problems(heads, training_identities)
    problems += _bundle_predict_fixture_problems(feature_order, predict_fixture)
    if problems:
        raise ValueError(f"{where}: " + "; ".join(problems))

    _refuse_bundle_clobber(path, overwrite)

    ordered_estimators = {name: estimators[name] for name in heads}
    predictions = _bundle_predictions(heads, ordered_estimators, predict_fixture)
    libraries = sorted({head_params[name]["estimator"].split(".", 1)[0] for name in heads})

    manifest = {
        "format": _BUNDLE_FORMAT,
        "heads": list(heads),
        "head_params": {
            name: {
                "estimator": head_params[name]["estimator"],
                "estimator_params": dict(head_params[name]["estimator_params"]),
            }
            for name in heads
        },
        "feature_order": list(feature_order),
        "surviving_features": {
            name: list(surviving_features[name]) for name in heads
        },
        "categorical_encoding": dict(categorical_encoding),
        "training_identities": {
            name: dict(training_identities[name]) for name in heads
        },
        "predict_fixture": [list(row) for row in predict_fixture],
        "predict_checksum": _bundle_predict_checksum(predictions),
        "library_versions": {lib: _library_version(lib) for lib in libraries},
    }

    # The joblib file is written FIRST (and atomically) so the digest
    # below can hash its final bytes; the manifest is written LAST,
    # atomically, so an interrupted run never leaves a manifest that
    # claims a joblib file that is not actually on disk.
    _dump_bundle_joblib(path, ordered_estimators)
    manifest["sha256"] = _bundle_content_hash(path, manifest)
    atomic_write(
        path + ".json",
        json.dumps(
            manifest, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8"),
    )
    return manifest


def load_bundle(path):
    """Restore a bundle :func:`write_bundle` wrote, hash-verified and
    never refitted (ADR-0114 Phase 2).

    Refuses, by name: a missing bundle or manifest file; a manifest
    declaring the wrong ``format`` or missing a required field; a content
    hash that does not match (any schema-bearing manifest field OR the
    joblib bytes changed since write); a restored head whose class is not
    an instance of what its manifest declares (a relabelled model); and a
    predict-checksum replay that disagrees with the manifest's pinned
    value (the restored heads do not reproduce write-time beliefs, even
    when the on-disk bytes were untouched — e.g. a hostile or corrupted
    in-memory deserialize).

    Parameters
    ----------
    path : str
        The joblib file path written by :func:`write_bundle`; its
        manifest is read from ``path + ".json"``.

    Returns
    -------
    EstimatorBundle
        The restored, verified bundle.

    Raises
    ------
    ValueError
        Any of the refusals above.

    Examples
    --------
    Restore a bundle and predict with one head::

        bundle = load_bundle("bundle.joblib")
        bundle.predict("h01", x)
        # -> one prediction per row of x
    """
    where = "load_bundle"
    if not isinstance(path, str) or not path:
        raise ValueError(f"{where}: loading requires a pinned bundle path, got {path!r}")
    if not os.path.isfile(path):
        raise ValueError(f"{where}: bundle {path!r} does not exist — nothing to load")
    manifest_path = path + ".json"
    if not os.path.isfile(manifest_path):
        raise ValueError(
            f"{where}: bundle manifest {manifest_path!r} is missing — refusing "
            "to load a bundle whose provenance cannot be verified"
        )
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"{where}: bundle manifest {manifest_path!r} is not readable JSON "
            f"({exc}) — refusing to load"
        ) from exc
    if not isinstance(manifest, dict) or manifest.get("format") != _BUNDLE_FORMAT:
        raise ValueError(
            f"{where}: bundle {path!r} manifest declares format "
            f"{manifest.get('format') if isinstance(manifest, dict) else manifest!r}, "
            f"this pack loads {_BUNDLE_FORMAT!r} only"
        )
    missing = [k for k in _BUNDLE_MANIFEST_REQUIRED if k not in manifest]
    if missing or "sha256" not in manifest:
        raise ValueError(
            f"{where}: bundle {path!r} manifest is missing "
            f"{missing + (['sha256'] if 'sha256' not in manifest else [])} — "
            "refusing to load an under-described bundle"
        )

    heads = manifest["heads"]
    problems = _bundle_head_list_problems(heads)
    problems += _feature_list_problems("feature_order", manifest.get("feature_order"))
    problems += _bundle_head_params_problems(heads, manifest.get("head_params", {}))
    if problems:
        raise ValueError(
            f"{where}: bundle {path!r} manifest is malformed: "
            + "; ".join(problems)
        )

    actual = _bundle_content_hash(path, manifest)
    if actual != manifest["sha256"]:
        raise ValueError(
            f"{where}: bundle {path!r} content hash {actual[:16]}… does not "
            f"match its manifest ({str(manifest['sha256'])[:16]}…) — the "
            "bundle file or its manifest changed since it was written (the "
            "hash covers both); refusing to load"
        )

    import joblib

    try:
        payload = joblib.load(path)
    except Exception as exc:  # noqa: BLE001 - any unpickling failure is the answer
        raise ValueError(
            f"{where}: bundle {path!r} failed to load ({exc}) — the file is "
            "not a joblib mapping this environment can restore"
        ) from exc
    if not isinstance(payload, Mapping) or set(payload) != set(heads):
        raise ValueError(
            f"{where}: bundle {path!r} restored a payload whose head set "
            f"does not match its manifest ({sorted(heads)!r}) — refusing a "
            "relabelled bundle"
        )

    estimators = {}
    for name in heads:
        declared_path = manifest["head_params"][name]["estimator"]
        declared_cls = _import_estimator(declared_path, where)
        restored = payload[name]
        if not isinstance(restored, declared_cls):
            raise ValueError(
                f"{where}: bundle {path!r} head {name!r} restored a "
                f"{type(restored).__name__}, but its manifest declares "
                f"{declared_path!r} — refusing a relabelled model (the "
                "estimator class is identity, not a label)"
            )
        estimators[name] = restored

    predictions = _bundle_predictions(heads, estimators, manifest["predict_fixture"])
    replay = _bundle_predict_checksum(predictions)
    if replay != manifest["predict_checksum"]:
        raise ValueError(
            f"{where}: bundle {path!r} predict checksum {replay[:16]}… does "
            "not match its manifest "
            f"({str(manifest['predict_checksum'])[:16]}…) — replaying the "
            "deterministic prediction fixture through the restored heads "
            "produced different beliefs; refusing to load"
        )

    return EstimatorBundle(estimators, manifest, path)


class EstimatorBundle:
    """A verified, named mapping of fitted sklearn-shaped estimators,
    backed by one joblib file plus one JSON manifest (ADR-0114 Phase 2).

    Returned only by :func:`load_bundle` (after every refusal above has
    already passed) or held in memory straight from :func:`write_bundle`'s
    own ``estimators``/``manifest`` pair — this class itself does no
    verification, it is a plain, thin carrier over the two.

    Parameters
    ----------
    estimators : dict
        ``head name -> fitted estimator``.
    manifest : dict
        The bundle's full written/verified manifest.
    path : str
        The joblib file path this bundle was written to or loaded from.

    Examples
    --------
    Restore a written bundle and predict with one head::

        bundle = load_bundle("bundle.joblib")
        bundle.predict("h01", x)
        # -> one prediction per row of x
    """

    __slots__ = ("estimators", "manifest", "path")

    def __init__(self, estimators, manifest, path):
        self.estimators = dict(estimators)
        self.manifest = manifest
        self.path = path

    def predict(self, head, matrix):
        """The named head's prediction for ``matrix``.

        Parameters
        ----------
        head : str
            One of this bundle's head names.
        matrix : array-like
            Rows x this bundle's full ``feature_order`` width.

        Returns
        -------
        array-like
            Whatever the named head's own ``predict`` returns.

        Raises
        ------
        ValueError
            ``head`` is not one of this bundle's heads.
        """
        if head not in self.estimators:
            raise ValueError(
                f"EstimatorBundle carries no head {head!r} — has "
                f"{sorted(self.estimators)!r}"
            )
        return self.estimators[head].predict(matrix)


# ---------------------------------------------------------------------------
# The signal seam
# ---------------------------------------------------------------------------


class SklearnSignal:
    """One fitted estimator behind the toolkit's ``predict(record)`` seam.

    Adapts a record (dict or attribute object) to the estimator's feature
    vector using the fit-time ``features`` order. ``predict`` DECLINES
    (returns ``None`` — "no coverage", which the owned ``validate`` kind
    skips) when any feature is absent, ``None``, or non-finite: a missing
    input is never turned into a fabricated belief. A feature that is
    present but not a number RAISES — that is corruption, not coverage.

    ``predict_method="predict_proba"`` returns the probability of the
    POSITIVE class (``classes_[1]``) and is binary-only; anything else
    refuses by name rather than guessing which of N columns is a belief.

    Provenance rides on the object: ``artifact_path`` is the model file
    this signal came from, and ``loaded`` says whether it was RESTORED
    from a pinned artifact (True) or fitted fresh this run (False) — the
    fields a conformance ``verify_loaded`` can interrogate.
    """

    __slots__ = ("artifact_path", "estimator", "features", "loaded", "predict_method")

    def __init__(self, estimator, features, predict_method, artifact_path, *, loaded):
        self.estimator = estimator
        self.features = tuple(features)
        self.predict_method = predict_method
        self.artifact_path = artifact_path
        self.loaded = bool(loaded)

    def predict(self, record):
        """The estimator's belief for one record, or ``None`` for no
        coverage."""
        vector = []
        for name in self.features:
            present, value = _row_value(record, name)
            if not present or value is None:
                return None  # no coverage — never a fabricated belief
            number = _finite_number(value)
            if number is None:
                if isinstance(value, (bool, int, float)):
                    return None  # recorded non-finite: a miss, not coverage
                raise ValueError(
                    f"record field {name!r} is {value!r}, not a number — "
                    "corrupt input, not missing coverage"
                )
            vector.append(number)
        if self.predict_method == "predict_proba":
            row = list(self.estimator.predict_proba([vector])[0])
            if len(row) != 2:
                raise ValueError(
                    f"predict_proba returned {len(row)} classes — the "
                    "probability seam is binary-only (the belief is "
                    "P(classes_[1])); use predict_method='predict' for "
                    "multi-class or regression estimators"
                )
            return float(row[1])
        out = self.estimator.predict([vector])[0]
        if hasattr(out, "__len__") and not isinstance(out, (str, bytes)):
            return [float(item) for item in out]
        return float(out)


# ---------------------------------------------------------------------------
# The column-mask estimator wrapper (ADR-0108) — a plain fit/predict object,
# never a Node: it is named by the SAME dotted-path doorway as any other
# estimator and lives in a document's estimator_params, never on a node kind
# of its own.
# ---------------------------------------------------------------------------


def _accepts_kwarg(model, name, declared=False):
    """Report whether ``model.fit`` accepts the keyword ``name`` (or, unless ``declared``, **kwargs)."""
    import inspect

    try:
        parameters = inspect.signature(model.fit).parameters
    except (TypeError, ValueError):
        return False
    return name in parameters or (not declared and any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()
    ))


#: The keyword under which :class:`SklearnFit` (and its subclasses) pass the feature list to an
#: estimator whose ``fit`` DECLARES it by name (ADR-0342 amendment 1); ``**kwargs`` alone does not count,
#: so a routing ``fit`` (``Pipeline``, ``MultiOutputRegressor``) is called exactly as before.
_FEATURE_NAMES_KWARG = "feature_names"


#: The two spellings a wrapped estimator's ``fit`` might declare for the
#: surviving column-name list, tried in this order. Most sklearn-style
#: estimators that take one spell it plural (``feature_names``, matched
#: by this pack's own stub fixtures); LightGBM's own ``fit`` spells it
#: SINGULAR (``feature_name``) and declares no ``**kwargs``, so trying
#: only the plural leaves the one library this ADR targets never told
#: the surviving names at all.
_FEATURE_NAME_KWARGS = ("feature_names", "feature_name")


class ColumnSubsetEstimator:
    """Fit any estimator on a declared subset of columns (ADR-0108).

    A feature mask is a MODEL knob, not a second feature pipeline: this
    wraps any estimator named by DOTTED import path (``module.ClassName``,
    never the ``module:Class`` colon form a node's own ``estimator`` knob
    takes) and fits it on the columns that survive a declared ``drop`` or
    ``keep`` list of column names — exactly one of the two, never both,
    never neither. A ``drop``/``keep`` name absent from ``feature_names``,
    or a mask that would leave zero surviving columns, refuses BY NAME
    naming the offender, because a typo'd mask that quietly keeps (or
    drops) everything reports a difference that never happened.

    The surviving column names are forwarded to the wrapped estimator's
    ``fit`` under whichever of ``feature_names`` or ``feature_name`` its
    signature accepts (inspected, never assumed, tried in that order) —
    LightGBM's own ``fit`` spells it singular and takes no ``**kwargs``,
    so trying the plural alone would silently forward nothing to the one
    library this ADR is written for. ``categorical_feature`` is forwarded
    the same inspected way, subset and RE-INDEXED to the surviving
    columns, so a native categorical such as ``symbol_code`` stays
    declared categorical at its correct, shifted position instead of
    silently pointing at whatever column now sits where it used to.
    ``predict`` projects with the same column indices ``fit`` chose, and
    refuses a matrix whose column COUNT has changed since fit.

    This class expects its CALLER to forward ``feature_names`` (and,
    where one exists, ``categorical_feature``) into ``fit`` — it is a
    plain estimator, not a node, and arranges no forwarding of its own.
    It does NOT work through this pack's :class:`SklearnFit`: that node
    hands ``fit`` a list of rows, and ``fit`` reads ``x.shape``, so it
    fails with ``AttributeError``. :class:`~dskit.pipeline.libs.table_fit.SklearnTableFit`
    hands ``fit`` a NumPy matrix and forwards ``feature_names`` (never
    ``categorical_feature``); the class has no ``predict_proba``, so a
    binary score cannot read it. The path that forwards both — by the
    same signature inspection this class itself uses — is
    ``intraday_equities``'s ``NoInformationScan``/``_fit_estimator``
    (``children/intraday_equities/intraday_equities/nodes.py:3160-3193``),
    which is what P16
    (``children/intraday_equities/configs/run-p16-feature-mask-zoo.json``)
    actually runs through.

    Parameters
    ----------
    estimator : str
        Dotted import path of the wrapped estimator class, e.g.
        ``"lightgbm.LGBMRegressor"``.
    drop : list of str, optional
        Column names to remove; every survivor keeps its ORIGINAL
        column order. Exactly one of ``drop``/``keep`` must be given.
    keep : list of str, optional
        Column names to keep; every other column is removed. Exactly
        one of ``drop``/``keep`` must be given.
    **estimator_params
        Forwarded verbatim to the wrapped estimator's constructor.

    Examples
    --------
    Drop two stale lag columns and keep a trailing native-categorical
    column declared at its ORIGINAL (pre-mask) index::

        model = ColumnSubsetEstimator(
            "lightgbm.LGBMRegressor",
            drop=["ret_lag_5", "ret_lag_6"],
            n_estimators=50,
        )
        model.fit(
            x, y,
            feature_names=["ret_lag_5", "ret_lag_6", "vol_5m", "symbol_code"],
            categorical_feature=[3],
        )
        model.predict(x)
        # -> one prediction per row, fit on ["vol_5m", "symbol_code"]
        # alone, with categorical_feature=[1] (symbol_code's NEW index)
        # reaching the wrapped LightGBM
    """

    def __init__(self, estimator, drop=None, keep=None, **estimator_params):
        self.estimator = estimator
        self.drop = drop
        self.keep = keep
        self.estimator_params = dict(estimator_params)
        self._indices = None
        self._model = None
        self._n_columns = None

    def fit(self, x, y, feature_names=None, categorical_feature=None):
        """Fit the wrapped estimator on the declared column subset.

        Parameters
        ----------
        x : numpy.ndarray
            Rows x full candidate columns, in ``feature_names`` order.
        y : numpy.ndarray
            Targets, one per row.
        feature_names : list of str, optional
            ``x``'s column names, in order. Required whenever ``drop``
            or ``keep`` is declared — the mask cannot be verified by
            name without them.
        categorical_feature : list of int, optional
            Indices into ``x`` (BEFORE masking) naming native
            categorical columns. Re-indexed to the surviving columns
            and forwarded to the wrapped estimator when its ``fit``
            accepts the keyword; an index the mask removed is simply
            not forwarded — there is no column left to declare.

        Returns
        -------
        ColumnSubsetEstimator
            ``self``, fitted.

        Raises
        ------
        ValueError
            Neither or both of ``drop``/``keep`` were declared; ``drop``
            or ``keep`` is not a non-empty list of distinct, non-empty
            column-name strings; a ``drop``/``keep`` name is absent from
            ``feature_names``; the mask leaves zero surviving columns; a
            mask is declared and ``feature_names`` is ``None``; or
            ``estimator`` cannot be imported, names no ``fit`` method, or
            rejects ``estimator_params``.
        """
        has_drop = self.drop is not None
        has_keep = self.keep is not None
        if has_drop == has_keep:
            raise ValueError(
                "ColumnSubsetEstimator requires exactly one of 'drop' or "
                f"'keep', got drop={self.drop!r} keep={self.keep!r}"
            )
        knob, raw_mask = ("drop", self.drop) if has_drop else ("keep", self.keep)
        # Reuse the ONE list-of-column-names rule this file already owns
        # (``features``' own validator) rather than writing a second one:
        # a duplicate name was silently deduped by a bare ``set()`` before,
        # which is exactly the drift CLAUDE.md calls a scheduled bug.
        problems = _feature_list_problems(knob, raw_mask)
        if problems:
            raise ValueError("; ".join(problems))
        mask_names = list(raw_mask)
        if feature_names is None:
            raise ValueError(
                f"ColumnSubsetEstimator.{knob}={mask_names} is declared but "
                "fit was called with feature_names=None — the mask cannot "
                "be verified by name without them"
            )
        names = list(feature_names)
        if len(names) != int(x.shape[1]):
            raise ValueError(
                f"feature_names has {len(names)} name(s) for a design "
                f"matrix of {int(x.shape[1])} column(s)"
            )
        unknown = [name for name in mask_names if name not in names]
        if unknown:
            raise ValueError(
                f"{knob} names {unknown} are not present in feature_names {names}"
            )
        if has_drop:
            drop_set = set(mask_names)
            indices = [i for i, name in enumerate(names) if name not in drop_set]
        else:
            keep_set = set(mask_names)
            indices = [i for i, name in enumerate(names) if name in keep_set]
        if not indices:
            raise ValueError(
                f"{knob}={mask_names} leaves zero surviving columns of {names}"
            )

        where = "ColumnSubsetEstimator"
        path_problems = _import_path_problems(
            "estimator", self.estimator, example="lightgbm.LGBMRegressor"
        )
        if path_problems:
            raise ValueError(f"{where}: {'; '.join(path_problems)}")
        est_cls = _import_estimator(self.estimator, where)
        inner = _construct(
            est_cls, self.estimator_params, self.estimator, where, "estimator_params"
        )

        fit_kwargs = {}
        for kwarg in _FEATURE_NAME_KWARGS:
            if _accepts_kwarg(inner, kwarg):
                fit_kwargs[kwarg] = [names[i] for i in indices]
                break
        if categorical_feature is not None and _accepts_kwarg(
            inner, "categorical_feature"
        ):
            new_index = {old: new for new, old in enumerate(indices)}
            fit_kwargs["categorical_feature"] = [
                new_index[old] for old in categorical_feature if old in new_index
            ]

        inner.fit(x[:, indices], y, **fit_kwargs)
        self._indices = indices
        self._model = inner
        self._n_columns = int(x.shape[1])
        return self

    def predict(self, x):
        """Predict with the fitted estimator, on the fitted column subset.

        Parameters
        ----------
        x : numpy.ndarray
            Rows x the SAME full candidate columns ``fit`` saw, in the
            same order.

        Returns
        -------
        numpy.ndarray
            One prediction per row.

        Raises
        ------
        RuntimeError
            Called before ``fit``.
        ValueError
            ``x`` does not carry the same number of columns ``fit`` saw.
            This checks column COUNT only: a matrix with the right width
            whose columns were reordered or renamed since ``fit`` is
            indistinguishable from a correct one by shape alone, and is
            NOT caught here — only a ``feature_names`` mismatch supplied
            at ``fit`` time can catch that kind of corruption.
        """
        if self._model is None:
            raise RuntimeError("ColumnSubsetEstimator is not fitted")
        got = int(x.shape[1])
        if got != self._n_columns:
            raise ValueError(
                f"ColumnSubsetEstimator.predict: x has {got} column(s), fit "
                f"saw {self._n_columns} — the design matrix's shape has "
                "changed since fit"
            )
        return self._model.predict(x[:, self._indices])


# ---------------------------------------------------------------------------
# The nodes
# ---------------------------------------------------------------------------


def _rows_problems(rows):
    """The wired ``rows`` port must be a materialized list — one message,
    written once, for every mode that reads it."""
    if isinstance(rows, list):
        return []
    return [
        "rows must be a list of feature rows (a one-shot iterable "
        f"would be consumed by validation), got {rows!r}"
    ]


class StandardizedEstimator:
    """Fit any dotted-path estimator on train-standardized columns (ADR-0273).

    A plain estimator, not a node: ``fit`` learns each column's mean and
    standard deviation on the training matrix only (a zero-spread column
    scales by 1, never by 0), fits the wrapped estimator on the
    standardized matrix, and ``predict`` applies the same shift and scale.
    The wrapped class is named by DOTTED import path (``module.ClassName``,
    never the ``module:Class`` colon form), constructed from the remaining
    keyword arguments, and exposed as ``estimator_``; ``coef_`` and
    ``intercept_`` are forwarded when the inner estimator has them, in
    standardized units. ``get_params`` returns the path and the inner
    knobs flat, so :class:`SklearnExpandingRefit` and :class:`SklearnFit`
    construct it from ``estimator_params`` like any other estimator.

    Parameters
    ----------
    estimator : str
        Dotted import path of the wrapped estimator class.
    **estimator_params
        Keyword arguments for that class.

    Examples
    --------
    A Ridge whose penalty means the same thing on every column::

        est = StandardizedEstimator(estimator="sklearn.linear_model.Ridge", alpha=10.0)
        est.fit(matrix, labels).predict(matrix)
    """

    def __init__(self, estimator, **estimator_params):
        if not isinstance(estimator, str) or ":" in estimator or "." not in estimator:
            raise ValueError(
                f"estimator must be a dotted import path such as 'sklearn.linear_model.Ridge', got {estimator!r}"
            )
        self.estimator = estimator
        self.estimator_params = dict(estimator_params)
        self.estimator_ = None
        self.mean_ = None
        self.scale_ = None

    def get_params(self, deep=True):
        """Return the path and the inner knobs as one flat mapping."""
        return {"estimator": self.estimator, **self.estimator_params}

    def set_params(self, **params):
        """Set the path or inner knobs; returns self."""
        if "estimator" in params:
            self.estimator = params.pop("estimator")
        self.estimator_params.update(params)
        return self

    def _standardize(self, matrix):
        """Apply the fitted shift and scale, refusing a matrix of another width."""
        import numpy

        x = numpy.asarray(matrix, dtype=float)
        if x.ndim != 2 or x.shape[1] != self.mean_.shape[0]:
            raise ValueError(
                f"StandardizedEstimator: expected {self.mean_.shape[0]} columns, got a matrix of shape {x.shape}"
            )
        return (x - self.mean_) / self.scale_

    def fit(self, matrix, labels):
        """Learn column statistics on ``matrix``, then fit the inner estimator on the standardized copy."""
        import numpy

        x = numpy.asarray(matrix, dtype=float)
        if x.ndim != 2:
            raise ValueError(f"StandardizedEstimator: fit needs a 2-D matrix, got shape {x.shape}")
        self.mean_ = x.mean(axis=0)
        scale = x.std(axis=0)
        scale[scale == 0.0] = 1.0
        self.scale_ = scale
        cls_ = _import_object(self.estimator, "StandardizedEstimator")
        self.estimator_ = _construct(cls_, dict(self.estimator_params), self.estimator,
                                     "StandardizedEstimator", "estimator_params")
        self.estimator_.fit(self._standardize(x), labels)
        return self

    def predict(self, matrix):
        """Predict with the inner estimator on the standardized matrix."""
        if self.estimator_ is None:
            raise ValueError("StandardizedEstimator: predict before fit")
        return self.estimator_.predict(self._standardize(matrix))

    def predict_proba(self, matrix):
        """Class probabilities from the inner estimator on the standardized matrix."""
        if self.estimator_ is None:
            raise ValueError("StandardizedEstimator: predict_proba before fit")
        return self.estimator_.predict_proba(self._standardize(matrix))

    def fit_inplace(self, matrix, labels, chunk_rows=262144):
        """Fit on a float32 matrix standardized IN PLACE, chunk by chunk (ADR-0342).

        The same statistics and the same fitted object as :meth:`fit`, for a
        matrix too large to copy: the column mean and population standard
        deviation are accumulated in float64 over row chunks, then each chunk
        is overwritten with ``(x - mean) / scale`` rounded to float32. The
        caller gives the matrix up; it holds standardized values afterwards.

        Parameters
        ----------
        matrix : numpy.ndarray
            A writeable 2-D float32 array, at least one row.
        labels : array-like
            One target per row.
        chunk_rows : int, optional
            Rows converted to float64 at a time.

        Returns
        -------
        StandardizedEstimator
            ``self``, fitted.

        Raises
        ------
        ValueError
            A matrix that is not a writeable 2-D float32 array with rows.

        Examples
        --------
        Fit an L1 logistic model without a second copy of the matrix::

            est = StandardizedEstimator(estimator="sklearn.linear_model.LogisticRegression", C=0.1)
            est.fit_inplace(matrix32, labels)
        """
        import numpy

        if (not isinstance(matrix, numpy.ndarray) or matrix.ndim != 2 or matrix.dtype != numpy.float32
                or not matrix.flags.writeable or not len(matrix)):
            raise ValueError("StandardizedEstimator: fit_inplace needs a writeable 2-D float32 array with rows")
        spans = [slice(lo, lo + chunk_rows) for lo in range(0, len(matrix), chunk_rows)]
        total = numpy.zeros(matrix.shape[1])
        for span in spans:
            total += matrix[span].sum(axis=0, dtype=float)
        self.mean_ = total / len(matrix)
        squares = numpy.zeros(matrix.shape[1])
        for span in spans:
            squares += ((matrix[span].astype(float) - self.mean_) ** 2).sum(axis=0)
        scale = numpy.sqrt(squares / len(matrix))
        scale[scale == 0.0] = 1.0
        self.scale_ = scale
        for span in spans:
            matrix[span] = (matrix[span].astype(float) - self.mean_) / self.scale_
        cls_ = _import_object(self.estimator, "StandardizedEstimator")
        self.estimator_ = _construct(cls_, dict(self.estimator_params), self.estimator,
                                     "StandardizedEstimator", "estimator_params")
        self.estimator_.fit(matrix, labels)
        return self

    def __getattr__(self, name):
        """Forward ``coef_`` / ``intercept_`` from the fitted inner estimator."""
        if name in ("coef_", "intercept_"):
            inner = self.__dict__.get("estimator_")
            if inner is not None and hasattr(inner, name):
                return getattr(inner, name)
        raise AttributeError(name)


class TwoStageResidualEstimator:
    """A first estimator on the leading columns, a second on its in-sample residual (ADR-0275).

    A plain estimator, not a node. ``fit`` fits ``first_estimator`` on the first
    ``first_columns`` columns against the label, then ``second_estimator`` on the
    remaining columns against the label minus the first stage's in-sample
    prediction; ``predict`` sums the two. The point is separate shrinkage: a
    frozen base model keeps its own coefficients while the additions are
    penalised on what the base left over. Both classes are named by DOTTED
    import path and constructed from their own kwargs; ``coef_`` is the
    concatenation and ``intercept_`` the sum when both stages expose them.
    ``get_params`` is flat, so :class:`StandardizedEstimator` and the refit
    nodes construct it from ``estimator_params`` like any other estimator.

    Parameters
    ----------
    first_estimator : str
        Dotted import path of the first-stage class.
    first_params : dict
        Its keyword arguments.
    first_columns : int
        How many leading columns the first stage reads (>= 1, fewer than the matrix width).
    second_estimator : str
        Dotted import path of the second-stage class.
    second_params : dict
        Its keyword arguments.

    Examples
    --------
    A heavily shrunk base on two columns, a lighter Ridge on the rest::

        est = TwoStageResidualEstimator(first_estimator="sklearn.linear_model.Ridge",
                                        first_params={"alpha": 100.0}, first_columns=2,
                                        second_estimator="sklearn.linear_model.Ridge",
                                        second_params={"alpha": 10.0})
        est.fit(matrix, labels).predict(matrix)
    """

    def __init__(self, first_estimator, first_params, first_columns, second_estimator, second_params):
        for path in (first_estimator, second_estimator):
            if not isinstance(path, str) or ":" in path or "." not in path:
                raise ValueError(
                    f"estimator must be a dotted import path such as 'sklearn.linear_model.Ridge', got {path!r}"
                )
        if type(first_columns) is not int or first_columns < 1:
            raise ValueError(f"first_columns must be an integer >= 1, got {first_columns!r}")
        if not isinstance(first_params, dict) or not isinstance(second_params, dict):
            raise ValueError("first_params and second_params must be dicts of constructor kwargs")
        self.first_estimator = first_estimator
        self.first_params = dict(first_params)
        self.first_columns = first_columns
        self.second_estimator = second_estimator
        self.second_params = dict(second_params)
        self.first_ = None
        self.second_ = None

    def get_params(self, deep=True):
        """Return the five construction knobs as one flat mapping."""
        return {"first_estimator": self.first_estimator, "first_params": dict(self.first_params),
                "first_columns": self.first_columns, "second_estimator": self.second_estimator,
                "second_params": dict(self.second_params)}

    def set_params(self, **params):
        """Set any of the five knobs; returns self."""
        for name, value in params.items():
            if name not in self.get_params():
                raise ValueError(f"TwoStageResidualEstimator has no parameter {name!r}")
            setattr(self, name, value)
        return self

    def _split(self, matrix):
        """Return the two column blocks, refusing a matrix the split cannot address."""
        import numpy

        x = numpy.asarray(matrix, dtype=float)
        if x.ndim != 2 or x.shape[1] <= self.first_columns:
            raise ValueError(
                f"TwoStageResidualEstimator: first_columns={self.first_columns} needs a 2-D matrix wider "
                f"than that, got shape {x.shape}"
            )
        return x[:, :self.first_columns], x[:, self.first_columns:]

    def fit(self, matrix, labels):
        """Fit the first stage on the leading block, the second on the residual over the rest."""
        import numpy

        first_x, second_x = self._split(matrix)
        y = numpy.asarray(labels, dtype=float)
        where = "TwoStageResidualEstimator"
        self.first_ = _construct(_import_object(self.first_estimator, where), dict(self.first_params),
                                 self.first_estimator, where, "first_params")
        self.first_.fit(first_x, y)
        self.second_ = _construct(_import_object(self.second_estimator, where), dict(self.second_params),
                                  self.second_estimator, where, "second_params")
        self.second_.fit(second_x, y - numpy.asarray(self.first_.predict(first_x), dtype=float))
        return self

    def predict(self, matrix):
        """Sum the two stages' predictions."""
        import numpy

        if self.first_ is None or self.second_ is None:
            raise ValueError("TwoStageResidualEstimator: predict before fit")
        first_x, second_x = self._split(matrix)
        return (numpy.asarray(self.first_.predict(first_x), dtype=float)
                + numpy.asarray(self.second_.predict(second_x), dtype=float))

    def __getattr__(self, name):
        """Forward ``coef_`` (concatenated) and ``intercept_`` (summed) from the fitted stages."""
        first, second = self.__dict__.get("first_"), self.__dict__.get("second_")
        if first is not None and second is not None and hasattr(first, name) and hasattr(second, name):
            if name == "coef_":
                import numpy

                return numpy.concatenate([numpy.ravel(first.coef_), numpy.ravel(second.coef_)])
            if name == "intercept_":
                return first.intercept_ + second.intercept_
        raise AttributeError(name)


class OffsetClassifier:
    """A binary classifier started from a per-row score, its learned part added at a fixed share (ADR-0342 am. 1).

    A plain estimator, not a node. ``fit`` trains the wrapped estimator (named by DOTTED import path,
    constructed from ``estimator_params``) on every column except the two offset columns, passing the
    ``fit_offset`` column to the wrapped ``fit`` under the keyword ``fit_keyword`` (LightGBM's
    ``init_score``), so the wrapped model learns a correction to that starting score. ``predict_proba``
    returns ``sigmoid(predict_offset + share x raw)``: ``raw`` is the wrapped ``predict`` called with
    ``predict_keywords`` (LightGBM's ``{"raw_score": true}``), and ``share`` is looked up per row from
    ``shares`` by the value of the ``share_by`` column. The ``share_by`` column stays a feature of the
    wrapped estimator unless it is one of the offsets ("every column but the two offsets"); the wrapper
    only reads it.

    A row whose share is exactly 0 gets exactly ``sigmoid(predict_offset)``: the raw score is never
    multiplied there, so a non-finite raw score on such a row cannot reach the result. A non-finite raw
    score on a row with a nonzero share refuses, as does a non-finite offset, a ``share_by`` value with
    no entry in ``shares`` (there is no default share) and a column name ``fit`` was not given. The
    offsets and the sigmoid (``scipy.special.expit``) are computed in float64 whatever the matrix dtype.

    Columns are addressed by name: ``fit`` needs ``feature_names`` (which :class:`SklearnFit` and
    ``SklearnTableFit`` pass to an estimator whose ``fit`` declares that keyword) and stores the
    positions; ``predict_proba`` reads the same positions from a matrix of the same width.

    Parameters
    ----------
    estimator : str
        Dotted import path of the wrapped estimator class.
    estimator_params : dict
        Its constructor keyword arguments (``random_state`` goes here: this wrapper takes no seed).
    fit_offset : str
        The column passed to the wrapped ``fit`` as the starting score.
    predict_offset : str
        The column the prediction starts from; may be ``fit_offset``.
    share_by : str
        The column whose value selects each row's share.
    shares : dict
        Column value -> share (finite number). Keys are numbers or text naming a number (JSON keys are
        text), matched exactly against the column's float64 value.
    fit_keyword : str
        The wrapped ``fit``'s starting-score keyword.
    predict_keywords : dict
        Keyword arguments that make the wrapped ``predict`` return the raw score.

    Examples
    --------
    A LightGBM correction to a starting logit, kept for rows with ``is_a == 1`` only::

        model = OffsetClassifier(
            estimator="lightgbm.LGBMClassifier", estimator_params={"n_estimators": 50, "random_state": 0},
            fit_offset="start_logit", predict_offset="start_logit", share_by="is_a",
            shares={"0": 0.0, "1": 1.0}, fit_keyword="init_score", predict_keywords={"raw_score": True})
        model.fit(matrix, labels, feature_names=["x0", "x1", "is_a", "start_logit"])
        model.predict_proba(matrix)[:, 1]
        # -> sigmoid(start_logit) where is_a == 0, sigmoid(start_logit + raw) where is_a == 1
    """

    #: The construction knobs, in signature order: ``get_params`` returns exactly these.
    _PARAMS = ("estimator", "estimator_params", "fit_offset", "predict_offset", "share_by", "shares",
               "fit_keyword", "predict_keywords")
    _WHERE = "OffsetClassifier"

    def __init__(self, estimator, estimator_params, fit_offset, predict_offset, share_by, shares, fit_keyword,
                 predict_keywords):
        self.estimator = estimator
        self.estimator_params = estimator_params
        self.fit_offset = fit_offset
        self.predict_offset = predict_offset
        self.share_by = share_by
        self.shares = shares
        self.fit_keyword = fit_keyword
        self.predict_keywords = predict_keywords
        self._refuse(self.get_params())
        self.estimator_ = None

    def get_params(self, deep=True):
        """Return the eight construction knobs, the objects as given."""
        return {name: getattr(self, name) for name in self._PARAMS}

    def set_params(self, **params):
        """Set any of the eight knobs (all checked before any is set); returns self."""
        unknown = sorted(set(params) - set(self._PARAMS))
        if unknown:
            raise ValueError(f"{self._WHERE} has no parameter {unknown[0]!r}")
        self._refuse({**self.get_params(), **params})
        for name, value in params.items():
            setattr(self, name, value)
        return self

    @classmethod
    def _refuse(cls, params):
        """Raise one ValueError listing every malformed knob in ``params``."""
        problems = _import_path_problems("estimator", params["estimator"], example="lightgbm.LGBMClassifier")
        problems += _kwargs_problems("estimator_params", params["estimator_params"])
        problems += _kwargs_problems("predict_keywords", params["predict_keywords"])
        for name in ("fit_offset", "predict_offset", "share_by", "fit_keyword"):
            if not isinstance(params[name], str) or not params[name]:
                problems.append(f"{name} must be a non-empty name, got {params[name]!r}")
        problems += cls._share_problems(params["shares"])
        if problems:
            raise ValueError(f"{cls._WHERE}: " + "; ".join(problems))

    @staticmethod
    def _share_key(key):
        """Return ``key`` as a finite float, or None when it names no finite number."""
        if isinstance(key, bool):
            return None
        try:
            value = float(key)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    @classmethod
    def _share_problems(cls, shares):
        """Problems with ``shares``: a non-empty mapping of distinct finite numbers to finite numbers."""
        if not isinstance(shares, Mapping) or not shares:
            return [f"shares must be a non-empty mapping of column value -> share, got {shares!r}"]
        problems, seen = [], {}
        for key, share in shares.items():
            value = cls._share_key(key)
            if value is None:
                problems.append(f"shares key {key!r} names no finite number")
            elif value in seen:
                problems.append(f"shares keys {seen[value]!r} and {key!r} name the same value {value!r}")
            else:
                seen[value] = key
            if isinstance(share, bool) or _finite_number(share) is None:
                problems.append(f"shares[{key!r}] must be a finite number, got {share!r}")
        return problems

    def _position(self, names, knob):
        """Return the position of the column named by ``knob`` in ``names``, or refuse naming it."""
        name = getattr(self, knob)
        if name not in names:
            raise ValueError(f"{self._WHERE}: {knob} {name!r} is not in feature_names {names}")
        return names.index(name)

    def _finite_offset(self, numpy, x, position, knob, what):
        """Return a float64 COPY of one offset column (never a view of ``x``), refusing a NaN or infinite value."""
        offset = numpy.array(x[:, position], dtype=numpy.float64, copy=True)
        bad = int((~numpy.isfinite(offset)).sum())
        if bad:
            raise ValueError(f"{self._WHERE}: {knob} {getattr(self, knob)!r} is not finite on {bad} {what}")
        return offset

    def fit(self, x, y, feature_names=None):
        """Fit the wrapped estimator on every column but the offsets, started from the ``fit_offset`` column.

        Parameters
        ----------
        x : numpy.ndarray
            Rows x columns, in ``feature_names`` order (any float dtype).
        y : array-like
            Labels with exactly two classes.
        feature_names : list of str
            ``x``'s column names, in order; required.

        Returns
        -------
        OffsetClassifier
            ``self``, fitted.

        Raises
        ------
        ValueError
            No or malformed ``feature_names``; a named column absent from them; no column left for the
            wrapped estimator; labels that are not two classes; a non-finite ``fit_offset`` value; a
            wrapped ``fit`` that does not accept ``fit_keyword``; or an estimator that cannot be built.
        """
        import numpy

        self._refuse(self.get_params())
        x = numpy.asarray(x)
        if feature_names is None:
            raise ValueError(f"{self._WHERE}: fit needs feature_names — the offset and share columns are "
                             "addressed by name")
        names = list(feature_names)
        problems = _feature_list_problems("feature_names", names)
        if problems:
            raise ValueError(f"{self._WHERE}: " + "; ".join(problems))
        if x.ndim != 2:
            raise ValueError(f"{self._WHERE}: fit needs a 2-D matrix, got shape {x.shape}")
        if len(names) != int(x.shape[1]):
            raise ValueError(f"{self._WHERE}: feature_names has {len(names)} name(s) for a design matrix of "
                             f"{int(x.shape[1])} column(s)")
        fit_at, predict_at, share_at = (self._position(names, knob)
                                        for knob in ("fit_offset", "predict_offset", "share_by"))
        columns = [i for i in range(len(names)) if i not in (fit_at, predict_at)]
        if not columns:
            raise ValueError(f"{self._WHERE}: no column left for the wrapped estimator once the offsets "
                             f"{sorted({names[fit_at], names[predict_at]})} are removed")
        classes = numpy.unique(numpy.asarray(y))
        if len(classes) != 2:
            raise ValueError(f"{self._WHERE}: the labels must hold exactly two classes, got {classes.tolist()}")
        offset = self._finite_offset(numpy, x, fit_at, "fit_offset", "fitted row(s)")
        inner = _construct(_import_estimator(self.estimator, self._WHERE), dict(self.estimator_params),
                           self.estimator, self._WHERE, "estimator_params")
        if not _accepts_kwarg(inner, self.fit_keyword):
            raise ValueError(f"{self._WHERE}: {self.estimator}.fit does not accept the fit_keyword "
                             f"{self.fit_keyword!r}")
        inner.fit(x[:, columns], y, **{self.fit_keyword: offset})
        self.estimator_, self.classes_ = inner, classes
        self.columns_, self.n_features_in_ = columns, len(names)
        self.offset_index_, self.share_index_ = predict_at, share_at
        return self

    def _logit(self, x):
        """Return ``predict_offset + share x raw`` per row in float64; a zero share never multiplies."""
        import numpy

        if self.estimator_ is None:
            raise ValueError(f"{self._WHERE}: predict_proba before fit")
        x = numpy.asarray(x)
        if x.ndim != 2:
            raise ValueError(f"{self._WHERE}: predict needs a 2-D matrix, got shape {x.shape}")
        if int(x.shape[1]) != self.n_features_in_:
            raise ValueError(f"{self._WHERE}: x has {int(x.shape[1])} column(s), fit saw {self.n_features_in_}")
        logit = self._finite_offset(numpy, x, self.offset_index_, "predict_offset", "row(s)")
        key = numpy.asarray(x[:, self.share_index_], dtype=numpy.float64)
        table = {self._share_key(k): float(v) for k, v in self.shares.items()}
        values, inverse = numpy.unique(key, return_inverse=True)
        missing = [float(v) for v in values if float(v) not in table]
        if missing:
            raise ValueError(f"{self._WHERE}: share_by {self.share_by!r} holds value(s) {missing[:5]} with no "
                             "entry in shares (there is no default share)")
        share = numpy.array([table[float(v)] for v in values], dtype=numpy.float64)[inverse.reshape(-1)]
        raw = numpy.asarray(self.estimator_.predict(x[:, self.columns_], **self.predict_keywords),
                            dtype=numpy.float64)
        if raw.shape != logit.shape:
            raise ValueError(f"{self._WHERE}: the raw score has shape {raw.shape}, expected {logit.shape} "
                             "(one per row); check predict_keywords")
        used = share != 0.0
        bad = int((~numpy.isfinite(raw[used])).sum())
        if bad:
            raise ValueError(f"{self._WHERE}: the raw score is not finite on {bad} row(s) with a nonzero share")
        logit[used] += share[used] * raw[used]
        return logit

    def predict_proba(self, x):
        """Return ``[1 - p, p]`` per row, ``p = sigmoid(predict_offset + share x raw)``, in float64.

        Parameters
        ----------
        x : numpy.ndarray
            Rows x the same columns ``fit`` saw, in the same order.

        Returns
        -------
        numpy.ndarray
            ``(n_rows, 2)`` float64; column 1 is the probability of ``classes_[1]``.

        Raises
        ------
        ValueError
            Called before ``fit``; another width; a non-finite ``predict_offset``; a ``share_by`` value
            with no share; a non-finite raw score where the share is nonzero.
        """
        import numpy
        from scipy.special import expit

        logit = self._logit(x)
        return numpy.column_stack([expit(-logit), expit(logit)])

    def predict(self, x):
        """Return ``classes_[1]`` where the probability exceeds 0.5 (the logit is above 0), else ``classes_[0]``."""
        return self.classes_[(self._logit(x) > 0.0).astype(int)]

class SklearnFit(TrainableNode):
    """Fit any sklearn-style estimator on feature rows (role ``train``).

    ``mode`` is honored for real, both ways. ``"train"`` (or unset) fits
    fresh on the wired ``rows`` and persists the fitted model —
    ``model.joblib`` plus its provenance sidecar — under this node's
    artifact dir. ``"load"`` restores the pinned ``artifact`` — sidecar
    present, content hash intact, identity fields matching this node's
    params — and NEVER refits; the wired rows are ignored (and may be
    omitted entirely). The restored signal carries ``loaded=True`` /
    ``artifact_path=<the pin>`` and ``metrics.loaded == 1.0``, so a run
    that claims it loaded can be checked.

    Outputs: ``signal`` (a :class:`SklearnSignal`), ``artifact_path``
    (the model file this run fitted or restored), ``metrics``.
    """

    role = "train"
    outputs = ("signal", "artifact_path", "metrics")

    _PARAMS = (
        "estimator",
        "estimator_params",
        "features",
        "label",
        "predict_method",
        "seed",
    )

    @classmethod
    def validate_params(cls, params):
        problems = []
        _reject_unknown(problems, params, cls._PARAMS)
        if "estimator" not in params:
            problems.append(
                "estimator is required — the dotted import path of the "
                "estimator class, e.g. 'sklearn.linear_model.Ridge'"
            )
        else:
            problems += _import_path_problems(
                "estimator", params["estimator"], example="sklearn.linear_model.Ridge"
            )
        if "features" not in params:
            problems.append("features is required — the row keys the estimator reads")
        else:
            problems += _feature_list_problems("features", params["features"])
        label = params.get("label")
        if "label" not in params:
            problems.append("label is required — the row key holding the target")
        elif isinstance(label, str):
            if not label:
                problems.append(f"label must be a non-empty row key, got {label!r}")
        elif (
            not isinstance(label, (list, tuple))
            or not label
            or any(not isinstance(key, str) or not key for key in label)
        ):
            problems.append(
                "label must be a non-empty row key or a non-empty list of "
                f"row keys, got {label!r}"
            )
        estimator_params = params.get("estimator_params", {})
        problems += _kwargs_problems("estimator_params", estimator_params)
        if "seed" in params:
            problems += _seed_problems(params["seed"])
            if (
                isinstance(estimator_params, dict)
                and "random_state" in estimator_params
            ):
                problems.append(
                    "seed and estimator_params.random_state are both set — one "
                    "source of truth; drop one"
                )
        if "predict_method" in params:
            problems += _predict_method_problems(params["predict_method"])
        return problems

    def validate_train_inputs(self, inputs):
        return _rows_problems(inputs.get("rows"))

    def validate_load_inputs(self, inputs):
        rows = inputs.get("rows")
        if rows is None:
            return []  # a load never reads them; a document may omit the wire
        return _rows_problems(rows)

    # -- mode="load" ---------------------------------------------------------

    def run_load(self, ctx, inputs):
        estimator, sidecar = _load_artifact(self.artifact, self.key)
        mismatches = self._load_mismatches(sidecar)
        if mismatches:
            raise ValueError(
                f"{self.key}: mode='load' artifact {self.artifact!r} does not "
                "match this node's params — refusing to load a different "
                "model than the document declares: " + "; ".join(mismatches)
            )
        recorded = sidecar.get("library_version")
        current = _library_version(self.params["estimator"])
        if recorded is not None and current is not None and recorded != current:
            self.log.info(
                "loaded artifact was written under library version %s, this "
                "environment runs %s — joblib restored it, but retrain to be sure",
                recorded,
                current,
            )
        signal = SklearnSignal(
            estimator,
            sidecar["features"],
            sidecar["predict_method"],
            self.artifact,
            loaded=True,
        )
        self.log.info(
            "restored %s from %s (fitted on %d row(s); never refit)",
            sidecar["estimator"],
            self.artifact,
            sidecar["n_rows"],
        )
        return {
            "signal": signal,
            "artifact_path": self.artifact,
            "metrics": {
                "loaded": 1.0,
                "n_features": float(len(sidecar["features"])),
                "n_rows": float(sidecar["n_rows"]),
            },
        }

    # -- mode="train" (or unset) ----------------------------------------------

    def run_train(self, ctx, inputs):
        params = self.params
        path = params["estimator"]
        features = list(params["features"])
        label = params["label"]
        predict_method = params.get("predict_method", "predict")
        est_cls = _import_estimator(path, self.key)
        kwargs = dict(params.get("estimator_params") or {})
        estimator = _construct(est_cls, kwargs, path, self.key, "estimator_params")
        self._apply_seed(estimator, path)
        labels = _label_keys(label)
        if len(labels) > 1:
            from sklearn.multioutput import MultiOutputRegressor
            estimator = MultiOutputRegressor(estimator)
        n_rows = self._fit(ctx, inputs, estimator)

        import joblib

        model_path = os.path.join(self.artifact_dir(ctx), "model.joblib")
        joblib.dump(estimator, model_path)
        sidecar = {
            "format": _ARTIFACT_FORMAT,
            "estimator": path,
            "estimator_params": kwargs,
            "features": features,
            "label": label,
            "predict_method": predict_method,
            "seed": params.get("seed"),
            "n_rows": n_rows,
            "library_version": _library_version(path),
            **self._sidecar_extras(),
        }
        # Hashed LAST, over the material above: the digest covers the model
        # bytes and every schema-bearing sidecar field (S2-A).
        sidecar["sha256"] = _content_hash(model_path, sidecar)
        self.write_artifact(ctx, "model.joblib.json", sidecar)
        self.log.info(
            "fitted %s on %d row(s) x %d feature(s) -> %s",
            path,
            n_rows,
            len(features),
            model_path,
        )
        signal = SklearnSignal(
            estimator, features, predict_method, model_path, loaded=False
        )
        return {
            "signal": signal,
            "artifact_path": model_path,
            "metrics": {
                "loaded": 0.0,
                "n_features": float(len(features)),
                "n_rows": float(n_rows),
            },
        }

    def _fit(self, ctx, inputs, estimator):
        """Fit ``estimator`` in place on this node's training data; return the row count.

        The hook a subclass with another training source overrides
        (ADR-0342); the default reads the wired ``rows``.

        Parameters
        ----------
        ctx : NodeContext
            The run frame.
        inputs : dict
            The wired inputs.
        estimator : object
            The constructed, seeded, unfitted estimator.

        Returns
        -------
        int
            How many rows the estimator was fitted on.
        """
        features = list(self.params["features"])
        matrix, targets = _fit_matrix(inputs["rows"], features, self.params["label"], self.key)
        estimator.fit(matrix, targets, **self._fit_kwargs(estimator))
        return len(matrix)

    def _fit_kwargs(self, estimator):
        """Return ``{"feature_names": features}`` when ``estimator.fit`` declares that keyword, else ``{}``."""
        if _accepts_kwarg(estimator, _FEATURE_NAMES_KWARG, declared=True):
            return {_FEATURE_NAMES_KWARG: list(self.params["features"])}
        return {}

    def _sidecar_extras(self):
        """Extra identity fields a subclass records in the sidecar (hashed with it); none here."""
        return {}

    def _load_mismatches(self, sidecar):
        """Fields where a pinned artifact contradicts this node's params (see :func:`_identity_mismatches`)."""
        return _identity_mismatches(sidecar, self.params)

    def _apply_seed(self, estimator, path):
        """Thread ``seed`` into ``random_state`` (see :func:`_apply_seed`)."""
        _apply_seed(estimator, self.params.get("seed"), path, self.key)


# ---------------------------------------------------------------------------
# Expanding, block-wise refit (ADR-0264)
# ---------------------------------------------------------------------------

#: ``predict_method`` when the document omits it — the probability of the
#: positive class, which is what a refit that feeds a scorer wants.
DEFAULT_REFIT_PREDICT_METHOD = "predict_proba"

#: ``estimator_params`` when the document omits it; copied per use.
DEFAULT_REFIT_ESTIMATOR_PARAMS = {}

#: The ``logit`` transform's clip when a feature does not declare one: the
#: value is held to ``[clip, 1 - clip]`` before ``log(p / (1 - p))``.
DEFAULT_LOGIT_CLIP = 1e-6

#: Suffix of the per-row status field written beside ``output_field``.
REFIT_STATUS_SUFFIX = "_status"

#: Every status a row can leave this node with, in one place.
REFIT_STATUSES = ("ok", "warmup", "no_train_rows", "one_class", "bad_feature")

_STATUS_OK, _STATUS_WARMUP, _STATUS_NO_TRAIN, _STATUS_ONE_CLASS, _STATUS_BAD = (
    REFIT_STATUSES
)

#: The file of per-block, per-group fit records under the artifact dir.
REFIT_FITS_FILE = "fits.json"

#: One feature object's keys.
_FEATURE_SPEC_KEYS = ("field", "transform", "clip")


class FeatureTransform(ABC):
    """One named, per-value feature rule used by :class:`SklearnExpandingRefit`.

    A new rule is a subclass registered in :data:`FEATURE_TRANSFORMS`, never
    a new branch in the node. Construction takes the feature object (already
    validated) and :meth:`apply` maps one finite number to the feature, or
    ``None`` when the value is outside the rule's domain.

    Parameters
    ----------
    spec : dict
        The feature object: ``field``, ``transform`` and any knob the rule
        declares (``clip`` for ``logit``).

    Examples
    --------
    Take the logit of a probability held to ``[1e-4, 1 - 1e-4]``::

        rule = LogitTransform({"field": "mid", "transform": "logit", "clip": 1e-4})
        rule.apply(0.5)
        # -> 0.0
    """

    #: The registry name a feature object's ``transform`` selects.
    name = ""

    def __init__(self, spec):
        self.spec = dict(spec)

    @classmethod
    def spec_problems(cls, where, spec):
        """Problems with the knobs this rule reads from a feature object.

        Parameters
        ----------
        where : str
            Prefix for messages, such as ``features[0]``.
        spec : dict
            The feature object.

        Returns
        -------
        list of str
            One message per problem; the default refuses a ``clip`` the rule
            never reads.
        """
        if "clip" in spec:
            return [f"{where}: transform {cls.name!r} takes no clip"]
        return []

    @abstractmethod
    def apply(self, value):
        """Map one finite number to the feature.

        Parameters
        ----------
        value : float
            A finite input value.

        Returns
        -------
        float or None
            The feature, or ``None`` when ``value`` is outside the domain.
        """


class IdentityTransform(FeatureTransform):
    """The value itself.

    Examples
    --------
    Pass a field through::

        IdentityTransform({"field": "x", "transform": "identity"}).apply(2.0)
        # -> 2.0
    """

    name = "identity"

    def apply(self, value):
        """Return ``value`` unchanged (see :meth:`FeatureTransform.apply`)."""
        return value


class LogitTransform(FeatureTransform):
    """``log(p / (1 - p))`` of a probability held to ``[clip, 1 - clip]``.

    A value outside ``[0, 1]`` is not a probability and yields ``None``;
    ``0`` and ``1`` are held to the clip rather than refused.

    Examples
    --------
    Clip a 0/1 market price before the logit::

        rule = LogitTransform({"field": "mid", "transform": "logit", "clip": 0.01})
        rule.apply(1.0)
        # -> 4.59511985013459
    """

    name = "logit"

    @classmethod
    def spec_problems(cls, where, spec):
        """Require ``clip``, when given, to lie in ``(0, 0.5)``.

        Parameters
        ----------
        where : str
            Prefix for messages.
        spec : dict
            The feature object.

        Returns
        -------
        list of str
            One message per problem.
        """
        clip = spec.get("clip", DEFAULT_LOGIT_CLIP)
        if isinstance(clip, bool) or not isinstance(clip, (int, float)) or not (
            0 < clip < 0.5
        ):
            return [f"{where}: clip must be a number in (0, 0.5), got {clip!r}"]
        return []

    def apply(self, value):
        """Return the clipped logit, or ``None`` outside ``[0, 1]``."""
        if not 0.0 <= value <= 1.0:
            return None
        clip = float(self.spec.get("clip", DEFAULT_LOGIT_CLIP))
        held = min(max(value, clip), 1.0 - clip)
        return math.log(held / (1.0 - held))


#: Transform name -> rule class. Add a rule by registering a subclass.
FEATURE_TRANSFORMS = {
    cls_.name: cls_ for cls_ in (IdentityTransform, LogitTransform)
}


def _feature_object_problems(index, spec):
    """Problems with one ``features`` entry; shape, then the rule's own knobs."""
    where = f"features[{index}]"
    if not isinstance(spec, dict):
        return [f"{where} must be an object with field and transform, got {spec!r}"]
    problems = []
    _reject_unknown(problems, spec, _FEATURE_SPEC_KEYS)
    field = spec.get("field")
    if not isinstance(field, str) or not field:
        problems.append(f"{where}: field must be a non-empty row key, got {field!r}")
    name = spec.get("transform")
    rule = FEATURE_TRANSFORMS.get(name) if isinstance(name, str) else None
    if rule is None:
        problems.append(
            f"{where}: transform must be one of {sorted(FEATURE_TRANSFORMS)}, "
            f"got {name!r}"
        )
    else:
        problems += rule.spec_problems(where, spec)
    return problems


def _int_problem(name, value, *, minimum=None):
    """One message when ``value`` is not an int (>= ``minimum`` if given); else none."""
    if isinstance(value, bool) or not isinstance(value, int):
        return [f"{name} must be an int, got {value!r}"]
    if minimum is not None and value < minimum:
        return [f"{name} must be an int >= {minimum}, got {value!r}"]
    return []


def _field_name_problem(name, value):
    """One message when ``value`` is not a non-empty row key; else none."""
    if not isinstance(value, str) or not value:
        return [f"{name} must be a non-empty row key, got {value!r}"]
    return []


class _RefitCell:
    """One input row's parsed facts for the refit loop."""

    __slots__ = ("block", "group", "index", "known", "label", "vector")

    def __init__(self, index, block, group, vector, label, known):
        self.index = index
        self.block = block
        self.group = group
        self.vector = vector
        self.label = label
        self.known = known


class SklearnExpandingRefit(Node):
    """Out-of-sample predictions from an expanding, block-wise refit (role ``transform``).

    Rows are cut into blocks of ``block_ms`` on ``time_field``, counted from
    ``block_origin_ms``. For each block from the ``min_train_blocks``-th on
    (block 0 starts at the origin; earlier rows are ``warmup``), a fresh
    estimator is fitted on every row whose ``known_field`` is strictly before
    the block start, with finite features and a present label, and predicts
    that block's rows into ``output_field``. Training on the instant the label
    became known, not the decision time, keeps a row from training on an
    outcome that had not happened yet. A row with a missing or non-finite
    feature is ``bad_feature``: not trained on, not predicted.

    Every row leaves with ``<output_field>_status``: ``ok``, ``warmup``,
    ``no_train_rows`` (nothing known yet), ``one_class`` (a probability
    estimator with a single training label) or ``bad_feature``; a row that is
    not ``ok`` carries ``None`` in ``output_field``. Nothing is pickled.

    Outputs: ``records`` (input order, each a copy) and ``fits`` (one dict per
    block and group: ``block_start_ms``, ``group``, ``n_train``,
    ``cutoff_ms``, ``n_predicted``, ``status``, and ``coef`` / ``intercept``
    when the estimator has ``coef_``), also written as ``fits.json``.

    Parameters
    ----------
    params : dict
        ``estimator`` (dotted path), ``features`` (list of ``{field,
        transform, clip}``), ``label``, ``time_field``, ``known_field``,
        ``block_ms`` (int >= 1), ``block_origin_ms`` (int),
        ``min_train_blocks`` (int >= 1) and ``output_field`` are required.
        ``estimator_params`` (dict), ``seed`` (int), ``predict_method``
        (default :data:`DEFAULT_REFIT_PREDICT_METHOD`; ``predict_proba`` is
        binary and reads column 1) and ``group_field`` (one fit per value)
        are optional.

    Examples
    --------
    Refit a logistic blend of two logit features each day::

        node = SklearnExpandingRefit(
            "blend",
            {
                "estimator": "sklearn.linear_model.LogisticRegression",
                "features": [
                    {"field": "mid", "transform": "logit", "clip": 1e-4},
                    {"field": "model", "transform": "logit", "clip": 1e-4},
                ],
                "label": "label",
                "time_field": "decision_ms",
                "known_field": "close_ms",
                "block_ms": 86400000,
                "block_origin_ms": 1785542400000,
                "min_train_blocks": 15,
                "output_field": "fair_blend",
            },
        )
        out = node.run(ctx, {"records": rows})
    """

    role = "transform"
    outputs = ("records", "fits")

    _PARAMS = (
        "block_ms",
        "block_origin_ms",
        "estimator",
        "estimator_params",
        "features",
        "group_field",
        "known_field",
        "label",
        "min_train_blocks",
        "output_field",
        "predict_method",
        "seed",
        "time_field",
    )

    _REQUIRED = (
        "block_ms",
        "block_origin_ms",
        "estimator",
        "features",
        "known_field",
        "label",
        "min_train_blocks",
        "output_field",
        "time_field",
    )

    @classmethod
    def validate_params(cls, params):
        """Default-deny: refuse unknown, missing and malformed knobs.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One message per problem; empty when the params are legal.
        """
        problems = []
        _reject_unknown(problems, params, cls._PARAMS)
        for name in cls._REQUIRED:
            if name not in params:
                problems.append(f"{name} is required")
        for name in ("time_field", "known_field", "label", "output_field", "group_field"):
            if name in params:
                problems += _field_name_problem(name, params[name])
        if "block_ms" in params:
            problems += _int_problem("block_ms", params["block_ms"], minimum=1)
        if "block_origin_ms" in params:
            problems += _int_problem("block_origin_ms", params["block_origin_ms"])
        if "min_train_blocks" in params:
            problems += _int_problem(
                "min_train_blocks", params["min_train_blocks"], minimum=1
            )
        if "features" in params:
            problems += cls._features_problems(params["features"])
        if "estimator" in params:
            problems += _import_path_problems(
                "estimator", params["estimator"], example="sklearn.linear_model.LogisticRegression"
            )
        problems += cls._estimator_knob_problems(params)
        return problems

    @staticmethod
    def _features_problems(features):
        """Problems with the ``features`` list: non-empty, each entry legal, no repeats."""
        if not isinstance(features, list) or not features:
            return [f"features must be a non-empty list of objects, got {features!r}"]
        problems = []
        for i, spec in enumerate(features):
            problems += _feature_object_problems(i, spec)
        if not problems:
            keys = [json.dumps(spec, sort_keys=True) for spec in features]
            if len(set(keys)) != len(keys):
                problems.append("features repeats an identical entry")
        return problems

    @staticmethod
    def _estimator_knob_problems(params):
        """Problems with ``estimator_params``, ``seed`` and ``predict_method``."""
        estimator_params = params.get("estimator_params", DEFAULT_REFIT_ESTIMATOR_PARAMS)
        problems = _kwargs_problems("estimator_params", estimator_params)
        if "seed" in params:
            problems += _seed_problems(params["seed"])
            if isinstance(estimator_params, dict) and "random_state" in estimator_params:
                problems.append(
                    "seed and estimator_params.random_state are both set — one "
                    "source of truth; drop one"
                )
        if "predict_method" in params:
            problems += _predict_method_problems(params["predict_method"])
        return problems

    def validate_inputs(self, inputs):
        """Problems with the wired ``records`` (a materialized list).

        Parameters
        ----------
        inputs : dict
            The materialized input ports.

        Returns
        -------
        list of str
            One message per problem; empty when usable.
        """
        records = inputs.get("records")
        if not isinstance(records, list):
            return [f"records must be a list of rows, got {type(records).__name__}"]
        return []

    def run(self, ctx, inputs):
        """Refit per block and write the predictions back as a field.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; ``run_dir`` locates ``fits.json``.
        inputs : dict
            ``records``: a list of mapping rows.

        Returns
        -------
        dict
            ``records`` (copies with ``output_field`` and its status) and
            ``fits`` (the per-block, per-group records).

        Raises
        ------
        ValueError
            On a row that is not a mapping, lacks ``time_field`` or the
            group, already carries an output field, or whose estimator
            cannot be imported, constructed or seeded; the message names
            this node.
        """
        problems = self.validate_inputs(inputs)
        if problems:
            raise ValueError(f"{self.key}: {problems[0]}")
        records = inputs["records"]
        est_cls = _import_estimator(self.params["estimator"], self.key)
        rules = [FEATURE_TRANSFORMS[s["transform"]](s) for s in self.params["features"]]
        cells = [self._read_cell(i, row, rules) for i, row in enumerate(records)]
        out_rows, statuses = self._seed_outputs(records)
        fits = self._refit_blocks(est_cls, cells, out_rows, statuses)
        self._stamp_statuses(out_rows, statuses)
        self.write_artifact(ctx, REFIT_FITS_FILE, fits)
        self.log.info("status counts: %s", dict(Counter(statuses)))
        return {"records": out_rows, "fits": fits}

    def _read_cell(self, index, row, rules):
        """Parse one row into a :class:`_RefitCell`, refusing a row with no usable time."""
        _mapping_row(self.key, "sklearn-expanding-refit", row, index)
        params = self.params
        time = _finite_number(row.get(params["time_field"]))
        if time is None:
            raise ValueError(
                f"{self.key}: row {index} has no finite {params['time_field']!r} — "
                "a row with no time cannot be placed in a block"
            )
        group = None
        if "group_field" in params:
            if params["group_field"] not in row:
                raise ValueError(
                    f"{self.key}: row {index} carries no {params['group_field']!r} "
                    "group field"
                )
            group = row[params["group_field"]]
        block = int((time - params["block_origin_ms"]) // params["block_ms"])
        return _RefitCell(
            index,
            block,
            group,
            self._feature_vector(row, rules),
            _finite_number(row.get(params["label"])),
            _finite_number(row.get(params["known_field"])),
        )

    def _feature_vector(self, row, rules):
        """The transformed features of a row, or ``None`` if any is missing or out of domain."""
        vector = []
        for spec, rule in zip(self.params["features"], rules):
            value = _finite_number(row.get(spec["field"]))
            feature = None if value is None else rule.apply(value)
            if feature is None:
                return None
            vector.append(feature)
        return vector

    def _seed_outputs(self, records):
        """Row copies carrying empty output fields, plus a status list; refuses clashes."""
        output = self.params["output_field"]
        status_field = output + REFIT_STATUS_SUFFIX
        out_rows = []
        for i, row in enumerate(records):
            clash = [name for name in (output, status_field) if name in row]
            if clash:
                raise ValueError(
                    f"{self.key}: row {i} already carries {clash} — the node "
                    "adds these fields and will not overwrite them"
                )
            out_rows.append(dict(row))
        return out_rows, [None] * len(records)

    def _stamp_statuses(self, out_rows, statuses):
        """Write each row's status, and ``None`` where no prediction was made."""
        output = self.params["output_field"]
        for row, status in zip(out_rows, statuses):
            row.setdefault(output, None)
            row[output + REFIT_STATUS_SUFFIX] = status

    def _refit_blocks(self, est_cls, cells, out_rows, statuses):
        """Walk blocks and groups in time order; fit, predict, return the fit records."""
        groups = {}
        for cell in cells:
            if cell.vector is None:
                statuses[cell.index] = _STATUS_BAD
            elif cell.block < self.params["min_train_blocks"]:
                statuses[cell.index] = _STATUS_WARMUP
            else:
                groups.setdefault((cell.block, cell.group), []).append(cell)
        pool = self._training_pools(cells)
        # Each pool's known instants, listed once rather than once per block.
        known = {group: [c.known for c in members] for group, members in pool.items()}
        fits = []
        for (block, group), members in sorted(groups.items(), key=lambda kv: kv[0][0]):
            start = self.params["block_origin_ms"] + block * self.params["block_ms"]
            fits.append(self._fit_block(
                est_cls, start, group, members, pool.get(group), known.get(group),
                out_rows, statuses,
            ))
        return fits

    @staticmethod
    def _training_pools(cells):
        """Per group, the trainable cells sorted by the instant their label became known."""
        pool = {}
        for cell in cells:
            if cell.vector is not None and cell.label is not None and cell.known is not None:
                pool.setdefault(cell.group, []).append(cell)
        for members in pool.values():
            members.sort(key=lambda c: c.known)
        return pool

    def _fit_block(self, est_cls, start, group, members, pool, known, out_rows, statuses):
        """Fit one block and group on the rows known before ``start``; return its fit record.

        ``known`` is ``pool``'s known instants in order (``None`` with no pool).
        """
        train = (pool or [])[: bisect_left(known or [], start)]
        record = {
            "block_start_ms": start,
            "group": group,
            "n_train": len(train),
            "cutoff_ms": start,
            "n_predicted": 0,
            "status": _STATUS_OK,
        }
        refusal = self._cannot_fit(train)
        if refusal is not None:
            record["status"] = refusal
            for cell in members:
                statuses[cell.index] = refusal
            return record
        estimator = self._fresh_estimator(est_cls)
        estimator.fit([c.vector for c in train], [c.label for c in train])
        scores = self._predict(estimator, [c.vector for c in members])
        for cell, score in zip(members, scores):
            out_rows[cell.index][self.params["output_field"]] = score
            statuses[cell.index] = _STATUS_OK
        record["n_predicted"] = len(members)
        record.update(self._coefficients(estimator))
        return record

    def _cannot_fit(self, train):
        """The status explaining why ``train`` cannot be fitted, or ``None``."""
        if not train:
            return _STATUS_NO_TRAIN
        method = self.params.get("predict_method", DEFAULT_REFIT_PREDICT_METHOD)
        # Fewer than two distinct labels = all equal the first: labels are
        # finite floats, so ``==`` is the set's own equality; stops at the
        # first second class instead of hashing the whole train set.
        first = train[0].label
        if method == "predict_proba" and all(c.label == first for c in train):
            return _STATUS_ONE_CLASS
        return None

    def _fresh_estimator(self, est_cls):
        """A newly constructed, seeded estimator — never reused across blocks."""
        path = self.params["estimator"]
        kwargs = dict(self.params.get("estimator_params", DEFAULT_REFIT_ESTIMATOR_PARAMS))
        estimator = _construct(est_cls, kwargs, path, self.key, "estimator_params")
        _apply_seed(estimator, self.params.get("seed"), path, self.key)
        return estimator

    def _predict(self, estimator, matrix):
        """One float per row: the positive-class probability, or the plain prediction."""
        method = self.params.get("predict_method", DEFAULT_REFIT_PREDICT_METHOD)
        if method == "predict_proba":
            proba = estimator.predict_proba(matrix)
            if len(proba[0]) != 2:
                raise ValueError(
                    f"{self.key}: predict_proba returned {len(proba[0])} classes — "
                    "this node is binary-only (the belief is P(classes_[1])); use "
                    "predict_method='predict' for other estimators"
                )
            return [float(row[1]) for row in proba]
        return [float(value) for value in estimator.predict(matrix)]

    @staticmethod
    def _coefficients(estimator):
        """``coef`` and ``intercept`` as plain lists when the estimator has ``coef_``."""
        if not hasattr(estimator, "coef_"):
            return {}
        import numpy

        out = {"coef": numpy.asarray(estimator.coef_, dtype=float).ravel().tolist()}
        intercept = numpy.asarray(getattr(estimator, "intercept_", []), dtype=float)
        flat = intercept.ravel().tolist()
        out["intercept"] = flat[0] if len(flat) == 1 else flat
        return out


class SklearnPredict(TrainableNode):
    """Inference-only: the signal behind a pinned artifact (role ``signal``).

    Always loads — the same verified path :class:`SklearnFit` uses under
    ``mode="load"`` — from ``params.artifact``; the sidecar supplies the
    feature order and predict method, so nothing about the fit is
    restated (or restatable, wrongly) in the document. ``default_mode``
    is ``"load"``, so an unset ``mode`` loads; ``mode="train"`` is refused
    by name (this node never fits — that is :class:`SklearnFit`'s job),
    and a node-level ``artifact`` that contradicts ``params.artifact`` is
    refused rather than silently picking one.
    """

    role = "signal"
    outputs = ("signal",)
    default_mode = "load"

    _PARAMS = ("artifact",)

    @classmethod
    def validate_params(cls, params):
        problems = []
        _reject_unknown(problems, params, cls._PARAMS)
        artifact = params.get("artifact")
        if "artifact" not in params:
            problems.append(
                "artifact is required — the pinned model file this node serves"
            )
        elif not isinstance(artifact, str) or not artifact:
            problems.append(
                f"artifact must be a non-empty path string, got {artifact!r}"
            )
        return problems

    def run_train(self, ctx, inputs):
        raise ValueError(
            f"{self.key}: mode='train' — this node never fits; it always "
            "loads its pinned params.artifact (train with sklearn-fit)"
        )

    def run_load(self, ctx, inputs):
        pinned = self.pinned_artifact(
            self.params.get("artifact"),
            missing=(
                "no artifact reference — this node always loads; set "
                "params.artifact (mode='load' may restate it)"
            ),
        )
        estimator, sidecar = _load_artifact(pinned, self.key)
        self.log.info(
            "serving %s from %s (fitted on %d row(s))",
            sidecar["estimator"],
            pinned,
            sidecar["n_rows"],
        )
        return {
            "signal": SklearnSignal(
                estimator,
                sidecar["features"],
                sidecar["predict_method"],
                pinned,
                loaded=True,
            )
        }


class SklearnSelect(FeatureSelector):
    """Choose which candidate columns survive, with any sklearn selector.

    A member of the fitted-transform family (ADR-0040) through
    :class:`~dskit.pipeline.fitted.FeatureSelector` (ADR-0042): the base
    owns the whole envelope — fitting on the DECLARED split and nothing
    else, canonical ordering, the persisted column list, the load-mode
    restore that never refits — and this class supplies the one hook,
    :meth:`surviving_features`.

    The selector arrives BY IMPORT PATH, the same doorway
    :class:`SklearnFit` opens for estimators, so the pack ships no
    per-selector wrapper class and a selector this file has never heard
    of works the day the library ships it. What sklearn cannot express in
    a JSON kwargs block gets its own path knob: ``estimator`` for the
    wrapper selectors that take an inner model (``RFE``,
    ``SelectFromModel``) and ``score_func`` for the univariate ones that
    take a scoring function (``SelectKBest``, ``SelectPercentile``).
    Everything else is the selector's own constructor kwargs, forwarded
    verbatim and validated by the constructor.

    Supervision is declared, not guessed: ``label`` names the target
    column when the selector needs one, and is absent when it does not
    (a variance threshold reads no target). A supervised selector with no
    label refuses by name rather than raising sklearn's positional-arg
    ``TypeError``.

    Parameters
    ----------
    params : dict
        ``selector`` (dotted import path, required), ``selector_params``
        (dict of its constructor kwargs, default ``{}``), ``estimator`` /
        ``estimator_params`` (the inner model for a wrapper selector,
        optional), ``score_func`` (dotted path to a scoring function,
        optional), ``label`` (target column, optional), plus
        :class:`~dskit.pipeline.fitted.FeatureSelector`'s ``features``
        (the candidates, required) and the family's ``fit_split`` /
        ``order_field`` / ``purity_check``.

    Examples
    --------
    Keep the two candidates mutual information likes best, learned from
    the train split alone::

        node = SklearnSelect("select", {
            "fit_split": "train",
            "features": ["ret_lag_0", "ret_lag_1", "spread"],
            "selector": "sklearn.feature_selection.SelectKBest",
            "selector_params": {"k": 2},
            "score_func": "sklearn.feature_selection.mutual_info_regression",
            "label": "y",
        })
        out = node.run(ctx, {"rows": rows})
        # -> out["features"] == ["ret_lag_0", "spread"]
    """

    #: ADR-0091 phase 2b: audited and licensed, and stated HERE rather
    #: than inherited — a subclass that ever overrode the load path would
    #: keep the base's licence silently. This class overrides only fit-path
    #: members, so its restore is ``FittedTransform.run_load`` ->
    #: ``_sidecar`` -> ``Node.read_artifact``: the fitted state is a JSON
    #: column list, never a pickled model, so no deserialiser takes a path
    #: and the library is named on the FIT path alone.
    serving_load_audited = True

    _PARAMS = FeatureSelector._PARAMS + (
        "estimator",
        "estimator_params",
        "label",
        "score_func",
        "selector",
        "selector_params",
    )

    @classmethod
    def validate_params(cls, params):
        """Problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            The family's problems, plus one per broken knob of this
            pack's own: a missing or malformed ``selector`` /
            ``estimator`` / ``score_func`` path, a kwargs block that is
            not a string-keyed dict, a non-string ``label``, and a
            ``selector_params`` entry restating a knob this node owns.
        """
        problems = super().validate_params(params)
        if "selector" not in params:
            problems.append(
                "selector is required — the dotted import path of the "
                f"selector class, e.g. {_SELECTOR_EXAMPLE!r}"
            )
        else:
            problems += _import_path_problems(
                "selector", params["selector"], example=_SELECTOR_EXAMPLE
            )
        problems += cls._path_knob_problems(params)
        est_params = params.get("estimator_params", {})
        problems += _kwargs_problems("estimator_params", est_params)
        if est_params and "estimator" not in params:
            problems.append(
                "estimator_params is set but estimator is not — those "
                "kwargs construct the inner estimator and nothing would "
                "read them"
            )
        label = params.get("label")
        if label is not None and (not isinstance(label, str) or not label):
            problems.append(
                f"label must be a non-empty row key naming the target the "
                f"selector supervises on (omit it for an unsupervised "
                f"selector), got {label!r}"
            )
        return problems

    @classmethod
    def _path_knob_problems(cls, params):
        """The optional path knobs, and the second-spelling rule."""
        problems = []
        for knob, example in _SELECTOR_PATH_KNOBS.items():
            if knob in params:
                problems += _import_path_problems(knob, params[knob], example=example)
        kwargs = params.get("selector_params", {})
        problems += _kwargs_problems("selector_params", kwargs)
        if not isinstance(kwargs, dict):
            return problems
        for knob in _SELECTOR_PATH_KNOBS:
            if knob in kwargs:
                problems.append(
                    f"selector_params carries {knob!r}, which this node owns "
                    f"as its own knob — declare it as params.{knob} (a dotted "
                    "import path). Two spellings of one constructor argument "
                    "would disagree, and a search space addressing the node's "
                    "knob would tune the loser"
                )
        return problems

    # -- the ONE hook (ADR-0042) --------------------------------------------

    def surviving_features(self, rows, params):
        """Fit the declared selector on ``rows`` and report the survivors.

        Parameters
        ----------
        rows : list
            The rows of the declared ``fit_split``, and nothing else —
            the base cut them, which is the whole leakage guarantee. The
            matrix is built HERE, from these rows, so there is no wider
            stream for the library to see.
        params : dict
            ``self.params``, passed through by the base.

        Returns
        -------
        list of str
            The candidates whose ``get_support`` mask is true.

        Raises
        ------
        ValueError
            When the selector path does not import, names a class that
            cannot report its support, rejects its kwargs, or needs a
            target the document declared no ``label`` for.
        """
        candidates = list(self.features())
        selector = self._build_selector()
        matrix = _design_matrix(rows, candidates, self.key)
        self._fit_selector(selector, matrix, self._targets(rows))
        support = list(selector.get_support())
        if len(support) != len(candidates):
            raise ValueError(
                f"{self.key}: {params['selector']} reported a support mask of "
                f"{len(support)} column(s) for {len(candidates)} candidate(s) "
                "— the mask must name one bool per candidate"
            )
        return [name for name, keep in zip(candidates, support) if keep]

    def _build_selector(self):
        """The constructed selector, with its path knobs resolved."""
        params = self.params
        path = params["selector"]
        cls_ = _import_selector(path, self.key)
        kwargs = dict(params.get("selector_params") or {})
        if "estimator" in params:
            inner = params["estimator"]
            kwargs["estimator"] = _construct(
                _import_estimator(inner, self.key),
                dict(params.get("estimator_params") or {}),
                inner,
                self.key,
                "estimator_params",
            )
        if "score_func" in params:
            kwargs["score_func"] = _import_callable(
                params["score_func"], self.key, "score_func"
            )
        return _construct(cls_, kwargs, path, self.key, "selector_params")

    def _targets(self, rows):
        """The target column for a supervised selector, or ``None``."""
        label = self.params.get("label")
        if label is None:
            return None
        return [_row_vector(row, i, (label,), self.key)[0]
                for i, row in enumerate(rows)]

    def _fit_selector(self, selector, matrix, targets):
        """Fit it — supervised exactly when a label was declared.

        The unsupervised call is wrapped because sklearn's own refusal
        does not say what to DO about it, and cannot be anticipated: a
        supervised selector is not identifiable from its ``fit``
        signature (``SelectKBest.fit`` spells ``y=None``, exactly like
        ``VarianceThreshold.fit``), and which class needs a target is a
        library tag this pack will not mirror. So the library's own words
        are quoted verbatim and the fix — declare ``label`` — is named
        beside them.
        """
        if targets is not None:
            selector.fit(matrix, targets)
            return
        try:
            selector.fit(matrix)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{self.key}: {self.params['selector']} refused a fit with no "
                f"target ({exc}) — if this selector supervises on one, declare "
                "the 'label' knob naming the row key that holds it"
            ) from exc


class SklearnSegment(FittedTransform):
    """Assign every row a SEGMENT learned from the train split alone.

    A member of the fitted-transform family (ADR-0040/0148): the base owns
    the whole envelope — fitting on the declared split and nothing else,
    the persisted JSON sidecar, the load-mode restore that never refits,
    and the row-independence screen — and this class supplies ``fit`` and
    ``apply_state``.

    The catalog is CLOSED (``kmeans``, ``minibatch_kmeans``, ``birch``),
    unlike this pack's estimator and selector doorways, which take any
    import path. The reason is the state: this node persists EXTRACTED
    centers and labels as JSON rather than a pickled model, and only
    these three are known to expose them. A native model is never
    written, so a serving run restores a plain JSON object and no
    deserialiser takes a path.

    ``segment`` names the assigned center's label and ``segment_model_id``
    the sha256 of the canonical state that assigned it — on every row AND
    as a port, so a downstream row can be traced to the exact segmentation
    that produced it. No cluster-quality score is reported: choosing
    between segmentations on an internal score is model selection, and
    this node deliberately supplies no objective for one.

    Parameters
    ----------
    params : dict
        ``algorithm`` (required, one of ``"kmeans"``,
        ``"minibatch_kmeans"``, ``"birch"``), ``algorithm_params`` (dict
        of that class's constructor kwargs, default ``{}``), ``features``
        (required, the row keys the distance reads, in center order),
        ``seed`` (int in ``[0, 2**32)``, default 0, threaded as
        ``random_state``; refused beside ``birch``, which consumes none),
        plus the family's ``fit_split`` / ``order_field`` /
        ``purity_check``.

    Examples
    --------
    Learn three regimes from the train split and label every row::

        node = SklearnSegment("regime", {
            "fit_split": "train",
            "features": ["feature_a", "feature_b"],
            "algorithm": "kmeans",
            "algorithm_params": {"n_clusters": 3, "n_init": 1},
            "seed": 17,
        })
        out = node.run(ctx, {"rows": rows})
        # -> out["rows"][0]["segment"] == 2
        # -> out["segment_model_id"] == "9f86d0…"
    """

    # NOT ``serving_load_audited`` (ADR-0091 phase 2b), deliberately. This
    # class's restore has the same JSON-only shape its ``sklearn-select``
    # sibling was licensed for — ``FittedTransform.run_load`` -> ``_sidecar``
    # -> ``Node.read_artifact``, with no deserialiser taking a path — so it
    # would very likely pass the same audit. But ADR-0160 adds no production
    # authority, and licensing a kind to serve a release is authority.
    # `serving_effect` therefore answers ``forbidden`` here, and widening
    # that is its own ADR with its own audit, not a line inherited from a
    # sibling that happens to look alike.

    outputs = FittedTransform.outputs + ("segment_model_id",)

    _PARAMS = FittedTransform._PARAMS + (
        "algorithm",
        "algorithm_params",
        "features",
        "seed",
    )

    # -- the knobs ---------------------------------------------------------

    def features(self):
        """The declared feature keys, in the order centers are stored (list)."""
        declared = self.params.get("features")
        return list(declared) if isinstance(declared, (list, tuple)) else []

    def algorithm(self):
        """The catalog member this node fits (str)."""
        return self.params.get("algorithm")

    # -- validation --------------------------------------------------------

    @classmethod
    def validate_params(cls, params):
        """Problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            The family's problems, plus one per broken knob of this
            class's own: a missing or off-catalog ``algorithm``, a
            ``features`` list that is not distinct and non-empty, a
            malformed ``algorithm_params`` block, and any spelling of
            randomness the selected algorithm cannot honour.

        Notes
        -----
        ``fit_split`` is NOT narrowed here. This is the family's own
        mode-blind classmethod, which cannot see whether the node will
        fit or restore; the literal-``"train"`` gates live in
        :meth:`validate_train_inputs` and :meth:`fit`.
        """
        problems = super().validate_params(params)
        if "features" not in params:
            problems.append(
                "features is required — the row keys the distance reads, in "
                "the order the centers store them"
            )
        else:
            problems += _feature_list_problems("features", params["features"])
        problems += cls._algorithm_problems(params)
        return problems

    @classmethod
    def _algorithm_problems(cls, params):
        """The closed catalog, its kwargs block, and one source of randomness."""
        problems = []
        algorithm = params.get("algorithm")
        if algorithm not in _SEGMENT_ALGORITHMS:
            problems.append(
                f"algorithm is required and must be one of "
                f"{list(_SEGMENT_ALGORITHMS)} — this node extracts centers "
                "into JSON, so the catalog is closed rather than an "
                f"arbitrary import path, got {algorithm!r}"
            )
        kwargs = params.get("algorithm_params", {})
        problems += _kwargs_problems("algorithm_params", kwargs)
        if isinstance(kwargs, dict) and any(
            isinstance(key, str) and not key for key in kwargs
        ):
            problems.append(
                "algorithm_params carries an empty key — no callable takes "
                "one as a keyword argument, so it is a plan-time shape error "
                "wearing a run-time costume. Narrowed for THIS node rather "
                "than in the shared kwargs rule, which is also what "
                "load_bundle grades a written manifest by"
            )
        problems += cls._randomness_problems(params, algorithm, kwargs)
        return problems

    @classmethod
    def _randomness_problems(cls, params, algorithm, kwargs):
        """One source of randomness, and only where the algorithm has one."""
        problems = []
        seeded = algorithm in _SEEDED_SEGMENT_ALGORITHMS
        if isinstance(kwargs, dict) and "random_state" in kwargs:
            problems.append(
                "algorithm_params.random_state is set — declare params.seed "
                "instead, the one knob this node threads into the estimator "
                "and records"
                if seeded else
                f"algorithm_params.random_state is set, but {algorithm!r} "
                "consumes no random state — the kwarg would be refused by "
                "the constructor, and recording it would be provenance for "
                "something that never happened"
            )
        if "seed" not in params:
            return problems
        if seeded or algorithm not in _SEGMENT_ALGORITHMS:
            problems += _seed_problems(params["seed"])
        else:
            problems.append(
                f"seed is set, but {algorithm!r} has no random_state "
                "contract — a seed it cannot consume would be false "
                "provenance; drop the knob"
            )
        return problems

    def validate_train_inputs(self, inputs):
        """Problems a FIT reads, empty when none — the FIRST literal-``"train"`` gate.

        Parameters
        ----------
        inputs : dict
            The materialized inputs; unused — this gate asks about the
            declared split, which the stream cannot answer for.

        Returns
        -------
        list of str
            One problem when ``fit_split`` is anything but ``"train"``.
        """
        problem = _non_train_fit_split_problem(self.fit_split())
        return [problem] if problem else []

    def validate_load_inputs(self, inputs):
        """Problems a RESTORE reads, empty when none.

        Parameters
        ----------
        inputs : dict
            The materialized inputs; unused.

        Returns
        -------
        list of str
            One problem per FITTING knob the document declared.
            ``seed`` and ``algorithm_params`` describe how a state was
            learned, never what the extracted predictor IS — a load that
            accepted them would imply it could rebuild the native model
            they configured, which this class never persisted.
        """
        return [
            f"{knob} describes FITTING, not the restored state — a loaded "
            "segmentation is centers and labels, and nothing in it can be "
            f"rebuilt from {knob}; drop the knob under mode='load'"
            for knob in ("algorithm_params", "seed")
            if knob in self.params
        ]

    def row_problems(self, rows):
        """Ways ``rows`` cannot be segmented; empty when every one can.

        This class's per-row admission is bespoke — it inherits none —
        and it is the SOLE owner of the rule, reached from THREE places:
        this node's own stream, the second stream an
        :class:`~dskit.pipeline.fitted.ApplyTransform` carrier projects,
        and :meth:`fit` itself, so a caller reaching the fit directly
        cannot learn a state from rows :meth:`apply_state` would then
        refuse to assign.

        Bounded by the RULES, not by the stream: each distinct rule is
        reported once, naming the first row that broke it. A stream whose
        every row lacks a declared feature would otherwise answer one
        message per row per feature — unreadable at a hundred rows, and
        the validator itself becoming the memory event at a million.
        :meth:`~dskit.pipeline.fitted.Standardize.row_problems` names the
        first offender for the same reason.

        Parameters
        ----------
        rows : list
            The stream, already known to be a list.

        Returns
        -------
        list of str
            One problem per BROKEN RULE: a row that is not a mapping, a
            declared feature that is absent, a declared feature that is
            not a finite real number (a ``bool`` is not one — ``True``
            would otherwise enter the distance as ``1``), and either key
            this node writes already being present.
        """
        return self._unusable_rows(rows, self.features())

    def _unusable_rows(self, rows, features):
        """The row rule, over whichever feature list is about to be read."""
        if _feature_list_problems("features", features):
            # validate_params already named the broken knob; repeating it
            # once per row would bury the message that matters.
            features = ()
        first = {}
        for index, row in enumerate(rows):
            for key, message in self._broken_rules(index, row, features):
                first.setdefault(key, message)
        return list(first.values())

    def _broken_rules(self, index, row, features):
        """``(rule key, message)`` for every rule ONE row breaks."""
        if not isinstance(row, Mapping):
            yield ("not-a-mapping",), (
                f"rows[{index}] is a {type(row).__name__} — a segment reads "
                "features by key and writes two keys of its own, so every "
                "row must be a mapping"
            )
            return
        for name in features:
            if name not in row:
                yield ("feature-absent", name), (
                    f"rows[{index}] carries no {name!r} — EVERY row is "
                    "assigned, so every row must carry every declared "
                    "feature (cut or repair the stream upstream)"
                )
            elif not number_ok(row[name]):
                yield ("feature-not-a-number", name), (
                    f"rows[{index}] field {name!r} is {row[name]!r}, not a "
                    "finite real number — the assignment is arithmetic on "
                    "the declared features, and a bool is not a number here"
                )
        for name in _SEGMENT_OUTPUT_KEYS:
            if name in row:
                yield ("output-key-present", name), (
                    f"rows[{index}] already carries {name!r}, which this "
                    "node writes — a segmentation never overwrites the "
                    "evidence it was handed; rename the field upstream"
                )

    # -- the fitted state --------------------------------------------------

    def fit(self, rows, params):
        """Learn the segmentation from the train split's rows.

        Parameters
        ----------
        rows : list
            The rows of the declared ``fit_split``, and nothing else —
            the base cut them, which is the whole leakage guarantee.
        params : dict
            ``self.params``, passed through by the base.

        Returns
        -------
        dict
            ``schema``, ``algorithm``, ``features``, ``centers`` and
            ``center_labels`` — exactly those, all JSON-safe. No native
            estimator is persisted, and no fitting knob is recorded: a
            restored state is a predictor, not a recipe for rebuilding
            one.

        Raises
        ------
        ValueError
            When ``fit_split`` is anything but ``"train"`` (the SECOND of
            the two gates — a caller reaching here directly never passed
            the first), when a row breaks this class's own
            :meth:`row_problems` rule (the same repetition, for the same
            caller), when the catalog member rejects ``algorithm_params``
            or refuses the fit, or when the fitted estimator exposes no
            usable centers and labels. Nothing is written in any case.
        """
        problem = _non_train_fit_split_problem(params.get("fit_split"))
        if problem:
            raise ValueError(f"{self.key}: {problem}")
        algorithm = params["algorithm"]
        features = list(params["features"])
        unusable = self._unusable_rows(rows, features)
        if unusable:
            raise ValueError(
                f"{self.key}: {'; '.join(unusable)}. That is this class's "
                "own row rule, asked here for the same reason the fit_split "
                "check is: a caller reaching fit() directly would otherwise "
                "learn a state from rows apply_state then refuses to assign "
                "— the pack's shared matrix reader counts a bool as 0/1, and "
                "this class does not"
            )
        matrix = _design_matrix(rows, features, self.key)
        estimator = self._fitted_estimator(algorithm, params, matrix)
        centers, labels = self._extracted(estimator, algorithm, len(features))
        return {
            "schema": SEGMENT_SCHEMA,
            "algorithm": algorithm,
            "features": features,
            "centers": centers,
            "center_labels": labels,
        }

    def apply_state(self, state, rows, params):
        """Assign every row the label of its nearest center.

        Pure and ROW-INDEPENDENT by construction: a row's answer is the
        squared Euclidean distance from its own coordinates to each
        stored center, and nothing about the other rows enters it. That
        is what makes a served row's segment the same whether it arrives
        alone or in a batch — the family's classic leak, structurally
        absent rather than merely screened for.

        Parameters
        ----------
        state : dict
            What :meth:`fit` learned, or what load mode restored. The
            coordinates are read in the STATE's feature order, never the
            document's: the centers are points in that space, and
            :meth:`state_problems` has already refused a document that
            restates it differently.
        rows : list
            EVERY row of the input stream, whatever split it came from.
        params : dict
            ``self.params``; unused — everything the assignment needs is
            in the state.

        Returns
        -------
        list of dict
            A NEW row per input row, in order, carrying every field it
            arrived with plus exactly ``segment`` (the assigned center's
            label) and ``segment_model_id``. Input rows are never
            mutated.

        Raises
        ------
        ValueError
            When a row cannot supply a declared feature as a finite real
            number — which :meth:`row_problems` refuses at both doorways,
            so reaching it here means a caller went around them.
        """
        centers, labels = state["centers"], state["center_labels"]
        features = state["features"]
        model_id = self.segment_model_id(state)
        return [
            {
                **row,
                "segment": labels[
                    self._nearest(centers, self._point(row, features, index))
                ],
                "segment_model_id": model_id,
            }
            for index, row in enumerate(rows)
        ]

    def _nearest(self, centers, point):
        """The closest center's INDEX; a tie goes to the lowest index.

        Deciding a tie by index rather than by whichever center happened
        to be compared first is what keeps the same row in the same
        segment on a different machine: ``<`` is strict, so an equal
        distance never displaces the earlier center.
        """
        best, best_distance = 0, None
        for index, center in enumerate(centers):
            distance = math.fsum(
                (a - b) ** 2 for a, b in zip(point, center)
            )
            if best_distance is None or distance < best_distance:
                best, best_distance = index, distance
        return best

    def _point(self, row, features, index):
        """One row's coordinates in the STATE's feature order, or a refusal."""
        point = []
        mapping = isinstance(row, Mapping)
        for name in features:
            value = row.get(name) if mapping else None
            if type(value) is float and math.isfinite(value):
                point.append(value)  # what _segment_number answers: float(x) is x
                continue
            number = _segment_number(value)
            if number is None:
                raise ValueError(
                    f"{self.key}: rows[{index}] cannot be assigned — "
                    f"{name!r} is {value!r}, not a finite real number. "
                    "row_problems refuses this at both doorways, so a "
                    "stream reaching here unvalidated came past them"
                )
            point.append(number)
        return point

    def state_metrics(self, state):
        """Numeric metrics describing a fitted segmentation.

        Parameters
        ----------
        state : dict
            The fitted state.

        Returns
        -------
        dict
            ``n_segments`` — how many DISTINCT labels the state can
            assign, which is fewer than the center count whenever a
            member maps many sub-centers onto one label. No cluster score
            appears here: an internal quality number reported beside the
            run is one a search would rank segmentations by, and this
            node deliberately supplies no such objective.
        """
        return {"n_segments": len(set(state["center_labels"]))}

    def state_outputs(self, state):
        """The model id as a PORT as well as a row field.

        Parameters
        ----------
        state : dict
            The fitted state.

        Returns
        -------
        dict
            ``segment_model_id``. A downstream node that must record
            WHICH segmentation labelled its rows needs the value itself,
            and metrics cannot carry it — they are numbers a report
            summarizes.
        """
        return {"segment_model_id": self.segment_model_id(state)}

    def segment_model_id(self, state):
        """This segmentation's identity: the canonical digest of ``state``.

        Parameters
        ----------
        state : dict
            The fitted state, as :meth:`fit` returned it or a load
            restored it.

        Returns
        -------
        str
            Lowercase sha256 of the state's canonical JSON. RECOMPUTED
            every time, never read from a field the artifact carries — an
            id a file could state is an id a file could lie about.
        """
        return _canonical_digest(state)

    def _fitted_estimator(self, algorithm, params, matrix):
        """The catalog member, constructed and fitted — refusals name both."""
        path = _SEGMENT_PATHS[algorithm]
        named = f"algorithm {algorithm!r} ({path})"
        kwargs = dict(params.get("algorithm_params") or {})
        if algorithm in _SEEDED_SEGMENT_ALGORITHMS:
            kwargs["random_state"] = params.get("seed", DEFAULT_SEGMENT_SEED)
        estimator = _construct(
            _import_object(path, self.key, subject="segmentation"),
            kwargs,
            named,
            self.key,
            "algorithm_params",
        )
        try:
            estimator.fit(matrix)
        except Exception as exc:  # noqa: BLE001 - a refusal must name the node
            raise ValueError(
                f"{self.key}: {named} refused to fit {len(matrix)} row(s) of "
                f"{len(matrix[0])} feature(s): {exc}"
            ) from exc
        return estimator

    def _extracted(self, estimator, algorithm, width):
        """The fitted estimator's centers and labels, as JSON state."""
        centers_attr, labels_attr = _SEGMENT_ATTRIBUTES[algorithm]
        centers = _segment_rows(
            self._fitted_attribute(estimator, centers_attr, algorithm)
        )
        labels = self._center_labels(estimator, algorithm, labels_attr, centers)
        problems = _segment_geometry_problems(centers, labels, width)
        if problems:
            raise ValueError(
                f"{self.key}: {algorithm!r} fitted a segmentation this node "
                f"cannot store — {'; '.join(problems)}. Nothing was written"
            )
        return (
            [[float(value) for value in center] for center in centers],
            [_segment_label(label) for label in labels],
        )

    def _center_labels(self, estimator, algorithm, labels_attr, centers):
        """The label per center: positional for KMeans, read for Birch.

        The KMeans family's labels ARE the center positions by
        definition, so deriving them proves nothing and reading a
        second attribute would invent a source. Birch's sub-centers map
        MANY-to-one onto global labels, so its list is read.
        """
        if labels_attr is None:
            return list(range(len(centers))) if centers else None
        raw = self._fitted_attribute(estimator, labels_attr, algorithm)
        if isinstance(raw, (str, bytes, Mapping)):
            return None
        try:
            return list(raw)
        except TypeError:
            return None

    def _fitted_attribute(self, estimator, name, algorithm):
        """One fitted attribute, or a refusal naming the node and the member."""
        value = getattr(estimator, name, None)
        if value is None:
            raise ValueError(
                f"{self.key}: {algorithm!r} exposes no {name!r} after fit — "
                "this node stores EXTRACTED centers and labels rather than a "
                "pickled model, so a member without them cannot be stored. "
                "Nothing was written"
            )
        return value

    # -- what a RESTORE is held to ----------------------------------------

    def state_problems(self, state):
        """Ways a restored state is broken or misdescribed; empty when neither.

        Parameters
        ----------
        state : dict
            The restored state, as :meth:`fit` returned it.

        Returns
        -------
        list of str
            The stored schema's own problems first — it is read verbatim,
            so it is checked completely — then one problem per knob this
            document declares that the state contradicts. ``seed`` and
            ``algorithm_params`` are NOT compared: they describe fitting,
            not the extracted predictor, and :meth:`validate_load_inputs`
            has already refused them.
        """
        problems = self._state_shape_problems(state)
        if problems:
            return problems
        if state["algorithm"] != self.algorithm():
            problems.append(
                f"the restored state was fitted with algorithm "
                f"{state['algorithm']!r}, this document declares "
                f"{self.algorithm()!r}"
            )
        if state["features"] != self.features():
            problems.append(
                f"the restored state reads features {state['features']}, "
                f"this document declares {self.features()} — the centers are "
                "points in the STATE's feature order, so a restated list in "
                "any other order would measure distance on the wrong axes"
            )
        return problems

    def _state_shape_problems(self, state):
        """The stored schema, checked completely — a load reads it verbatim."""
        if set(state) != set(_SEGMENT_STATE_KEYS):
            return [
                f"the restored state carries keys {sorted(state)}, not "
                f"exactly {sorted(_SEGMENT_STATE_KEYS)}"
            ]
        problems = []
        if state["schema"] != SEGMENT_SCHEMA:
            problems.append(
                f"the restored state declares schema {state['schema']!r}, "
                f"not {SEGMENT_SCHEMA!r}"
            )
        if state["algorithm"] not in _SEGMENT_ALGORITHMS:
            problems.append(
                f"the restored state names algorithm {state['algorithm']!r}, "
                f"outside this node's catalog {list(_SEGMENT_ALGORITHMS)}"
            )
        problems += _feature_list_problems("features", state["features"])
        if problems:
            return problems
        labels = state["center_labels"]
        return _segment_geometry_problems(
            _segment_rows(state["centers"]),
            labels if isinstance(labels, list) else None,
            len(state["features"]),
        )

    def sidecar_problems(self, payload):
        """Ways the restored ARTIFACT is unfit here; empty when it is not.

        Parameters
        ----------
        payload : dict
            The sidecar as it was written.

        Returns
        -------
        list of str
            One problem when the artifact records a fit on anything but
            ``"train"``. ADR-0040 lets a load omit ``fit_split``
            entirely, and the base compares it only when the document
            declared one — so without this hook an omitted declaration is
            all it takes to restore a segmentation fitted on held-out
            rows.
        """
        problem = _non_train_fit_split_problem(payload.get("fit_split"))
        if problem is None:
            return []
        return [
            f"the restored artifact records that {problem}. A load may omit "
            "fit_split, so the artifact's own record is the only thing that "
            "can catch this"
        ]


class SklearnReduction(FittedTransform):
    """Project rows onto learned axes — PCA or TruncatedSVD (ADR-0149).

    A member of the fitted-transform family (ADR-0040): the base owns the
    whole envelope — fitting on the declared split and nothing else, the
    persisted JSON sidecar, the load-mode restore that never refits, and
    the row-independence screen — and this class supplies ``fit`` and
    ``apply_state``.

    The catalog is CLOSED (``pca``, ``svd``), unlike this pack's estimator
    and selector doorways, which take any import path. The reason is the
    state: this node persists EXTRACTED ``components_`` (and, for ``pca``,
    ``mean_``) as JSON rather than a pickled model, and only these two
    expose that extraction behind a projection that is a plain matrix
    multiply this module owns. A native model is never written, so a
    serving run restores a plain JSON object and no deserialiser takes a
    path.

    The projection is computed HERE from the stored arrays — for ``pca``,
    ``(X - mean_) @ components_.T``; for ``svd``, ``X @ components_.T`` —
    and must equal the fitted estimator's own ``transform`` on fixtures,
    proven per catalog member. The declared ``features`` columns are
    DROPPED from every output row and replaced by ``component_<i>`` for
    ``i`` in ``0..n_components-1``; every non-feature column rides along.
    ``reduction_model_id`` (the sha256 of the canonical state, recomputed
    never copied) labels every row and is also a port, so a downstream row
    can be traced to the exact projection that produced it. No
    variance/reconstruction score is reported: an internal quality number
    is one a search would rank reductions by, which is model selection this
    node deliberately supplies no objective for.

    Parameters
    ----------
    params : dict
        ``algorithm`` (required, one of ``"pca"``, ``"svd"``),
        ``features`` (required, the row keys the matrix reads, in column
        order), ``n_components`` (required, a non-bool int ``>= 1`` and
        ``<= len(features)`` — the projected width), ``algorithm_params``
        (dict of the class's constructor kwargs, default ``{}``; ``seed``
        is threaded as ``random_state`` for either member), plus the
        family's ``fit_split`` / ``order_field`` / ``purity_check``.

    Examples
    --------
    Project two features onto two principal axes::

        node = SklearnReduction("reduce", {
            "fit_split": "train",
            "features": ["feature_a", "feature_b"],
            "algorithm": "pca",
            "n_components": 2,
            "seed": 17,
        })
        out = node.run(ctx, {"rows": rows})
        # -> out["rows"][0]["component_0"] == ...
        # -> out["reduction_model_id"] == "9f86d0…"
    """

    outputs = FittedTransform.outputs + (_MODEL_ID_FIELD,)

    _PARAMS = FittedTransform._PARAMS + (
        "algorithm",
        "algorithm_params",
        "features",
        "n_components",
        "seed",
    )

    # -- the knobs ---------------------------------------------------------

    def features(self):
        """The declared feature keys, in the order components store them (list)."""
        declared = self.params.get("features")
        return list(declared) if isinstance(declared, (list, tuple)) else []

    def algorithm(self):
        """The catalog member this node fits (str)."""
        return self.params.get("algorithm")

    def n_components(self):
        """The declared projected width, or ``None`` when undeclared (int)."""
        return self.params.get("n_components")

    def _component_names(self, width=None):
        """The projected column names for ``width`` (default the declared one).

        The width is a parameter, not read from ``self.params``: the fit
        path hands the width it is about to fit, so the collision rule and
        the matrix can never disagree about which names are produced.
        """
        if width is None:
            width = self.n_components()
        if isinstance(width, bool) or not isinstance(width, int) or width < 1:
            return []
        return [f"{_COMPONENT_PREFIX}_{i}" for i in range(width)]

    # -- validation --------------------------------------------------------

    @classmethod
    def validate_params(cls, params):
        """Problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            The family's problems, plus one per broken knob of this
            class's own: a missing or off-catalog ``algorithm``, a
            ``features`` list that is not distinct and non-empty, a
            missing or malformed ``n_components``, a malformed
            ``algorithm_params`` block, a malformed ``seed``, and any
            second spelling of a knob this node already owns.
        """
        problems = super().validate_params(params)
        if "features" not in params:
            problems.append(
                "features is required — the row keys the matrix reads, in "
                "the order the components store them"
            )
        else:
            problems += _feature_list_problems("features", params["features"])
        problems += cls._algorithm_problems(params)
        return problems

    @classmethod
    def _algorithm_problems(cls, params):
        """The closed catalog, its kwargs block, and the shadowed knobs."""
        problems = []
        algorithm = params.get("algorithm")
        if algorithm not in _REDUCTION_ALGORITHMS:
            problems.append(
                f"algorithm is required and must be one of "
                f"{list(_REDUCTION_ALGORITHMS)} — this node extracts "
                "components into JSON, so the catalog is closed rather than "
                f"an arbitrary import path, got {algorithm!r}"
            )
        kwargs = params.get("algorithm_params", {})
        problems += _kwargs_problems("algorithm_params", kwargs)
        if isinstance(kwargs, dict) and any(
            isinstance(key, str) and not key for key in kwargs
        ):
            problems.append(
                "algorithm_params carries an empty key — no callable takes "
                "one as a keyword argument, so it is a plan-time shape error "
                "wearing a run-time costume"
            )
        problems += cls._n_components_problems(params)
        problems += cls._shadowed_knob_problems(kwargs)
        problems += cls._feature_component_overlap_problems(params)
        if "seed" in params:
            problems += _seed_problems(params["seed"])
        return problems

    @classmethod
    def _feature_component_overlap_problems(cls, params):
        """Refuse a declared feature that is also a produced column name.

        A projection DROPS the declared features and ADDS ``component_<i>``
        for ``i`` in ``0..n_components-1``; a feature that IS one of those
        names is both dropped and written, so no run can ever succeed and
        the row rule's remedy ("rename the field upstream") is the wrong
        one. All three facts — the features, the width, and the prefix —
        are known at plan time, so the refusal happens where the document
        is read, not where it executes.
        """
        features = params.get("features")
        width = params.get("n_components")
        if (
            not isinstance(features, (list, tuple))
            or not all(isinstance(name, str) for name in features)
            or isinstance(width, bool)
            or not isinstance(width, int)
            or width < 1
        ):
            return []
        produced = {f"{_COMPONENT_PREFIX}_{i}" for i in range(width)}
        overlap = sorted(set(features) & produced)
        if not overlap:
            return []
        return [
            f"features declares {overlap}, which this node writes as a "
            "projected column name — a projected column cannot also be a "
            "source feature; rename the feature upstream"
        ]

    @classmethod
    def _n_components_problems(cls, params):
        """``n_components`` is a non-bool int ``>= 1`` and ``<= len(features)``."""
        if "n_components" not in params:
            return [
                "n_components is required — the number of projected columns "
                "the output emits"
            ]
        value = params["n_components"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return [
                f"n_components must be a non-bool int >= 1, got {value!r}"
            ]
        features = params.get("features")
        if isinstance(features, (list, tuple)) and value > len(features):
            return [
                f"n_components={value} exceeds the {len(features)} declared "
                "feature(s) — a projection cannot emit more axes than its "
                "source columns"
            ]
        return []

    @classmethod
    def _shadowed_knob_problems(cls, kwargs):
        """Refuse a second spelling of a knob this node already owns.

        Reads :data:`_REDUCTION_SHADOWED_KNOBS` — the one owner of which
        constructor args are already claimed by the node's own knobs — so
        a name added there is refused the same day, and a name dropped
        there stops being refused. An inline second copy is exactly the
        drift the module docstring's duplication rule exists to prevent.
        """
        if not isinstance(kwargs, dict):
            return []
        return [
            f"algorithm_params.{name} is set — {reason}"
            for name, reason in _REDUCTION_SHADOWED_KNOBS.items()
            if name in kwargs
        ]

    def validate_load_inputs(self, inputs):
        """Problems a RESTORE reads, empty when none.

        Parameters
        ----------
        inputs : dict
            The materialized inputs; unused.

        Returns
        -------
        list of str
            One problem per FITTING knob the document declared.
            ``seed`` and ``algorithm_params`` describe how a state was
            learned, never what the extracted projection IS — a load that
            accepted them would imply it could rebuild the native model
            they configured, which this node never persisted.
        """
        return [
            f"{knob} describes FITTING, not the restored state — a loaded "
            "projection is components (and, for pca, a mean), and nothing "
            f"in it can be rebuilt from {knob}; drop the knob under "
            "mode='load'"
            for knob in ("algorithm_params", "seed")
            if knob in self.params
        ]

    def row_problems(self, rows):
        """Ways ``rows`` cannot be projected; empty when every one can.

        This class's per-row admission is bespoke — it inherits none — and
        it is the SOLE owner of the rule, reached from the fitting node's
        own stream, the second stream an
        :class:`~dskit.pipeline.fitted.ApplyTransform` carrier projects, and
        :meth:`fit` itself. Bounded by the RULES, not the stream: each
        distinct rule is reported once, naming the first row that broke it.

        Parameters
        ----------
        rows : list
            The stream, already known to be a list.

        Returns
        -------
        list of str
            One problem per BROKEN RULE: a row that is not a mapping, a
            declared feature that is absent, a declared feature that is
            not a finite real number (a ``bool`` is not one), and a
            projected column name the row already carries.
        """
        features = self.features()
        if _feature_list_problems("features", features):
            features = ()
        return self._unusable_rows(rows, features, self._component_names())

    def _unusable_rows(self, rows, features, component_names):
        """The row rule over whichever feature list is about to be read."""
        first = {}
        for index, row in enumerate(rows):
            for key, message in self._broken_rules(
                index, row, features, component_names
            ):
                first.setdefault(key, message)
        return list(first.values())

    def _broken_rules(self, index, row, features, component_names):
        """``(rule key, message)`` for every rule ONE row breaks."""
        if not isinstance(row, Mapping):
            yield ("not-a-mapping",), (
                f"rows[{index}] is a {type(row).__name__} — a reduction "
                "reads features by key and writes component columns of its "
                "own, so every row must be a mapping"
            )
            return
        for name in features:
            if name not in row:
                yield ("feature-absent", name), (
                    f"rows[{index}] carries no {name!r} — EVERY row is "
                    "projected, so every row must carry every declared "
                    "feature (cut or repair the stream upstream)"
                )
            elif not number_ok(row[name]):
                yield ("feature-not-a-number", name), (
                    f"rows[{index}] field {name!r} is {row[name]!r}, not a "
                    "finite real number — the projection is a matrix "
                    "multiply over the declared features, and a bool is not "
                    "a number here"
                )
        for name in component_names:
            if name in row:
                yield ("output-key-present", name), (
                    f"rows[{index}] already carries {name!r}, which this "
                    "node writes — a reduction never overwrites the "
                    "evidence it was handed; rename the field upstream"
                )
        if _MODEL_ID_FIELD in row:
            yield ("output-key-present", _MODEL_ID_FIELD), (
                f"rows[{index}] already carries {_MODEL_ID_FIELD!r}, which "
                "this node writes — a reduction never overwrites the "
                "evidence it was handed; rename the field upstream"
            )

    # -- the fitted state --------------------------------------------------

    def fit(self, rows, params):
        """Learn the projection from the fit split's rows.

        Parameters
        ----------
        rows : list
            The rows of the declared ``fit_split``, and nothing else — the
            base cut them, which is the whole leakage guarantee.
        params : dict
            ``self.params``, passed through by the base.

        Returns
        -------
        dict
            ``schema``, ``algorithm``, ``features``, ``components``, and —
            for ``pca`` only — ``mean``. Exactly those, all JSON-safe. No
            native estimator is persisted.

        Raises
        ------
        ValueError
            When a row breaks this class's own :meth:`row_problems` rule
            (the same repetition a direct caller could otherwise go around),
            when the catalog member rejects ``algorithm_params`` or refuses
            the fit, or when the fitted estimator exposes no usable
            components — including a component count sklearn silently
            clamped below the declared ``n_components``. Nothing is written.
        """
        features = list(params["features"])
        unusable = self._unusable_rows(
            rows, features, self._component_names(params["n_components"])
        )
        if unusable:
            raise ValueError(
                f"{self.key}: {'; '.join(unusable)}. That is this class's "
                "own row rule, asked here for the same reason the fit is "
                "reached directly: a caller bypassing validate_inputs would "
                "otherwise learn a state from rows the projection then "
                "refuses — and the pack's shared matrix reader counts a bool "
                "as 0/1, which this class does not"
            )
        algorithm = params["algorithm"]
        matrix = _design_matrix(rows, features, self.key)
        estimator = self._fitted_estimator(algorithm, params, matrix)
        components, mean = self._extracted(
            estimator, algorithm, len(features), params["n_components"]
        )
        state = {
            "schema": REDUCTION_SCHEMA,
            "algorithm": algorithm,
            "features": features,
            "components": components,
        }
        if mean is not None:
            state["mean"] = mean
        return state

    def _fitted_estimator(self, algorithm, params, matrix):
        """The catalog member, constructed and fitted — refusals name both."""
        path = _REDUCTION_PATHS[algorithm]
        named = f"algorithm {algorithm!r} ({path})"
        kwargs = dict(params.get("algorithm_params") or {})
        shadowed = self._shadowed_knob_problems(kwargs)
        if shadowed:
            raise ValueError(
                f"{self.key}: {'; '.join(shadowed)} — the direct-caller "
                "re-check, like the row rule: a caller bypassing "
                "validate_params would otherwise fit a projection "
                "``apply_state`` then computes wrongly (whiten changes the "
                "transform beyond the stored components)"
            )
        kwargs["n_components"] = params["n_components"]
        kwargs["random_state"] = params.get("seed", DEFAULT_REDUCTION_SEED)
        estimator = _construct(
            _import_object(path, self.key, subject="reduction"),
            kwargs,
            named,
            self.key,
            "algorithm_params",
        )
        try:
            estimator.fit(matrix)
        except Exception as exc:  # noqa: BLE001 - a refusal must name the node
            raise ValueError(
                f"{self.key}: {named} refused to fit {len(matrix)} row(s) of "
                f"{len(matrix[0]) if matrix else 0} feature(s): {exc}"
            ) from exc
        return estimator

    def _extracted(self, estimator, algorithm, width, n_components):
        """The fitted estimator's components and mean, as JSON state."""
        components_attr, mean_attr = _REDUCTION_ATTRIBUTES[algorithm]
        components = _reduction_rows(
            self._fitted_attribute(estimator, components_attr, algorithm)
        )
        mean = None
        if mean_attr is not None:
            mean = self._fitted_attribute(estimator, mean_attr, algorithm)
        problems = _reduction_geometry_problems(
            components,
            mean,
            width,
            n_components,
            mean_expected=mean_attr is not None,
        )
        if problems:
            raise ValueError(
                f"{self.key}: {algorithm!r} fitted a reduction this node "
                f"cannot store — {'; '.join(problems)}. Nothing was written"
            )
        return (
            [[float(value) for value in row] for row in components],
            None if mean is None else [float(value) for value in _reduction_flat(mean)],
        )

    def _fitted_attribute(self, estimator, name, algorithm):
        """One fitted attribute, or a refusal naming the node and the member."""
        value = getattr(estimator, name, None)
        if value is None:
            raise ValueError(
                f"{self.key}: {algorithm!r} exposes no {name!r} after fit — "
                "this node stores EXTRACTED components (and, for pca, a mean) "
                "rather than a pickled model, so a member without them cannot "
                "be stored. Nothing was written"
            )
        return value

    # -- the projection and its identity ----------------------------------

    def apply_state(self, state, rows, params):
        """Project every row through the stored components.

        Pure and ROW-INDEPENDENT by construction: a row's answer is a
        matrix multiply of its own coordinates against the stored
        components (minus the stored mean for ``pca``), and nothing about
        the other rows enters it. That is what makes a served row's
        projection the same whether it arrives alone or in a batch — the
        family's classic leak, structurally absent rather than merely
        screened for.

        Parameters
        ----------
        state : dict
            What :meth:`fit` learned, or what load mode restored. The
            coordinates are read in the STATE's feature order, never the
            document's: the components are axes in that space, and
            :meth:`state_problems` has already refused a document that
            restates it differently.
        rows : list
            EVERY row of the input stream, whatever split it came from.
        params : dict
            ``self.params``; unused — everything the projection needs is
            in the state.

        Returns
        -------
        list of dict
            A NEW row per input row, in order, carrying every field it
            arrived with EXCEPT the declared features, plus exactly
            ``component_<i>`` for ``i`` in ``0..k-1`` (``k`` the state's
            width) and :data:`_MODEL_ID_FIELD`. Input rows are never
            mutated.

        Raises
        ------
        ValueError
            When a row cannot supply a declared feature as a finite real
            number — which :meth:`row_problems` refuses at both doorways,
            so reaching it here means a caller went around them.
        """
        components = state["components"]
        features = state["features"]
        mean = state.get("mean")
        model_id = self.reduction_model_id(state)
        out = []
        keyed = None  # (output key, component) pairs, built on the first row
        for index, row in enumerate(rows):
            point = self._point(row, features, index)
            if mean is not None:
                point = list(map(operator.sub, point, mean))
            projected = dict(row)
            for name in features:
                projected.pop(name, None)
            if keyed is None:
                keyed = [
                    (f"{_COMPONENT_PREFIX}_{j}", component)
                    for j, component in enumerate(components)
                ]
            for key, component in keyed:
                projected[key] = math.fsum(map(operator.mul, component, point))
            projected[_MODEL_ID_FIELD] = model_id
            out.append(projected)
        return out

    def _point(self, row, features, index):
        """One row's coordinates in the STATE's feature order, or a refusal."""
        point = []
        mapping = isinstance(row, Mapping)
        for name in features:
            value = row.get(name) if mapping else None
            if type(value) is float and math.isfinite(value):
                point.append(value)  # what _reduction_number answers: float(x) is x
                continue
            number = _reduction_number(value)
            if number is None:
                raise ValueError(
                    f"{self.key}: rows[{index}] cannot be projected — "
                    f"{name!r} is {value!r}, not a finite real number. "
                    "row_problems refuses this at both doorways, so a "
                    "stream reaching here unvalidated came past them"
                )
            point.append(number)
        return point

    def reduction_model_id(self, state):
        """This projection's identity: the canonical digest of ``state``.

        Parameters
        ----------
        state : dict
            The fitted state, as :meth:`fit` returned it or a load
            restored it.

        Returns
        -------
        str
            Lowercase sha256 of the state's canonical JSON. RECOMPUTED
            every time, never read from a field the artifact carries — an
            id a file could state is an id a file could lie about.
        """
        return _canonical_digest(state)

    def state_metrics(self, state):
        """Report how wide the projection is.

        Parameters
        ----------
        state : dict
            The fitted state.

        Returns
        -------
        dict
            ``{"n_components": ...}``. No variance/reconstruction score
            appears: an internal quality number reported beside the run is
            one a search would rank reductions by, and this node
            deliberately supplies no such objective.
        """
        return {"n_components": len(state["components"])}

    def state_outputs(self, state):
        """The model id as a PORT as well as a row field.

        Parameters
        ----------
        state : dict
            The fitted state.

        Returns
        -------
        dict
            ``{_MODEL_ID_FIELD: <hash>}``. A downstream node that must
            record WHICH projection transformed its rows needs the value
            itself, and metrics cannot carry it — they are numbers a
            report summarizes.
        """
        return {_MODEL_ID_FIELD: self.reduction_model_id(state)}

    # -- what a RESTORE is held to ----------------------------------------

    def state_problems(self, state):
        """Ways a restored state is broken or misdescribed; empty when neither.

        Parameters
        ----------
        state : dict
            The restored state, as :meth:`fit` returned it.

        Returns
        -------
        list of str
            The stored shape's own problems first — it is read verbatim, so
            it is checked completely — then one problem per knob this
            document declares that the state contradicts: ``algorithm``,
            ``features``, and the projected width ``n_components``.
        """
        problems = self._state_shape_problems(state)
        if problems:
            return problems
        if state["algorithm"] != self.algorithm():
            problems.append(
                f"the restored state was fitted with algorithm "
                f"{state['algorithm']!r}, this document declares "
                f"{self.algorithm()!r}"
            )
        if state["features"] != self.features():
            problems.append(
                f"the restored state reads features {state['features']}, "
                f"this document declares {self.features()} — the components "
                "are axes in the STATE's feature order, so a restated list "
                "in any other order would project the wrong columns"
            )
        if len(state["components"]) != self.n_components():
            problems.append(
                f"the restored state has {len(state['components'])} "
                f"component(s), this document declares n_components="
                f"{self.n_components()} — the output width is the state's "
                "answer, and a document may restate it, never misdescribe it"
            )
        return problems

    def _state_shape_problems(self, state):
        """The stored state, checked completely — a load reads it verbatim."""
        if not isinstance(state, dict):
            return ["the restored state is not a mapping"]
        algorithm = state.get("algorithm")
        expected = {"schema", "algorithm", "features", "components"}
        if algorithm == "pca":
            expected.add("mean")
        if set(state) != expected:
            return [
                f"the restored state carries keys {sorted(state)}, not "
                f"exactly {sorted(expected)}"
            ]
        problems = []
        if state["schema"] != REDUCTION_SCHEMA:
            problems.append(
                f"the restored state declares schema {state['schema']!r}, "
                f"not {REDUCTION_SCHEMA!r}"
            )
        if algorithm not in _REDUCTION_ALGORITHMS:
            problems.append(
                f"the restored state names algorithm {algorithm!r}, outside "
                f"this node's catalog {list(_REDUCTION_ALGORITHMS)}"
            )
        problems += _feature_list_problems("features", state["features"])
        if problems:
            return problems
        width = len(state["features"])
        components_rows = _reduction_rows(state["components"])
        n_components = len(state["components"]) if components_rows is not None else 0
        problems += _reduction_geometry_problems(
            components_rows,
            state.get("mean"),
            width,
            n_components,
            mean_expected=algorithm == "pca",
        )
        return problems


# ---------------------------------------------------------------------------
# Registration (explicit — importing this pack registers nothing)
# ---------------------------------------------------------------------------

#: Kind name -> class, the pack's registration table. Import-path
#: references (``"dskit.pipeline.libs.sklearn:SklearnFit"``) work with
#: no registration at all.
NODE_KINDS = (
    ("sklearn-fit", SklearnFit),
    ("sklearn-predict", SklearnPredict),
    ("sklearn-select", SklearnSelect),
    ("sklearn-reduce", SklearnReduction),
    ("sklearn-segment", SklearnSegment),
)


def register(registry=None) -> None:
    """Claim the ``sklearn-*`` kind names in ``registry`` (default
    :data:`~dskit.pipeline.node.DEFAULT_NODE_KINDS`). Idempotent: a
    name already present is SKIPPED, never shadowed. Called explicitly by
    users — never at import time (the libs ``__init__`` doctrine)."""
    registry = DEFAULT_NODE_KINDS if registry is None else registry
    for name, cls in NODE_KINDS:
        if name not in registry:
            registry.register(name, cls)
