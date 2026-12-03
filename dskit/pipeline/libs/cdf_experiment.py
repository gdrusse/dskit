"""Resumable, bounded chronological CDF experiments over provenance-pinned panels.

Library encoders only supply representations. Splits, losses, scaling and scoring
remain the predictive_cdf owners'. No provider acquisition or holdout evaluation.
"""
import copy
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import marshal
import os
import re
from pathlib import Path
import sys
import tempfile
import time
import types

from dskit.pipeline.base import value_hash
from dskit.pipeline.node import atomic_write
from dskit.pipeline.records import number_ok
from dskit.pipeline.libs.predictive_cdf import (
    AUTO_DEVICE, DEVICE_KINDS, ChronologicalCDFStudy, HorizonEmpiricalCDF, TorchCDF,
    resolve_device)

# Capture the code that is executing, before a cooperative source replacement
# can change __file__. This hashes the module code object without filesystem I/O.
_LOADED_CODE_SHA256 = hashlib.sha256(marshal.dumps(sys._getframe().f_code)).hexdigest()

__all__ = ["AtomicFitStore", "CDFExperiment", "IntegrityError"]
NODE_KINDS = ()


class IntegrityError(RuntimeError):
    """An identity, temporal boundary or persisted artifact is inconsistent."""


class AtomicFitStore:
    """Immutable directory publication with exact inventory and content hashes."""

    def __init__(self, path, identity):
        self.path = Path(path)
        self.identity = value_hash(identity)

    @staticmethod
    def file_hash(path):
        """Return the SHA-256 of a file without loading it into memory."""
        with Path(path).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def _verify_record(self, record):
        """Validate one captured manifest and the payloads it names."""
        if (not isinstance(record, dict) or set(record) != {"identity", "files"}
                or not isinstance(record["files"], dict)
                or record["identity"] != self.identity
                or not isinstance(record["identity"], str) or len(record["identity"]) != 64
                or any(c not in "0123456789abcdef" for c in record["identity"])):
            raise IntegrityError("checkpoint manifest schema/identity mismatch")
        for name, digest in record["files"].items():
            if (not isinstance(name, str) or Path(name).is_absolute()
                    or ".." in Path(name).parts or name == "complete.json"
                    or not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                raise IntegrityError("checkpoint file manifest is malformed")
        files = {str(p.relative_to(self.path)) for p in self.path.rglob("*")
                 if p.is_file() and p != self.path/"complete.json"}
        if files != set(record["files"]):
            raise IntegrityError("checkpoint file inventory mismatch")
        if any(self.file_hash(self.path/name) != digest
               for name, digest in record["files"].items()):
            raise IntegrityError("checkpoint content hash mismatch")
        return record

    def verify(self):
        """Treat every missing/malformed persisted manifest as an integrity error."""
        try:
            record = json.loads((self.path/"complete.json").read_bytes())
            return self._verify_record(record)
        except IntegrityError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise IntegrityError("unreadable checkpoint manifest/payload: "+str(self.path)) from error

    @classmethod
    def verify_pinned(cls, path, manifest_sha256):
        """Verify an artifact against an independently trusted manifest digest.

        Parameters
        ----------
        path : str or pathlib.Path
            Immutable artifact directory.
        manifest_sha256 : str
            Expected complete-manifest SHA-256 from separate trusted evidence.

        Returns
        -------
        dict
            Captured manifest whose exact inventory and payloads were verified.

        Raises
        ------
        IntegrityError
            The independent pin, captured schema, inventory or payload differs.
        """
        try:
            manifest = Path(path)/"complete.json"
            captured = manifest.read_bytes()
            if hashlib.sha256(captured).hexdigest() != manifest_sha256:
                raise IntegrityError("independent checkpoint manifest pin differs")
            record = json.loads(captured)
            store = cls(path, None)
            store.identity = record.get("identity") if isinstance(record, dict) else None
            result = store._verify_record(record)
            if cls.file_hash(manifest) != manifest_sha256:
                raise IntegrityError("checkpoint manifest changed during verification")
            return result
        except IntegrityError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise IntegrityError("unreadable independently pinned checkpoint: "+str(path)) from error

    def publish(self, files):
        """Atomically publish named byte payloads with an immutable manifest."""
        if self.path.exists():
            raise IntegrityError("refusing to overwrite an immutable artifact")
        if any(Path(k).is_absolute() or ".." in Path(k).parts or k == "complete.json"
               for k in files):
            raise IntegrityError("invalid artifact-relative path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=self.path.name+".pending-", dir=self.path.parent))
        for name, content in files.items():
            target = temp/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        record = {"identity": self.identity,
                  "files": {k: self.file_hash(temp/k) for k in sorted(files)}}
        (temp/"complete.json").write_text(json.dumps(record, sort_keys=True))
        os.rename(temp, self.path)
        return self.verify()


class _EmpiricalReferences:
    """The empirical baselines and the market recalibration that one population of fit rows supplies.

    The default population is an arm's own fit rows, so every arm fits its own references (the
    behaviour before ADR-0335 R4). Each baseline is fitted on first use, once, by the study's
    reference model; ``_FoldReferences`` is the one population a whole fold shares.

    Examples
    --------
    An arm's references, as a score shard uses them::

        references = _EmpiricalReferences(experiment, bands[0])
        baseline, fitted_horizons = references.baseline("AAA")
    """

    def __init__(self, experiment, fit):
        self.experiment, self.fit = experiment, fit
        self._fitted = {}

    def _params(self):
        """Return the study reference model's parameters on the two-column (horizon, reference) input."""
        s = self.experiment.config["study"]
        params = dict(s["models"][s["reference_model"]]["params"], horizon_index=0, reference_index=1)
        if "condition_indices" in params:
            raise ValueError("additional baseline conditions need explicit mapped columns")
        return params

    def _empirical(self, rows, x):
        """Fit the reference model on rows; return it with the horizons it fitted."""
        s = self.experiment.config["study"]
        y = (rows[s["target"]]/rows[s["reference"]]).to_numpy(dtype=float)
        return HorizonEmpiricalCDF(**self._params()).fit(x, y, None, None), x[:, 0]

    def baseline(self, group):
        """Return one group's horizon baseline and its fitted horizons."""
        key = ("baseline", group)
        if key not in self._fitted:
            s = self.experiment.config["study"]
            rows = self.fit[self.fit[s["group"]] == group]
            self._fitted[key] = self._empirical(rows, rows[[s["horizon"], s["reference"]]].to_numpy(dtype=float))
        return self._fitted[key]

    def pooled(self):
        """Return the pooled horizon baseline over every row of the population and its fitted horizons."""
        import numpy as np
        if "pooled" not in self._fitted:
            horizon = self.fit[self.experiment.config["study"]["horizon"]].to_numpy(dtype=float)
            self._fitted["pooled"] = self._empirical(self.fit, np.column_stack([horizon, np.ones(len(horizon))]))
        return self._fitted["pooled"]

    def calibration(self, spec):
        """Fit only the raw-market calibration from deterministic mature rows of the population."""
        import math
        from dskit.pipeline.libs.parquet import DateBoundedParquet
        from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod

        exp = self.experiment
        s, proxy, fit = exp.config["study"], spec["proxy"], self.fit
        columns = list(dict.fromkeys([*s["identity"], s["date"], s["end"], s["target"],
                     s["reference"], *proxy["columns"], proxy["eligible"]]))
        history = DateBoundedParquet(exp.config["panel"], columns,
            {s["date"]: {"end_before": spec["start"]},
             s["end"]: {"end_before": spec["start"]}}).read().to_pandas()
        stride = max(1, math.ceil(len(fit)/spec["calibration"]["max_rows"]))
        sampled = fit[s["identity"]].iloc[::stride].merge(history, on=s["identity"],
                                                       how="left", validate="one_to_one")
        exp.check_pairing(fit.iloc[::stride], sampled, s["identity"])
        active, curve = exp._forecast_proxy(sampled, proxy, s["reference"])
        if curve is None:
            raise IntegrityError("no mature calibration proxy rows")
        y = (sampled.loc[active, s["target"]]/sampled.loc[active, s["reference"]]).to_numpy(float)
        mapping = GridCDFMethod.calibration_map(self._pit(curve, y, spec), spec["calibration"]["knots"])
        return mapping, {"rows": int(active.sum()), "sample_stride": stride,
                         "sample_identity": value_hash(sampled[s["identity"]].values.tolist()),
                         "label_cutoff": spec["start"], "mapping": mapping.tolist(),
                         **self._calibration_receipt(spec)}

    def _pit(self, curve, y, spec):
        """Return the outcomes' PIT under the market proxy's own curve."""
        import numpy as np
        return np.clip(curve.cdf(y[:, None])[:, 0], 0., 1.)

    def _calibration_receipt(self, spec):
        """Return what the calibration receipt adds for this population (nothing for an arm's own)."""
        return {}

    def receipt(self):
        """Return what a score shard's link records of these references (nothing for an arm's own)."""
        return {}


class _FoldReferences(_EmpiricalReferences):
    """A fold's one reference population (ADR-0335 R4), shared by every arm of the fold.

    Its rows are the fold's eligible fit band with no arm filter; the recalibration reads the
    PIT of the market curve on the published grid, closed by ``grid_tail``.
    """

    def __init__(self, experiment, fit, fold):
        super().__init__(experiment, fit)
        self.fold = fold

    def identity(self):
        """Return what pins this population: its fold, eligibility role, rows and reference settings."""
        exp = self.experiment
        return {"fold": self.fold, "eligible": exp._eligible_column(), "rows": len(self.fit),
                "rows_sha256": value_hash(self.fit[exp.config["study"]["identity"]].values.tolist()),
                "baseline": self._params()}

    def _pit(self, curve, y, spec):
        """Return the PIT under the published-grid curve: ``z_grid`` closed linearly by ``grid_tail``.

        The closure is the grid owner's (``GridCDFMethod.closed_pit``), never a second definition of it.
        """
        from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod
        return GridCDFMethod.closed_pit(spec["z_grid"], curve.cdf(spec["z_grid"]), y, spec["grid_tail"])

    def _calibration_receipt(self, spec):
        return {"pit": "published_grid", "grid_tail": spec["grid_tail"], **self.receipt()}

    def receipt(self):
        return {"reference": self.identity()}


class CDFExperiment:
    """JSON-configured per-fit queue with immutable fits and paired score shards.

    Each arm declares its features, eligibility columns and history gates. A
    matched-history control is another arm with the same eligibility columns.
    An arm may also declare ``complete_columns``: a row is kept only when every
    listed column has a value (``observed_columns`` keeps a row with at least one);
    absent or empty keeps every row, and the document is hashed as written.
    The runner's worker partition is stable; a file lock prevents duplication.
    Optional prepared_cache is an absolute shared directory for content-verified,
    read-only preprocessing arrays across trial processes (ADR-0341). It never
    caches fitted models or skips source/panel/holdout validation. Declaring this
    root is not storage admission; bulk execution still needs the storage guard.

    ADR-0335 options, each absent by default (old documents keep their behaviour and hash):
    ``training.context_sources`` routes each local loss term to the study's fixed
    ``tail_intervals`` or to the declared ``study.decision_context`` column (each cell a record
    or its JSON text); ``reference_population`` (``{"eligible": <column>}``) fits every fold's
    baselines and market recalibration once, on the fold's eligible fit band with no arm filter,
    for all arms. A ``training.fixed_location`` document must state
    ``capacity.pooled.ticker_heads``.
    """

    KEYS = {"study", "panel", "panel_sha256", "output", "tickers", "arms",
            "candidates", "training", "capacity", "source_hashes", "dependencies",
            "date_upper_exclusive", "end_upper_exclusive"}
    OPTIONAL_KEYS = {"refit_full_train", "tickers_sha256", "training_telemetry", "raise_fit_errors",
                     "reference_population", "prepared_cache"}
    #: The keys of the optional ``reference_population`` block (ADR-0335 R4): the column role whose
    #: true rows form each fold's one reference population. Absent: every arm keeps its own references.
    REFERENCE_POPULATION_KEYS = {"eligible"}
    #: The loss terms that read only the row's declared (listed) decision context, never the fixed wings:
    #: the terms themselves say so (``TorchCDF.loss_sources``), so this is derived, never listed by hand.
    LISTED_TERMS = TorchCDF.listed_losses()
    ARM_KEYS = {"features", "sequence_indices", "context_indices", "observed_columns",
                "min_fit", "min_cal", "min_disjoint"}
    OPTIONAL_ARM_KEYS = {"complete_columns"}   # absent means no complete-row filter; the document is hashed as written
    CANDIDATE_KEYS = {"name", "adapters", "skip_reason"}
    OPTIONAL_POOLED_KEYS = {"ticker_heads"}   # absent means DEFAULT_TICKER_HEADS; the document is hashed as written
    DEFAULT_TICKER_HEADS = True

    def __init__(self, config):
        if (set(config)-self.OPTIONAL_KEYS != self.KEYS
                or type(config.get("refit_full_train", False)) is not bool
                or type(config.get("training_telemetry", True)) is not bool
                or type(config.get("raise_fit_errors", False)) is not bool):
            raise ValueError("invalid experiment keys")
        if "prepared_cache" in config and (not isinstance(config["prepared_cache"], str)
                or not Path(config["prepared_cache"]).is_absolute()):
            raise ValueError("prepared_cache must be an absolute directory")
        if config.get("refit_full_train") and config["training"].get("patience") is not None:
            raise ValueError("full training refit requires patience=None; select epochs in a prior fit")
        if "reference_population" in config:
            block = config["reference_population"]
            if (not isinstance(block, dict) or set(block) != self.REFERENCE_POPULATION_KEYS
                    or not isinstance(block["eligible"], str) or not block["eligible"]):
                raise ValueError("reference_population must be exactly {\"eligible\": <column>}")
        if "fixed_intervals" in config["training"]:
            raise ValueError("fixed_intervals are the study's tail_intervals, never a training key")
        if (config["training"].get("fixed_location") is True
                and "ticker_heads" not in config["capacity"].get("pooled", {})):
            raise ValueError("a fixed_location document must state capacity.pooled.ticker_heads: its "
                             "default (true) would silently train per-ticker heads")
        if "tickers_sha256" in config:
            wire = json.dumps(sorted(config["tickers"]), separators=(",", ":")).encode()
            if hashlib.sha256(wire).hexdigest() != config["tickers_sha256"]:
                raise ValueError("ticker inventory does not match tickers_sha256")
        self.config = copy.deepcopy(config)
        self.study = ChronologicalCDFStudy(config["study"])
        self.output = Path(config["output"])
        self.identity = value_hash(config)
        if not config["tickers"] or len(set(config["tickers"])) != len(config["tickers"]):
            raise ValueError("ticker inventory must be unique")
        if any(set(a) - self.OPTIONAL_ARM_KEYS != self.ARM_KEYS for a in config["arms"].values()):
            raise ValueError("invalid arm keys")
        for arm in config["arms"].values():
            complete = self._complete_columns(arm)
            if (type(complete) is not list or any(not isinstance(c, str) or not c for c in complete)
                    or len(set(complete)) != len(complete)):
                raise ValueError("invalid arm complete columns")
        candidates = config["candidates"]
        if (not candidates or any(set(a) != self.CANDIDATE_KEYS for a in candidates)
                or len({a["name"] for a in candidates}) != len(candidates)):
            raise ValueError("invalid candidate inventory")
        names = [*config["arms"], *(a["name"] for a in candidates), *config["tickers"]]
        if any(not isinstance(n, str) or not n or "/" in n or "\\" in n or n in (".", "..") or ".pending-" in n
               for n in names):
            raise ValueError("unsafe experiment identifier")
        for arm in config["arms"].values():
            if (not arm["features"] or len(set(arm["features"])) != len(arm["features"])
                    or any(type(arm[k]) is not int or arm[k] < 0
                           for k in ("min_fit", "min_cal", "min_disjoint"))
                    or arm["min_fit"] < 1 or arm["min_cal"] < 1):
                raise ValueError("invalid arm admission")
        if set(config["capacity"]) != {"pooled", "unpooled"}:
            raise ValueError("capacity must declare both regimes")
        for regime, cap in config["capacity"].items():
            keys = {"absolute", "per_row", "batch_size", "device", "head_widths"}
            if regime == "pooled":
                keys.add("head_per_row")
            optional = cap.keys() & self.OPTIONAL_POOLED_KEYS if regime == "pooled" else set()
            if (set(cap) - optional != keys
                    or any(type(cap[k]) is not bool for k in optional)
                    or any(type(cap[k]) is not int or cap[k] < 1
                    for k in ("absolute", "batch_size"))
                    or not 0 < cap["per_row"] < float("inf")
                    or not cap["head_widths"]
                    or any(type(v) is not int or v < 1 for v in cap["head_widths"])
                    or cap["device"] not in (*DEVICE_KINDS, AUTO_DEVICE)
                    or (regime == "pooled" and not 0 < cap["head_per_row"] < float("inf"))):
                raise ValueError("invalid capacity settings")
        for candidate in candidates:
            if (set(candidate["adapters"]) != {"pooled", "unpooled"}
                    or any(not v for v in candidate["adapters"].values())
                    or (candidate["skip_reason"] is not None
                        and (not isinstance(candidate["skip_reason"], str) or not candidate["skip_reason"]))):
                raise ValueError("invalid candidate adapters/skip reason")
        # Constructor validation catches unknown Torch knobs before queue execution, and with each
        # regime's own device: an unavailable explicit "mps", a deterministic MPS run and a Gaussian
        # decision_log on MPS are refused here, not skipped cell by cell. "auto" resolves on this machine
        # only for the check; every fit resolves again.
        for cap in config["capacity"].values():
            probe = TorchCDF(encoder={"kind": "mlp"}, device=cap["device"], **self._training())
            if cap["device"] == AUTO_DEVICE:
                # A machine-independent identity must not skip, for good, the cells of a machine that
                # lacks the cuBLAS workspace. An explicit "cuda" keeps what it always did: refuse per cell.
                probe.check_deterministic_environment()
        self._check_context_binding()
        baseline = config["study"]["models"][config["study"]["reference_model"]]
        if baseline["class"] != "dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF":
            raise ValueError("this experiment requires the horizon empirical reference")
        self._verify_provenance()

    def _training(self):
        """Return a copy of the training settings; ``context_sources`` gains the study's ``tail_intervals``.

        The fixed context source integrates the study's own wings, so they appear once in the document
        (ADR-0335 R2). A document without ``context_sources`` gets its training block unchanged.
        """
        params = copy.deepcopy(self.config["training"])
        sources = params.get("context_sources")
        if isinstance(sources, dict) and "fixed" in sources.values():
            params["fixed_intervals"] = copy.deepcopy(self.config["study"]["tail_intervals"])
        return params

    def _check_context_binding(self):
        """Refuse a document whose loss terms and declared decision context do not bind (ADR-0335 R2).

        With ``context_sources``: a listed term (``LISTED_TERMS``) or any term reading ``declared``
        needs ``study.decision_context``, and a declared context no term reads is refused. Without it,
        every term reads the one context, so a declared context would silently replace the fixed
        wings a fixed-source term (``tail_crps``) integrates: refused.
        """
        training, field = self.config["training"], self.config["study"].get("decision_context")
        kinds = {term["kind"] for term in training["losses"]}
        sources = training.get("context_sources")
        if sources is None:
            if field and any(TorchCDF.loss_sources(kind) == ("fixed",) for kind in kinds):
                raise ValueError("a declared decision_context would replace the tail_intervals tail_crps "
                                 "integrates: route tail_crps with training.context_sources")
            return
        reads = "declared" in sources.values()
        if (kinds & set(self.LISTED_TERMS) or reads) and not field:
            raise ValueError("loss terms reading the declared context need study.decision_context")
        if field and not reads:
            raise ValueError("study.decision_context is declared but no context_sources term reads it")

    @staticmethod
    def json_bytes(value):
        """Encode canonical-order finite JSON as UTF-8."""
        return json.dumps(value, sort_keys=True, allow_nan=False).encode()

    def _verify_provenance(self):
        c = self.config
        self._verify_source_pins(c["source_hashes"])
        for package, version in c["dependencies"].items():
            if importlib.metadata.version(package) != version:
                raise IntegrityError("dependency fingerprint changed: "+package)
        if AtomicFitStore.file_hash(c["panel"]) != c["panel_sha256"]:
            raise IntegrityError("panel hash mismatch")
        holdout = c["study"]["fold_table"]["holdout_start"]
        if c["date_upper_exclusive"] > holdout or c["end_upper_exclusive"] > holdout:
            raise IntegrityError("panel predicate crosses locked holdout")

    @staticmethod
    def _verify_source_pins(pins):
        """Bind declared source identity to this checkout and Python import owners.

        An intact archived checkout alone cannot authorize execution from a
        changed checkout. Identical relocated trees remain compatible.
        """
        if not pins:
            return
        suffix = Path(*__package__.split(".")) / Path(__file__).name
        anchors = [Path(p) for p in pins if Path(p).parts[-len(suffix.parts):] == suffix.parts]
        if len(anchors) != 1:
            raise IntegrityError("runner source must have exactly one pinned anchor")
        declared_root = anchors[0].absolute().parents[len(suffix.parts) - 1]
        executing_root = Path(__file__).resolve().parents[len(suffix.parts) - 1]
        seen = set()
        try:
            for path, sha in pins.items():
                declared = Path(path).absolute()
                relative = declared.relative_to(declared_root)
                if ".." in relative.parts or relative in seen:
                    raise IntegrityError("executing source has ambiguous relative identity")
                seen.add(relative)
                if AtomicFitStore.file_hash(declared) != sha:
                    raise IntegrityError("code/source fingerprint changed: " + path)
                executing = executing_root / relative
                if AtomicFitStore.file_hash(executing) != sha:
                    raise IntegrityError("executing source fingerprint changed: " + str(relative))
                if relative.suffix != ".py":
                    continue
                parts = list(relative.with_suffix("").parts)
                if parts[-1] == "__init__":
                    parts.pop()
                # Only importable package sources have an import owner. Standalone
                # scripts are still checked against their executing-tree bytes.
                if not parts or not (executing_root / parts[0] / "__init__.py").is_file():
                    continue
                name = ".".join(parts)
                module = sys.modules.get(name)
                if module is not None:
                    origin = getattr(module, "__file__", None)
                else:
                    spec = importlib.util.find_spec(name)
                    origin = None if spec is None else spec.origin
                if not origin or AtomicFitStore.file_hash(origin) != sha:
                    raise IntegrityError("executing source import owner changed: " + name)
        except (OSError, ValueError, ImportError, AttributeError) as error:
            raise IntegrityError("executing source cannot be verified") from error
        reader = Path("dskit/pipeline/libs/parquet.py")
        if reader not in seen:
            raise IntegrityError("source pins omit bounded reader owner")

    def load_panel(self):
        """Read only configured pre-holdout rows and validate their identities."""
        import numpy as np
        import pandas as pd
        c, s = self.config, self.config["study"]
        columns = list(dict.fromkeys([*s["identity"], s["group"], s["date"], s["end"],
            s["target"], s["reference"], s["horizon"],
            *(f for arm in c["arms"].values() for f in arm["features"]),
            *(f for arm in c["arms"].values() for f in arm["observed_columns"]),
            *(f for arm in c["arms"].values() for f in self._complete_columns(arm)),
            *self._role_columns()]))
        import pyarrow
        from dskit.pipeline.libs.parquet import DateBoundedParquet
        bounds = {s["date"]: {"end_before": c["date_upper_exclusive"]},
                  s["end"]: {"end_before": c["end_upper_exclusive"]}}
        if s["date"] == s["end"]:
            bounds[s["date"]]["end_before"] = min(
                c["date_upper_exclusive"], c["end_upper_exclusive"])
        try:
            table = DateBoundedParquet(c["panel"], columns, bounds).read()
            # Lean (ADR-0270): the Arrow table is consumed as it converts, never held beside the frame, and
            # the scan's retained buffers go back to the OS before the next phase allocates.
            frame = table.to_pandas(self_destruct=True, split_blocks=True)
            del table
            pyarrow.default_memory_pool().release_unused()
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise IntegrityError("invalid temporal predicate metadata or data") from error
        # Validate admitted data before model-specific exception handling.
        required = list(dict.fromkeys([*s["identity"], s["group"], s["date"],
                                       s["end"], s["horizon"]]))
        self.check_pairing(frame, frame, required)
        try:
            numeric = frame[[s["target"], s["reference"], s["horizon"]]].to_numpy(dtype=float)
            for key in (s["date"], s["end"]):
                pd.to_datetime(frame[key], format="%Y-%m-%d", errors="raise")
            features = list(dict.fromkeys(f for arm in c["arms"].values()
                                         for f in [*arm["features"], *arm["observed_columns"],
                                                   *self._complete_columns(arm)]))
            # One column at a time: the whole-matrix float copy was the load's largest allocation. Every
            # column is cast (no short circuit), so a non-numeric column still raises as the matrix cast did.
            has_inf = any([bool(np.isinf(frame[f].to_numpy(dtype=float)).any()) for f in features])
            if (not np.isfinite(numeric).all() or has_inf
                    or (frame[s["reference"]] <= 0).any()
                    or (frame[s["horizon"]] <= 0).any()
                    or (frame[s["end"]] < frame[s["date"]]).any()):
                raise IntegrityError("invalid panel labels, horizons, features or reference scales")
            self.study.plan.lock(frame)
        except (ValueError, TypeError, KeyError) as error:
            raise IntegrityError("invalid panel data contract") from error
        # Keep the ticker rows in identity order with ONE full copy: the order is decided on the identity
        # columns alone (the same sort_values, so the same permutation) and the frame is taken once; the
        # original integer labels travel with their rows.
        kept = np.flatnonzero(frame[s["group"]].isin(c["tickers"]).to_numpy())
        keys = frame[s["identity"]].iloc[kept].reset_index(drop=True)
        frame = frame.take(kept[keys.sort_values(s["identity"]).index.to_numpy()])
        self.check_pairing(frame, frame, s["identity"])
        return frame

    @staticmethod
    def disjoint_count(frame, date, end):
        """Count a maximal disjoint set of labeled temporal intervals."""
        last, count = "", 0
        for start, stop in frame.sort_values(end)[[date, end]].itertuples(index=False, name=None):
            if start > last:
                last, count = stop, count+1
        return count

    @staticmethod
    def check_pairing(expected, actual, identity):
        """Refuse duplicate, missing, or substituted forecast identities."""
        try:
            if not identity:
                raise IntegrityError("empty forecast identity schema")
            for frame in (expected, actual):
                values = frame[identity]
                if (values.isna().any().any()
                        or values.apply(lambda col: col.map(
                            lambda v: isinstance(v, str) and not v.strip())).any().any()):
                    raise IntegrityError("missing forecast identity component")
            left = expected[identity].sort_values(identity).reset_index(drop=True)
            right = actual[identity].sort_values(identity).reset_index(drop=True)
            if left.duplicated().any() or right.duplicated().any() or not left.equals(right):
                raise IntegrityError("forecast identity pairing mismatch")
        except (ValueError, TypeError, KeyError) as error:
            raise IntegrityError("malformed forecast identity schema") from error

    @staticmethod
    def _complete_columns(arm):
        """Return the columns an arm's rows must all have, ``[]`` when the optional key is absent."""
        return arm.get("complete_columns", [])

    def _role_columns(self):
        """Return the optional role columns a document declares: its decision context and eligibility."""
        field = self.config["study"].get("decision_context")
        return [*([field] if field else []), *([self._eligible_column()] if self._eligible_column() else [])]

    def _eligible_column(self):
        """Return the reference population's eligibility column, or None when none is declared."""
        return self.config.get("reference_population", {}).get("eligible")

    def _eligible(self, band):
        """Return the boolean eligibility of a band's rows, refusing a column that is not binary."""
        import numpy as np
        column = self._eligible_column()
        nulls = int(band[column].isna().sum())
        if nulls:
            raise IntegrityError(f"eligibility column {column!r} has {nulls} null rows: a null is dubious data "
                                 "and refuses the run, it is never read as ineligible")
        flag = band[column].to_numpy(dtype=float)
        if not np.isin(flag, (0, 1)).all():
            raise IntegrityError("reference eligibility must be binary")
        return flag == 1

    def _fold_bands(self, frame, calendar, fold):
        """Return a fold's (fit, calibration, validation) rows before any arm's column filters."""
        s = self.config["study"]
        fit, cal, val = self.study.plan.bands(frame, fold, calendar)
        if self.config.get("refit_full_train"):
            from dskit.pipeline.kinds_split import label_reaches
            window = self.study.plan.folds[fold]
            dates, ends = frame[s["date"]], frame[s["end"]]
            fit = frame[(dates >= window["train_start"]) & (dates <= window["train_end"])
                        & ~label_reaches(ends, window["val_start"])]
        return fit, cal, val

    def _reference_population(self, frame, calendar, fold):
        """Return the fold's one reference population (ADR-0335 R4), or None when none is declared.

        The fold's fit band, eligible rows only, with no arm's ``observed_columns`` or
        ``complete_columns`` filter, and no row whose label reaches the validation start.
        """
        if not self._eligible_column():
            return None
        from dskit.pipeline.kinds_split import label_reaches
        fit = self._fold_bands(frame, calendar, fold)[0]
        fit = fit[~label_reaches(fit[self.config["study"]["end"]], self.study.plan.folds[fold]["val_start"])]
        return _FoldReferences(self, fit[self._eligible(fit)], fold)

    def _bands(self, frame, calendar, fold, arm):
        s = self.config["study"]
        fit, cal, val = self._fold_bands(frame, calendar, fold)
        if arm["observed_columns"]:
            fit, cal, val = [b[b[arm["observed_columns"]].notna().any(axis=1)]
                             for b in (fit, cal, val)]
        if self._complete_columns(arm):
            fit, cal, val = [b[b[self._complete_columns(arm)].notna().all(axis=1)]
                             for b in (fit, cal, val)]
        census = None
        if self._eligible_column():
            # One reference population (ADR-0335 R4): validation rows outside it are counted and never
            # scored; a fit row outside it would fit the arm on rows its references never saw.
            keep = self._eligible(val)
            census, val = val[~keep][s["group"]].value_counts(), val[keep]
        groups, admission = [], {}
        for ticker in self.config["tickers"]:
            f, m, v = [b[b[s["group"]] == ticker] for b in (fit, cal, val)]
            disjoint = self.disjoint_count(f, s["date"], s["end"])
            eligible = (len(f) >= arm["min_fit"] and len(m) >= arm["min_cal"]
                        and disjoint >= arm["min_disjoint"])
            admission[ticker] = {"fit_n": len(f), "cal_n": len(m), "val_n": len(v),
                                 "disjoint_labels": disjoint, "eligible": eligible}
            if census is not None:
                admission[ticker]["val_ineligible_n"] = int(census.get(ticker, 0))
            if eligible:
                groups.append(ticker)
        bands = tuple(b[b[s["group"]].isin(groups)] for b in (fit, cal, val))
        if census is not None and not self._eligible(bands[0]).all():
            raise IntegrityError("an arm fit row is outside the reference population: its eligibility "
                                 "column is false")
        if groups:
            fit_end = bands[0][s["end"]].max()
            cal_end = bands[1][s["end"]].max()
            val_start = self.study.plan.folds[fold]["val_start"]
            if self.config.get("refit_full_train"):
                ordered = fit_end < val_start and cal_end < val_start
            else:
                ordered = fit_end < bands[1][s["date"]].min() and cal_end < val_start
            if not ordered:
                raise IntegrityError("chronological purge boundary violated")
        return bands, groups, admission

    def _settings(self, arm, adapter, regime, groups, nfit, hidden):
        c = self.config
        width = len(arm["features"])
        params = self._training()
        params.update(encoder={"kind": "external", "adapter": adapter,
            "sequence_indices": arm["sequence_indices"], "context_indices": arm["context_indices"]},
            hidden=[hidden], mask_constant_features=True,
            training_telemetry=c.get("training_telemetry", True))
        cap = c["capacity"][regime]
        params["max_parameters"] = min(cap["absolute"], int(nfit*cap["per_row"]))
        params["batch_size"] = min(c["capacity"][regime]["batch_size"], nfit)
        params["device"] = c["capacity"][regime]["device"]
        if regime == "pooled":
            # The appended one-hot columns stay in the arrays; feature_indices keeps them out of the
            # inputs, and head_features (one output head per ticker) is omitted for the shared head.
            params["feature_indices"] = list(range(width))
            if self._ticker_heads():
                params["head_features"] = list(range(width, width+len(groups)))
        return params

    def _ticker_heads(self):
        """Say whether the pooled regime trains one output head per ticker (the default) or one shared head."""
        return self.config["capacity"]["pooled"].get("ticker_heads", self.DEFAULT_TICKER_HEADS)

    def _choose(self, arm, candidate, regime, groups, admission):
        nfit = sum(admission[g]["fit_n"] for g in groups)
        attempts = []
        for adapter in candidate["adapters"][regime]:
            for hidden in self.config["capacity"][regime]["head_widths"]:
                params = self._settings(arm, adapter, regime, groups, nfit, hidden)
                model = TorchCDF(**params)
                count = model.parameter_count(len(arm["features"]))
                attempts.append(count)
                head = (hidden+1)*3*params["components"]
                # A ticker head is fit by that ticker's rows; the shared head by every group's rows.
                head_rows = ([admission[g]["fit_n"] for g in groups] if "head_features" in params
                             else [nfit])
                if (count <= params["max_parameters"] and (regime != "pooled"
                        or all(head <= self.config["capacity"][regime]["head_per_row"]*n
                               for n in head_rows))):
                    return params, count
        raise ValueError("no configuration meets parameter budget; counts="+str(attempts))

    def _arrays(self, bands, arm, groups, regime, medians=None, raw=None):
        from sklearn.impute import SimpleImputer
        raw, codes = _capture_arrays(bands, arm, groups, regime, self.config["study"]["group"], raw)
        return _prepare_numeric(raw, codes, len(groups), medians, SimpleImputer)

    def _prepared_arrays(self, bands, arm, groups, regime, fold=None):
        """Reuse immutable, verified preprocessing across cooperating trial processes."""
        import numpy as np

        operation = self._arrays
        root = self.config.get("prepared_cache")
        if root is None or not (isinstance(operation, types.MethodType)
                                and operation.__self__ is self
                                and operation.__func__ is _ORIGINAL_ARRAYS):
            # Private preprocessing overrides keep their original uncached path;
            # this owner cannot attest their code or their external dependencies.
            return operation(bands, arm, groups, regime)
        if not isinstance(root, str) or not Path(root).is_absolute():
            raise ValueError("prepared_cache must be an absolute directory")
        import fcntl  # Shared cache locking requires POSIX (including WSL2).
        import pandas as pd
        import sklearn
        from sklearn.impute import SimpleImputer
        c = copy.deepcopy(self.config)
        study, arm, groups = c["study"], copy.deepcopy(arm), copy.deepcopy(list(groups))
        identifiers = list(dict.fromkeys([*study["identity"], study["group"]]))
        columns = list(dict.fromkeys([*identifiers, *arm["features"]]))
        # One captured snapshot supplies both identity and construction. Training
        # medians never see calibration/validation values.
        snapshots = [b[columns].copy(deep=True) for b in bands]
        raw, codes = _capture_arrays(snapshots, arm, groups, regime, study["group"])
        identity = {
            "version": 2, "fold": fold, "panel": c["panel_sha256"], "arm": arm, "groups": list(groups), "regime": regime,
            "study": {k: study[k] for k in ("identity", "group", "date", "end", "fold_table")},
            "bounds": [c["date_upper_exclusive"], c["end_upper_exclusive"], c.get("refit_full_train", False)],
            "source_pins": c["source_hashes"], "dependencies": c["dependencies"],
            "code": {"source": AtomicFitStore.file_hash(__file__), "loaded": _LOADED_CODE_SHA256, "imputer": _imputer_fingerprint(SimpleImputer)},
            "runtime": {"numpy": np.__version__, "pandas": pd.__version__,
                        "scikit-learn": sklearn.__version__},
            "python": list(sys.version_info[:3]),
            "bands": [{"shape": list(a.shape), "dtype": a.dtype.str,
                       "features": hashlib.sha256(memoryview(a)).hexdigest(),
                       "rows": value_hash(b[identifiers].values.tolist())} for b, a in zip(snapshots, raw)],
        }
        directory = Path(root)
        key = value_hash(identity)
        directory.mkdir(parents=True, exist_ok=True)
        store = AtomicFitStore(directory/key, identity)
        shapes = [(len(b), len(arm["features"]) + (len(groups) if regime == "pooled" else 0))
                  for b in snapshots]
        with (directory/(key + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not store.path.exists():
                arrays, medians = _prepare_numeric(raw, codes, len(groups), None, SimpleImputer)
                files = {"metadata.json": _CANONICAL_JSON({"medians": medians})}
                for i, array in enumerate(arrays):
                    buffer = io.BytesIO()
                    np.save(buffer, array, allow_pickle=False)
                    files[f"array-{i}.npy"] = buffer.getvalue()
                store.publish(files)
            return _CANONICAL_READ(store, shapes, len(arm["features"]))

    @staticmethod
    def _read_prepared(store, shapes, features):
        """Verify a complete entry and return read-only mapped arrays and fresh medians."""
        import numpy as np

        try:
            record = store.verify()
            expected = {"metadata.json", *(f"array-{i}.npy" for i in range(len(shapes)))}
            if set(record["files"]) != expected:
                raise IntegrityError("prepared cache payload inventory mismatch")
            metadata = json.loads((store.path/"metadata.json").read_bytes())
            if not isinstance(metadata, dict) or set(metadata) != {"medians"}:
                raise IntegrityError("prepared cache metadata schema mismatch")
            medians = metadata["medians"]
            if (not isinstance(medians, list) or len(medians) != features
                    or not all(number_ok(v) for v in medians)):
                raise IntegrityError("prepared cache medians mismatch")
            arrays = []
            for i, shape in enumerate(shapes):
                array = np.load(store.path/f"array-{i}.npy", mmap_mode="r", allow_pickle=False)
                if array.shape != shape or array.dtype != np.dtype("float32") or not np.isfinite(array).all():
                    raise IntegrityError("prepared cache array schema mismatch")
                arrays.append(array)
            return arrays, medians
        except IntegrityError:
            raise
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise IntegrityError("unreadable prepared cache") from error

    def _fit(self, path, identity, params, bands, arm, groups, regime):
        import numpy as np
        store = AtomicFitStore(path, identity)
        s = self.config["study"]
        arrays, medians = self._prepared_arrays(bands, arm, groups, regime, identity.get("fold"))
        if path.exists():
            record = store.verify()
            metadata = json.loads((path/"metadata.json").read_text())
            if medians != metadata["medians"]:
                raise IntegrityError("training imputation changed on resume")
            # The config's device decides where a resume restores: an "auto" fit resolves again here,
            # so a checkpoint fitted on CUDA resumes on MPS or CPU; an explicit device is the same one
            # the identity already pins.
            model = TorchCDF.load_checkpoint(path/"model", device=params["device"])
            return model, arrays, record
        model = TorchCDF(**params)
        model.validate_encoder(len(arm["features"]))
        try:
            contexts = [self.study.decision_context_rows(b) for b in bands[:2]]
            model.fit_decision_context(*contexts)
        except (ValueError, TypeError, KeyError) as error:
            raise IntegrityError("invalid fitting/monitoring decision identities") from error
        y = [(b[s["target"]]/b[s["reference"]]).to_numpy() for b in bands[:2]]
        started = time.monotonic()
        model.fit(arrays[0], y[0], arrays[1], y[1])
        if (any(d["parameter_delta_l2"] <= 0 for d in model.training_diagnostics)
                or not all(model.parameters_moved)):
            raise ValueError("no learned parameter movement")
        metadata = {"medians": medians, "features": arm["features"], "groups": groups,
                    "target_normalization": s["target"]+"/"+s["reference"],
                    "elapsed_seconds": time.monotonic()-started,
                    "band_counts": [len(b) for b in bands],
                    "band_dates": [
                        ({k: [None, None] for k in (s["date"], s["end"])} if b.empty else
                         {k: [b[k].min(), b[k].max()] for k in (s["date"], s["end"])})
                        for b in bands],
                    "observed_fit_counts": bands[0][arm["features"]].notna().sum().to_dict()}
        if params["device"] == AUTO_DEVICE:
            # What "auto" resolved to is part of the receipt; a document with an explicit device keeps
            # the metadata bytes it always had.
            metadata["device"] = {"requested": AUTO_DEVICE, "resolved": model.device}
        if model.context_sources is not None:
            # Only a document routing its terms records them: every other fit keeps its metadata bytes.
            metadata.update(self._context_receipt(model, contexts, arrays[0], y[0]))
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            checkpoint = Path(temp)/"model"
            model.save_checkpoint(checkpoint)
            restored = TorchCDF.load_checkpoint(checkpoint, device=model.device)
            # Checkpoint round-trip uses only fixed fit/cal features, never evaluation rows.
            probe = np.concatenate((arrays[0][:4], arrays[1][:3]), axis=0)
            np.testing.assert_allclose(model.curve(probe).cdf([-.5, 0., .5]),
                                       restored.curve(probe).cdf([-.5, 0., .5]), rtol=1e-6, atol=1e-7)
            files = {"model/"+p.name: p.read_bytes() for p in checkpoint.iterdir()}
        files["metadata.json"] = self.json_bytes(metadata)
        record = store.publish(files)
        return model, arrays, record

    def _context_receipt(self, model, contexts, x, y):
        """Return each routed term's context source and hashes, and the fit rows' term means (ADR-0335 R2).

        ``definition_sha256`` hashes what the source is (the fixed wings, or the declared column);
        ``records_sha256`` hashes the fit and calibration records the term actually read. The
        ``loss_report`` holds each term's mean on the fit rows, so a term's share is visible.
        """
        from dskit.pipeline.libs.predictive_cdf import DecisionRegionScores
        definitions = {"fixed": {"source": "fixed", "intervals": model.fixed_intervals},
                       "declared": {"source": "declared",
                                    "decision_context": self.config["study"].get("decision_context")}}
        records = {"declared": contexts}
        if model.fixed_intervals is not None:
            records["fixed"] = [DecisionRegionScores.fixed_wing_records(
                [r["identity"] for r in rows], model.fixed_intervals) for rows in contexts]
        return {"context_sources": {kind: {"source": source,
                                           "definition_sha256": value_hash(definitions[source]),
                                           "records_sha256": value_hash(records[source])}
                                    for kind, source in model.context_sources.items()},
                "loss_report": model.loss_report(x, y, contexts[0])}

    def _score(self, root, identity, record, model, arrays, bands, groups, references=None):
        """Publish each group's paired score shard against the references (the arm's own fit rows by default)."""
        import numpy as np
        s = self.config["study"]
        checkpoint_hash = value_hash(record)
        references = references or _EmpiricalReferences(self, bands[0])
        for ticker in groups:
            path = root/"scores"/ticker
            store = AtomicFitStore(path, {"fit": identity, "checkpoint": checkpoint_hash, "ticker": ticker})
            if path.exists():
                store.verify()
                continue
            vmask = (bands[2][s["group"]] == ticker).to_numpy()
            v = bands[2].loc[vmask]
            if v.empty:
                continue
            xv = arrays[2][vmask]
            yv = (v[s["target"]]/v[s["reference"]]).to_numpy()
            baseline, fitted = references.baseline(ticker)
            conditioned, unseen_rows, unseen_distance = self._nearest_fitted_horizons(
                fitted, v[[s["horizon"], s["reference"]]].to_numpy())
            curves = {"model": model.curve(xv), "baseline": baseline.curve(conditioned)}
            scores = v[list(dict.fromkeys([*s["identity"], s["date"], s["end"], s["horizon"]]))].copy()
            for label, curve in curves.items():
                values, _ = self.study.scores(curve, yv, s["samples"], s["tail_intervals"], s["tail_points"])
                for metric in ("crps", "tail_crps"):
                    scores[label+"_"+metric] = values[metric]
                scores[label+"_weighted_crps"] = values["crps"]+s["tail_weight"]*values["tail_crps"]
            curve = curves["model"]
            for i in range(curve.weights.shape[1]):
                for name in ("weights", "means", "scales"):
                    scores[name+str(i)] = getattr(curve, name)[:,i]
            self.check_pairing(v, scores, s["identity"])
            if not np.isfinite(scores.select_dtypes(include="number")).all().all():
                raise IntegrityError("nonfinite paired scores/forecast")
            buffer = io.BytesIO()
            scores.to_parquet(buffer, index=False)
            link = {"checkpoint": checkpoint_hash, "n": len(scores),
                    "baseline_unseen_horizon_rows": unseen_rows,
                    "baseline_unseen_horizon_max_distance": unseen_distance, **references.receipt()}
            if model.device_requested == AUTO_DEVICE:
                # A shard is scored once and then skipped on every resume, so the device it was scored on
                # is written with it; a cell resumed on another machine is told apart shard by shard.
                link["device"] = model.device
            store.publish({"scores.parquet": buffer.getvalue(), "link.json": self.json_bytes(link)})

    @staticmethod
    def _shard_devices(links):
        """Return the sorted devices the score shards' ``link.json`` records name; one without is ``unknown``."""
        return sorted({link.get("device", "unknown") for link in links})

    @staticmethod
    def _nearest_fitted_horizons(fitted, queried):
        """Map each validation horizon the baseline never fitted to the nearest fitted one.

        The empirical baseline refuses a horizon absent from its fit band, so its conditioning
        input (column 0) moves to the nearest fitted horizon, a tie to the shorter; the caller's
        rows, the scores frame and the model are untouched. Returns the conditioned copy, the
        number of rows moved and the largest distance moved (0 when none).
        """
        import numpy as np
        horizons = np.unique(fitted)
        conditioned = np.array(queried, copy=True)
        column = conditioned[:, 0]
        unseen = np.isfinite(column) & ~np.isin(column, horizons)
        if not unseen.any() or not len(horizons):
            return conditioned, 0, 0.0
        distance = np.abs(column[unseen, None] - horizons[None, :])
        nearest = distance.argmin(axis=1)             # horizons ascend, so a tie takes the shorter
        column[unseen] = horizons[nearest]
        return conditioned, int(unseen.sum()), float(distance[np.arange(len(nearest)), nearest].max())

    def _resume_state(self, root, identity, groups, bands):
        """Validate all published ancestors/dependants before any fit or skip."""
        if (root/"skipped").exists() and (root/"completed").exists():
            raise IntegrityError("conflicting completed and skipped terminal states")
        score_root = root/"scores"
        published = []
        if score_root.exists():
            for path in score_root.iterdir():
                # Atomic publication may leave an unpublished temporary directory.
                if ".pending-" in path.name:
                    continue
                if not path.is_dir() or path.name not in groups:
                    raise IntegrityError("unexpected score shard")
                s = self.config["study"]
                if bands[2][bands[2][s["group"]] == path.name].empty:
                    raise IntegrityError("score shard has no evaluation rows")
                published.append(path)
        fit = root/"fit"
        if not fit.exists():
            if published or (root/"completed").exists():
                raise IntegrityError("published dependants lack their immutable fit")
            return
        record = AtomicFitStore(fit, identity).verify()
        checkpoint = value_hash(record)
        for path in published:
            AtomicFitStore(path, {"fit": identity, "checkpoint": checkpoint,
                                 "ticker": path.name}).verify()
            import numpy as np
            import pandas as pd
            s = self.config["study"]
            try:
                expected = bands[2][bands[2][s["group"]] == path.name]
                scores = pd.read_parquet(path/"scores.parquet")
                self.check_pairing(expected, scores, s["identity"])
                metrics = [label+"_"+metric for label in ("model", "baseline")
                           for metric in ("crps", "tail_crps", "weighted_crps")]
                if not np.isfinite(scores[metrics].to_numpy(dtype=float)).all():
                    raise IntegrityError("nonfinite resumed paired scores")
            except (OSError, ValueError, TypeError, KeyError) as error:
                raise IntegrityError("invalid resumed score contract") from error

    def _cell(self, root, identity, bands, groups, admission, arm, candidate, regime, references=None):
        root.mkdir(parents=True, exist_ok=True)
        self._resume_state(root, identity, groups, bands)
        skip = AtomicFitStore(root/"skipped", identity)
        if skip.path.exists():
            skip.verify()
            return "skipped"
        complete = AtomicFitStore(root/"completed", identity)
        if complete.path.exists():
            complete.verify()
            # Completed summaries never substitute for validating their artifacts.
            fit_record = AtomicFitStore(root/"fit", identity).verify()
            scoreable = [g for g in groups
                         if not bands[2][bands[2][self.config["study"]["group"]] == g].empty]
            for ticker in scoreable:
                AtomicFitStore(root/"scores"/ticker, {"fit": identity,
                    "checkpoint": value_hash(fit_record), "ticker": ticker}).verify()
            return "complete"
        try:
            if candidate["skip_reason"]:
                raise ValueError(candidate["skip_reason"])
            params, count = self._choose(arm, candidate, regime, groups, admission)
            model, arrays, record = self._fit(root/"fit", identity, params, bands, arm, groups, regime)
            self._score(root, identity, record, model, arrays, bands, groups, references)
            summary = {"parameters": count, "settings": params,
                "groups": groups, "diagnostics": model.training_diagnostics,
                "best_epochs": model.best_epochs, "total_epochs": [len(v) for v in model.losses],
                "checkpoint": value_hash(record)}
            if params["device"] == AUTO_DEVICE:
                # "settings" keeps the request as written. The receipt says where the weights were fitted
                # and every device a shard was scored on (a cell resumed elsewhere has several); a cell
                # that used more than one is flagged, never refused.
                scored = self._shard_devices(json.loads((root/"scores"/g/"link.json").read_text())
                                             for g in groups)
                summary["device"] = {"requested": AUTO_DEVICE, "fitted_on": model.fit_device,
                                     "scored_on": scored,
                                     "mixed_devices": len({model.fit_device, *scored}) > 1}
            complete.publish({"summary.json": self.json_bytes(summary)})
            return "complete"
        except IntegrityError:
            raise
        except (ValueError, RuntimeError, AssertionError, TypeError, ImportError) as error:
            # Integrity checks above raise a separate type. Library incompatibility,
            # numerical failure and epoch ceilings are visible model-specific skips,
            # unless the document says a failure is retried: then no terminal state exists.
            if self.config.get("raise_fit_errors") or self._is_mps_failure(error, regime):
                raise
            skip.publish({"reason.json": self.json_bytes({"error": type(error).__name__,
                "reason": str(error), "candidate": candidate["name"], "groups": groups})})
            return "skipped"

    def _forecast_spec(self, spec):
        """Validate the feature-only request before reading data or creating output."""
        import numpy as np
        from dskit.pipeline.libs.parquet import DateBoundedParquet

        keys = {"fold", "arm", "candidate", "start", "end_before", "output", "z_grid",
                "grid_labels", "batch_rows", "proxy", "calibration"}
        if self._eligible_column():
            # The reference recalibration reads the published grid closed by this tail (ADR-0335 R4).
            if not (number_ok(spec.get("grid_tail")) and spec["grid_tail"] > 0):
                raise ValueError("a reference_population forecast needs grid_tail, a number above zero")
            keys = keys | {"grid_tail"}
        elif "grid_tail" in spec:
            raise ValueError("grid_tail is read only with a reference_population")
        if set(spec) != keys or spec["fold"] not in self.study.plan.ids():
            raise ValueError("invalid forecast request")
        if (spec["arm"] not in self.config["arms"] or spec["candidate"] not in
                [c["name"] for c in self.config["candidates"]]):
            raise ValueError("unknown forecast arm/candidate")
        window = self.study.plan.folds[spec["fold"]]
        holdout = self.config["study"]["fold_table"]["holdout_start"]
        if (spec["start"] != window["val_start"] or spec["end_before"] > holdout
                or self.config["date_upper_exclusive"] > spec["start"]
                or self.config["end_upper_exclusive"] > spec["start"]
                or DateBoundedParquet.problems({"date": {
                    "start": spec["start"], "end_before": spec["end_before"]}})):
            raise IntegrityError("forecast bounds violate fit cutoff or holdout")
        grid = np.asarray(spec["z_grid"], float)
        if (grid.ndim != 1 or len(grid) < 2 or not np.isfinite(grid).all()
                or (np.diff(grid) <= 0).any() or len(spec["grid_labels"]) != len(grid)
                or len(set(spec["grid_labels"])) != len(grid)
                or not all(isinstance(v, str) and v for v in spec["grid_labels"])
                or type(spec["batch_rows"]) is not int or spec["batch_rows"] < 1):
            raise ValueError("invalid forecast grid/batch")
        proxy, cal = spec["proxy"], spec["calibration"]
        if (set(proxy) != {"columns", "probabilities", "eligible", "units", "tail_width"}
                or proxy["units"] not in ("z", "log_return")
                or len(proxy["columns"]) != len(proxy["probabilities"])
                or len(set(proxy["columns"])) != len(proxy["columns"])
                or set(cal) != {"max_rows", "knots"}
                or any(type(cal[k]) is not int or cal[k] < 2 for k in cal)):
            raise ValueError("invalid forecast proxy/calibration")
        s = self.config["study"]
        arm = self.config["arms"][spec["arm"]]
        columns = list(dict.fromkeys([*s["identity"], s["date"], s["end"], s["group"],
            s["reference"], s["horizon"], *arm["features"], *arm["observed_columns"],
            *self._complete_columns(arm),
            *proxy["columns"], proxy["eligible"]]))
        if s["target"] in columns:
            raise IntegrityError("forecast feature projection contains the outcome")
        return columns

    def _forecast_fit(self, spec):
        """Restore exactly the completed pooled fit identified by the historical bands.

        Returns its fit rows, groups, metadata, root and record, and the references it is forecast
        against: the fold's one reference population when declared, else the arm's own fit rows.
        """
        frame = self.load_panel()
        arm = self.config["arms"][spec["arm"]]
        calendar = self.study.plan.calendar(frame)
        bands, groups, _ = self._bands(frame, calendar, spec["fold"], arm)
        if not groups or not bands[2].empty:
            raise IntegrityError("forecast restoration needs admitted fit-only history")
        keys = self.config["study"]["identity"]
        identity = {"experiment": self.identity, "regime": "pooled", "arm": spec["arm"],
                    "model": spec["candidate"], "fold": spec["fold"], "groups": groups,
                    "band_identities": [value_hash(b[keys].values.tolist()) for b in bands]}
        root = self.output/"pooled"/spec["arm"]/spec["candidate"]/str(spec["fold"])/"pooled"
        record = AtomicFitStore(root/"fit", identity).verify()
        AtomicFitStore(root/"completed", identity).verify()
        summary = json.loads((root/"completed/summary.json").read_text())
        metadata = json.loads((root/"fit/metadata.json").read_text())
        if (summary["checkpoint"] != value_hash(record) or metadata["features"] != arm["features"]
                or metadata["groups"] != groups):
            raise IntegrityError("forecast fit metadata/identity mismatch")
        references = (self._reference_population(frame, calendar, spec["fold"])
                      or _EmpiricalReferences(self, bands[0]))
        return bands[0], groups, metadata, root, record, references

    @staticmethod
    def _forecast_proxy(frame, proxy, reference):
        """Return raw eligible proxy rows and their outcome-free curve."""
        import numpy as np
        from dskit.pipeline.libs.predictive_cdf import OptionImpliedTransportCDF

        flag = frame[proxy["eligible"]].to_numpy(float)
        if not np.isin(flag, (0, 1)).all():
            raise IntegrityError("forecast proxy eligibility must be binary")
        active = flag == 1
        q = frame.loc[active, proxy["columns"]].to_numpy(float)
        if proxy["units"] == "log_return":
            q = q / frame.loc[active, reference].to_numpy(float)[:, None]
        n = len(proxy["columns"])
        owner = OptionImpliedTransportCDF(list(range(n)), proxy["probabilities"],
            n, [n+1], n+2, tail_width=proxy["tail_width"])
        return active, owner.proxy_curve(q) if active.any() else None

    def _forecast_components(self, target, groups, metadata, model, spec, references, mapping):
        """Query fixed neural, empirical and market states in bounded batches."""
        import numpy as np
        import pandas as pd
        from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod

        s, arm = self.config["study"], self.config["arms"][spec["arm"]]
        pooled, pooled_horizons = references.pooled()
        parts = []
        for start in range(0, len(target), spec["batch_rows"]):
            rows = target.iloc[start:start+spec["batch_rows"]]
            arrays, _ = self._arrays((rows,), arm, groups, "pooled", metadata["medians"])
            curve = model.curve(arrays[0])
            z = spec["z_grid"]
            cdfs = {"model": np.clip(curve.cdf(z), 0., 1.)}
            x = np.column_stack([rows[s["horizon"]].to_numpy(float), np.ones(len(rows))])
            conditioned, _, _ = self._nearest_fitted_horizons(pooled_horizons, x)
            cdfs["pooled"] = pooled.curve(conditioned).cdf(z)
            cdfs["baseline"] = np.full_like(cdfs["model"], np.nan)
            for group in rows[s["group"]].unique():
                select = (rows[s["group"]] == group).to_numpy()
                baseline, horizons = references.baseline(group)
                x = rows.loc[select, [s["horizon"], s["reference"]]].to_numpy(float)
                conditioned, _, _ = self._nearest_fitted_horizons(horizons, x)
                cdfs["baseline"][select] = baseline.curve(conditioned).cdf(z)
            active, market = self._forecast_proxy(rows, spec["proxy"], s["reference"])
            cdfs["market"] = np.full_like(cdfs["model"], np.nan)
            cdfs["market_cal"] = np.full_like(cdfs["model"], np.nan)
            sd = np.full(len(rows), np.nan)
            if market is not None:
                cdfs["market"][active] = market.cdf(z)
                cdfs["market_cal"][active] = GridCDFMethod.apply_calibration_map(cdfs["market"][active], mapping)
                sd[active] = market.moments()[1]
            keep = list(dict.fromkeys([*s["identity"], s["date"], s["end"], s["group"], s["horizon"], s["reference"]]))
            out = rows[keep].reset_index(drop=True)
            values = {"market_eligible": active, "market_sd_z": sd}
            for name, cdf in cdfs.items():
                for index, label in enumerate(spec["grid_labels"]):
                    values[name+"_cdf_"+label] = cdf[:, index]
            for index in range(curve.weights.shape[1]):
                for name in ("weights", "means", "scales"):
                    values[name+str(index)] = getattr(curve, name)[:, index]
            parts.append(pd.concat([out, pd.DataFrame(values)], axis=1))
        return pd.concat(parts, ignore_index=True)

    def forecast(self, spec):
        """Cache outcome-free component forecasts from one verified historical fit.

        Parameters
        ----------
        spec : dict
            Fold/arm/candidate, calendar start and exclusive end, output directory,
            grid/labels, batch size, raw proxy declaration and mature calibration settings.
            The start equals the fold boundary; both training read bounds precede it.

        Returns
        -------
        dict
            Structural completion receipt and source/checkpoint lineage. No forecast scores.

        Raises
        ------
        IntegrityError
            A checkpoint, identity, maturity boundary, forecast input or immutable output is invalid.
        ValueError
            Request settings are unsupported. Protected inference is deliberately unsupported.
        """
        import fcntl
        import numpy as np
        from dskit.pipeline.libs.parquet import DateBoundedParquet

        columns = self._forecast_spec(spec)
        self._verify_provenance()
        _, groups, metadata, root, record, references = self._forecast_fit(spec)
        identity = {"experiment": self.identity, "request": spec, "checkpoint": value_hash(record)}
        store = AtomicFitStore(spec["output"], identity)
        store.path.parent.mkdir(parents=True, exist_ok=True)
        with (store.path.parent/(store.path.name+".lock")).open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if store.path.exists():
                store.verify()
                return json.loads((store.path/"receipt.json").read_text())
            s = self.config["study"]
            target = DateBoundedParquet(self.config["panel"], columns,
                {s["date"]: {"start": spec["start"], "end_before": spec["end_before"]}}).read().to_pandas()
            target = target[target[s["group"]].isin(groups)].sort_values(s["identity"])
            arm = self.config["arms"][spec["arm"]]
            if arm["observed_columns"]:
                target = target[target[arm["observed_columns"]].notna().any(axis=1)]
            if self._complete_columns(arm):
                target = target[target[self._complete_columns(arm)].notna().all(axis=1)]
            self.check_pairing(target, target, s["identity"])
            if (target.empty or not np.isfinite(target[[s["reference"], s["horizon"]]].to_numpy(float)).all()
                    or (target[s["reference"]] <= 0).any() or (target[s["horizon"]] <= 0).any()
                    or (target[s["end"]] < target[s["date"]]).any()):
                raise IntegrityError("invalid or empty forecast target")
            mapping, calibration = references.calibration(spec)
            model = TorchCDF.load_checkpoint(root/"fit/model")
            forecasts = self._forecast_components(target, groups, metadata, model, spec, references, mapping)
            self.check_pairing(target, forecasts, s["identity"])
            for name in ("model", "baseline", "pooled", "market", "market_cal"):
                values = forecasts[[name+"_cdf_"+label for label in spec["grid_labels"]]].to_numpy(float)
                active = forecasts["market_eligible"].to_numpy(bool) if name.startswith("market") else np.ones(len(values), bool)
                if (not np.isfinite(values[active]).all() or (values[active] < 0).any()
                        or (values[active] > 1).any() or (np.diff(values[active], axis=1) < -1e-12).any()):
                    raise IntegrityError("invalid component forecast probabilities")
            receipt = {"rows": len(forecasts), "identity": identity, "features": metadata["features"],
                       "groups": groups, "calibration": calibration, "forecast_columns": list(forecasts),
                       "forecast_identity": value_hash(forecasts[s["identity"]].values.tolist()),
                       "label_cutoff": spec["start"], "evaluation_computed": False}
            buffer = io.BytesIO()
            forecasts.to_parquet(buffer, index=False, compression="zstd")
            store.publish({"forecasts.parquet": buffer.getvalue(), "receipt.json": self.json_bytes(receipt)})
            return receipt

    def _is_mps_failure(self, error, regime):
        """Say whether an error is the MPS device's own, so that it is raised and never published as a skip.

        Only where this regime's device is, or on this machine resolves to, MPS; on cuda and cpu nothing
        here applies. On MPS these are the device's: a ``NotImplementedError`` (an op it lacks), a
        ``TypeError`` or ``RuntimeError`` naming MPS as a whole word, any case (``float64`` conversion,
        out of memory; not ``timestamps``), and a ``RuntimeError`` saying ``Invalid buffer size`` (an
        allocation it refuses). A terminal skip is permanent under a machine-independent identity, so
        it must not record what another machine would not have hit.
        """
        if not resolve_device(self.config["capacity"][regime]["device"]).startswith("mps"):
            return False
        if isinstance(error, NotImplementedError):
            return True
        if isinstance(error, (TypeError, RuntimeError)) and re.search(r"\bmps\b", str(error), re.I):
            return True
        return isinstance(error, RuntimeError) and "Invalid buffer size" in str(error)

    def _receipt(self, root):
        """Return a completed auto cell's device receipt from its summary."""
        return json.loads((root/"completed"/"summary.json").read_text())["device"]

    def run(self, regime, worker=0, workers=1, limit=None):
        """Execute one stable worker partition, verifying completed artifacts on retry."""
        import fcntl
        import torch
        if regime not in ("pooled", "unpooled") or not 0 <= worker < workers:
            raise ValueError("invalid regime/worker partition")
        torch.set_num_threads(1)
        self.output.mkdir(parents=True, exist_ok=True)
        with (self.output/"queue.lock").open("w") as queue_lock:
            fcntl.flock(queue_lock, fcntl.LOCK_EX)
            queue = AtomicFitStore(self.output/("queue-"+regime),
                                   {"experiment": self.identity, "workers": workers})
            if queue.path.exists():
                queue.verify()
            else:
                queue.publish({"partition.json": self.json_bytes({"workers": workers})})
        lock = (self.output/f"{regime}-{worker}.lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        frame = self.load_panel()
        calendar = self.study.plan.calendar(frame)
        done = 0
        auto = self.config["capacity"][regime]["device"] == AUTO_DEVICE
        devices, mixed = set(), []      # what an "auto" run's cells used, for the status file

        def devices_status():
            # Added only for "auto": an explicit document's status keeps its bytes.
            return ({"devices": sorted(devices), "mixed_devices": len(devices) > 1,
                     "mixed_cells": mixed} if auto else {})
        for fold in self.study.plan.ids():
            # One reference population per fold, shared by every arm's cells (None: each arm's own rows).
            references = self._reference_population(frame, calendar, fold)
            for arm_name, arm in self.config["arms"].items():
                bands, groups, admission = self._bands(frame, calendar, fold, arm)
                for ci, candidate in enumerate(self.config["candidates"]):
                    units = [groups] if regime == "pooled" else [[g] for g in groups]
                    for gi, unit in enumerate(units):
                        partition = ci if regime == "pooled" else self.config["tickers"].index(unit[0])
                        if partition % workers != worker:
                            continue
                        root = self.output/regime/arm_name/candidate["name"]/str(fold)/(
                            "pooled" if regime == "pooled" else unit[0])
                        if not unit:
                            continue
                        subset = tuple(b[b[self.config["study"]["group"]].isin(unit)] for b in bands)
                        keys = self.config["study"]["identity"]
                        identity = {"experiment": self.identity, "regime": regime, "arm": arm_name,
                            "model": candidate["name"], "fold": fold, "groups": unit,
                            "band_identities": [value_hash(b[keys].values.tolist()) for b in subset]}
                        status = self._cell(root, identity, subset, unit, admission, arm, candidate, regime,
                                            references)
                        done += 1
                        if auto and status == "complete":
                            receipt = self._receipt(root)
                            devices.update([receipt["fitted_on"], *receipt["scored_on"]])
                            if receipt["mixed_devices"]:
                                mixed.append(str(root))
                                print("WARNING: auto cell used more than one device: "+str(root),
                                      file=sys.stderr, flush=True)
                        atomic_write(str(self.output/f"status-{regime}-{worker}.json"),
                            self.json_bytes({"status": "running", "processed_this_run": done,
                            "last": str(root), "last_outcome": status, "updated": time.time(),
                            **devices_status()}))
                        print(json.dumps({"cell": str(root), "status": status}), flush=True)
                        if limit is not None and done >= limit:
                            return
                atomic_write(str(self.output/f"admission-{regime}-{arm_name}-{fold}-{worker}.json"),
                             self.json_bytes(admission))
        atomic_write(str(self.output/f"status-{regime}-{worker}.json"),
                     self.json_bytes({"status": "queue_exhausted", "updated": time.time(), **devices_status()}))



def _capture_arrays(bands, arm, groups, regime, group_field, raw=None):
    import numpy as np
    raw = ([np.array(b[arm["features"]], dtype=float, order="C", copy=True) for b in bands]
           if raw is None else raw)
    codes = None
    if regime == "pooled":
        lookup = {g: i for i, g in enumerate(groups)}
        codes = [np.array([lookup[g] for g in b[group_field]], dtype=int) for b in bands]
    return raw, codes


def _prepare_numeric(raw, codes, group_count, medians, imputer_class):
    import numpy as np
    if any(np.isinf(v).any() for v in raw):
        raise IntegrityError("infinite input feature")
    if medians is None:
        medians = imputer_class(strategy="median", keep_empty_features=True).fit(raw[0]).statistics_.tolist()
    arrays = [np.where(np.isnan(v), medians, v).astype("float32") for v in raw]
    if codes is not None:
        for i, code in enumerate(codes):
            onehot = np.zeros((len(code), group_count), dtype="float32")
            onehot[np.arange(len(code)), code] = 1
            arrays[i] = np.column_stack((arrays[i], onehot))
    return arrays, medians


def _imputer_fingerprint(cls):
    """Identify loaded estimator methods, including decorated implementations."""
    result = {}
    for owner in cls.__mro__:
        for name, member in vars(owner).items():
            if isinstance(member, (staticmethod, classmethod)):
                member = member.__func__
            seen = set()
            while isinstance(member, types.FunctionType) and id(member) not in seen:
                seen.add(id(member))
                key = owner.__module__ + "." + owner.__qualname__ + "." + name + ":" + str(len(seen))
                result[key] = hashlib.sha256(marshal.dumps(member.__code__)).hexdigest()
                member = getattr(member, "__wrapped__", None)
    return result


_ORIGINAL_ARRAYS = CDFExperiment._arrays
_CANONICAL_JSON = CDFExperiment.json_bytes
_CANONICAL_READ = CDFExperiment._read_prepared

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    parser.add_argument("--regime", choices=["pooled", "unpooled"], required=True)
    parser.add_argument("--worker", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    CDFExperiment(json.loads(Path(args.config).read_text())).run(
        args.regime, args.worker, args.workers, args.limit)
