"""The listed-context panel: a parent panel plus one JSON-text column of listed strikes and wings (ADR-0335 R2).

ADR-0335 Revisions 2 and 3 route the zoo's ``wing_twcrps`` and ``decision_brier`` terms to a *declared* decision
context: per row, the listed strikes and wings in the row's standardized units, built before the outcome from
the listing only. ``CDFExperiment`` reads such a context from one flat panel column (its reader refuses nested
columns), each cell the JSON text of ``{"identity", "thresholds", "weights", "intervals"}`` that
``ChronologicalCDFStudy._decision_context_rows`` parses and binds to the row's identity. This module writes that
column. It derives a NEW panel version: every row and column of the parent unchanged, in the same order, plus
the one string column the run document names.

Nothing about strikes is decided here. The records are exactly what the child's chain-archive adapter returns
(``strike_region_scores.LISTED_SOURCES["archive"]``, the ADR-0276 ``StrikeRegionScores`` rules): strikes with a
valid quote on either side (``quotes_valid``), ``z = log(strike / spot) / reference_scale``, equal weights,
adjacent pairs not straddling zero as wings, and fewer than ``min_valid_strikes`` valid strikes giving the
adapter's empty record. An empty record is a legal row: ``TorchCDF``'s local terms leave it out of their mean
and the study's decision scores give it NaN; only a set with no eligible row at all is refused there.

Outcome blindness. The adapter sees a frame of the identity and its two inputs (spot and reference scale at
the quote date) cut from each parent batch, never the outcome columns the document lists; that projection is
checked at construction. The outcome columns are copied into the new version as opaque Arrow arrays.

Reading bounds. Every read of the parent goes through ``DateBoundedParquet`` with the quote-date and
settlement-date exclusive upper bounds in the scan; before any read, the footer statistics of both columns in
every row group must lie before their bounds, so a file holding a row at or past a bound (a row group straddling
it included) is refused without decoding. The output must hold every parent row, so a symbol outside the
pinned list is refused too. Each chain-archive file is refused the same way on its quote-date footer before
the adapter reads it. Documented gap: the adapter reads each archive file in whole batches and keeps the wanted
identities only, so listing rows quoted before the bound whose expiration lies past the settlement bound are
decoded and discarded; it has no read-call bound on the expiration column (see the module report).

Proof of identity. Every parent column is digested batch by batch (its Arrow type, then the canonical JSON of
its values, independent of batch boundaries) while it is copied, the written file is read back and digested
the same way, and every pair must agree. ``check`` repeats the read-back against the receipt, re-hashes the
parent and both frame files, and parses and binds every context cell.

Output (a fresh root, built as the ``<root>.partial`` sibling and published by one rename; a failed run
removes its partial and leaves no root)::

    <output_root>/panel/frame.parquet   the new version
    <output_root>/panel/frame.sha256    its sha256 (hex and a newline, as the parent's)
    <output_root>/receipt.json          the run: document and hash, pins, files read, counts, proof, census

Storage admission and catalog registration are the caller's job: this module never calls the storage guard or
the catalog; ``plan`` prints both commands from the document.

CLI (from ``children/index_options``)::

    python -m index_options.listed_context plan  RUN.json   # inputs, pins, bounds, reads, writes; no data access
    python -m index_options.listed_context run   RUN.json   # build and publish the new version
    python -m index_options.listed_context check RUN.json   # 0 passed, 3 a mismatch, 1 refused
"""

import datetime as dt
import hashlib
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

from dskit.onboarding import file_digest
from dskit.pipeline.base import value_hash

__all__ = ["ListedContextPanel", "main"]

#: The receipt layout version.
SCHEMA_VERSION = 1
#: The listing adapter, by its public registry name in ``strike_region_scores.LISTED_SOURCES``.
ADAPTER_SOURCE = "archive"
#: The panel columns that adapter reads by name: the record identity (in its order) and the z inputs. A document
#: must state exactly these (a runtime refusal; a test pins them to the adapter and to the zoo's study identity).
ADAPTER_IDENTITY = ("symbol", "quote_date", "expiry")
ADAPTER_INPUTS = ("spot", "reference_scale")
#: A document string starting with this marks a value not yet confirmed: plan and run refuse it.
PLACEHOLDER = "PLACEHOLDER"
#: The sibling a run builds in before its one rename.
PARTIAL_SUFFIX = ".partial"
FRAME, FRAME_SHA, RECEIPT = "panel/frame.parquet", "panel/frame.sha256", "receipt.json"
COMPRESSIONS = ("zstd", "snappy", "gzip", "none")
#: Exit codes: done, refused, and (check) a mismatch found.
OK, REFUSED, MISMATCH = 0, 1, 3
#: The modules whose sources decide the output, hashed into the receipt.
CODE_MODULES = ("index_options.listed_context", "index_options.strike_region_scores", "index_options.datafiles",
                "index_options.theta_exact_expiry", "index_options.cdf_study", "dskit.pipeline.libs.parquet",
                "dskit.pipeline.libs.predictive_cdf", "dskit.pipeline.base")
STATEMENT = ("The context column is probability-threshold metadata only: listed strikes and wings in standardized "
             "units from the listing at the quote date. It carries no prices, profit or costs, and none may be "
             "derived from it to select or evaluate a forecast (ADR-0335).")
ADMISSION = ("Storage admission (storage_guard.py run) and catalog registration (storage_catalog.py) are the "
             "caller's job; this producer called neither. Onboarding the version (localtables) before a later run "
             "reads it is also the caller's.")

_SCHEMA = {
    (): ("name", "parent", "identity", "context_inputs", "outcome_columns", "date_field", "end_field",
         "date_upper_exclusive", "end_upper_exclusive", "symbols", "listed_strikes", "archive_date_field",
         "denied_path_parts", "column", "output_root", "chunk_rows", "compression", "admission"),
    ("parent",): ("path", "sha256", "sha256_file"),
    ("symbols",): ("names", "sha256"),
    ("admission",): ("python", "catalog", "guard", "peak_ram_gib", "output_gib", "scratch_gib"),
}
_NOTES = "notes"


def _hex64(value):
    """Say whether ``value`` is 64 lowercase hex characters."""
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _iso(value):
    """Say whether ``value`` is an ISO ``YYYY-MM-DD`` date text."""
    try:
        return isinstance(value, str) and dt.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _names(value):
    """Say whether ``value`` is a list of unique non-empty strings."""
    return (isinstance(value, list) and all(isinstance(v, str) and v for v in value)
            and len(set(value)) == len(value))


def _adapter_class():
    """Return the archive listing adapter (imported here: the module itself stays import-light)."""
    from index_options.strike_region_scores import LISTED_SOURCES
    return LISTED_SOURCES[ADAPTER_SOURCE]


class _ColumnDigests:
    """One sha256 per column: its Arrow type, then each value's canonical JSON followed by a comma.

    A value's text does not depend on which batch carries it, so a column read in any batching digests the
    same; NaN, null and every float bit pattern Python's ``repr`` round-trips stay distinct.
    """

    def __init__(self, schema):
        self._hashes = {field.name: hashlib.sha256(str(field.type).encode()) for field in schema}

    def update(self, batch):
        """Digest every column of one Arrow record batch."""
        for name, column in zip(batch.schema.names, batch.columns):
            if len(column):
                text = json.dumps(column.to_pylist(), separators=(",", ":"), default=str)
                self._hashes[name].update(text[1:-1].encode() + b",")

    def hexdigests(self):
        """Return ``{column: hex digest}``."""
        return {name: digest.hexdigest() for name, digest in self._hashes.items()}


class _Census:
    """Rows per quote year, and how many carry no listed strike or strikes but no wing."""

    def __init__(self):
        self.rows, self.empty, self.no_wings = {}, {}, {}

    def add(self, years, records):
        """Count one batch: ``years`` the rows' quote years, ``records`` their contexts."""
        for year, record in zip(years, records):
            self.rows[year] = self.rows.get(year, 0) + 1
            if not record["thresholds"]:
                self.empty[year] = self.empty.get(year, 0) + 1
            elif not record["intervals"]:
                self.no_wings[year] = self.no_wings.get(year, 0) + 1

    def record(self):
        """Return the census as the receipt stores it."""
        return {"rows_by_year": dict(sorted(self.rows.items())), "empty": sum(self.empty.values()),
                "empty_by_year": dict(sorted(self.empty.items())),
                "thresholds_without_wings": sum(self.no_wings.values()),
                "thresholds_without_wings_by_year": dict(sorted(self.no_wings.items()))}


class ListedContextPanel:
    """Derive a panel version carrying one listed-context JSON column, from one run document.

    Parameters
    ----------
    document : dict
        The run document. Keys (all required, unknown ones refused; ``notes`` allowed on every object):
        ``name``; ``parent`` (``path``, ``sha256``, ``sha256_file``: the frame, its pin, the recorded hash
        file); ``identity`` and ``context_inputs`` (exactly the adapter's :data:`ADAPTER_IDENTITY` and
        :data:`ADAPTER_INPUTS`); ``outcome_columns`` (never in the context read); ``date_field``, ``end_field``,
        ``date_upper_exclusive``, ``end_upper_exclusive`` (the two clocks and their exclusive bounds);
        ``symbols`` (``names`` and the sha256 of their sorted compact JSON); ``listed_strikes`` (the adapter's
        own parameters, validated by it); ``archive_date_field`` (the archive's quote-date column, one the
        adapter reads); ``denied_path_parts`` (directory names no input may pass through); ``column``;
        ``output_root``; ``chunk_rows``; ``compression`` (one of :data:`COMPRESSIONS`); ``admission``
        (``python``, ``catalog`` and ``guard`` command prefixes, ``peak_ram_gib``, ``output_gib``,
        ``scratch_gib``: printed by :meth:`plan`, never executed).

    Raises
    ------
    ValueError
        For every schema problem, listed together.

    Examples
    --------
    Plan, build and check one version::

        producer = ListedContextPanel.from_file("configs/volatility-correction-zoo/run-listed-context-panel.json")
        producer.plan()      # what would be read and written; touches no data
        producer.run()       # the receipt
        producer.check()     # {"passed": True, "problems": [], ...}
    """

    def __init__(self, document):
        problems = self.problems(document)
        if problems:
            raise ValueError("; ".join(problems))
        self.document = document

    @classmethod
    def from_file(cls, path):
        """Return the producer of the run document at ``path``."""
        return cls(json.loads(Path(path).read_text()))

    # -- the document ------------------------------------------------------------------------------------

    @classmethod
    def problems(cls, document):
        """Return every problem of a run document (empty when it is usable)."""
        if not isinstance(document, dict):
            return ["the run document must be a JSON object"]
        problems = cls._key_problems(document)
        if problems:
            return problems
        d = document
        if not isinstance(d["name"], str) or not d["name"]:
            problems.append("name must be a non-empty string")
        problems += cls._parent_problems(d["parent"])
        if d["identity"] != list(ADAPTER_IDENTITY):
            problems.append(f"identity must be the adapter's record identity {list(ADAPTER_IDENTITY)}")
        if d["context_inputs"] != list(ADAPTER_INPUTS):
            problems.append(f"context_inputs must be the adapter's inputs {list(ADAPTER_INPUTS)}")
        if not _names(d["outcome_columns"]) or not d["outcome_columns"]:
            problems.append("outcome_columns must be a non-empty list of unique names")
        elif set(d["outcome_columns"]) & set(cls._context_columns(d)):
            problems.append("an outcome column is in the context read: "
                            f"{sorted(set(d['outcome_columns']) & set(cls._context_columns(d)))}")
        for key in ("date_field", "end_field", "archive_date_field", "column"):
            if not isinstance(d[key], str) or not d[key]:
                problems.append(f"{key} must be a non-empty string")
        if d["date_field"] != ADAPTER_IDENTITY[1]:
            problems.append(f"date_field must be the identity's quote date {ADAPTER_IDENTITY[1]!r}")
        for key in ("date_upper_exclusive", "end_upper_exclusive"):
            if not _iso(d[key]):
                problems.append(f"{key} must be an ISO date")
        problems += cls._symbol_problems(d["symbols"])
        problems += cls._adapter_problems(d)
        if not _names(d["denied_path_parts"]) or not d["denied_path_parts"]:
            problems.append("denied_path_parts must be a non-empty list of unique names")
        if not isinstance(d["output_root"], str) or not os.path.isabs(d["output_root"]):
            problems.append("output_root must be an absolute path")
        if type(d["chunk_rows"]) is not int or d["chunk_rows"] < 1:
            problems.append("chunk_rows must be an integer >= 1")
        if d["compression"] not in COMPRESSIONS:
            problems.append(f"compression must be one of {list(COMPRESSIONS)}")
        problems += cls._admission_problems(d["admission"])
        return problems

    @staticmethod
    def _key_problems(document):
        """Return the missing and unknown keys of every schema level."""
        problems = []
        for where, keys in _SCHEMA.items():
            block = document
            for key in where:
                block = block.get(key) if isinstance(block, dict) else None
            name = ".".join(where) or "the run document"
            if not isinstance(block, dict):
                if where and isinstance(document, dict) and where[0] in document:
                    problems.append(f"{name} must be an object")
                continue
            missing = sorted(set(keys) - set(block))
            unknown = sorted(set(block) - set(keys) - {_NOTES})
            if missing:
                problems.append(f"{name} lacks {missing}")
            if unknown:
                problems.append(f"{name} has unknown keys {unknown}")
        return problems

    @staticmethod
    def _parent_problems(parent):
        """Return the problems of the parent block."""
        problems = []
        for key in ("path", "sha256_file"):
            if not isinstance(parent[key], str) or not os.path.isabs(parent[key]):
                problems.append(f"parent.{key} must be an absolute path")
        if not _hex64(parent["sha256"]):
            problems.append("parent.sha256 must be 64 lowercase hex characters")
        return problems

    @staticmethod
    def _symbol_problems(symbols):
        """Return the problems of the symbol list and its hash."""
        if not _names(symbols["names"]) or not symbols["names"]:
            return ["symbols.names must be a non-empty list of unique names"]
        if not _hex64(symbols["sha256"]):
            return ["symbols.sha256 must be 64 lowercase hex characters"]
        return []

    @staticmethod
    def _adapter_problems(document):
        """Return the adapter's own problems with its parameters, and with the archive date field."""
        adapter = _adapter_class()
        params = document["listed_strikes"]
        if not isinstance(params, dict):
            return ["listed_strikes must be an object"]
        problems = adapter.problems(params)
        if params.get("source") != ADAPTER_SOURCE:
            problems.append(f"listed_strikes.source must be {ADAPTER_SOURCE!r}")
        if document["archive_date_field"] not in adapter.ARCHIVE_COLUMNS:
            problems.append(f"archive_date_field must be one of the adapter's archive columns "
                            f"{list(adapter.ARCHIVE_COLUMNS)}")
        return problems

    @staticmethod
    def _admission_problems(admission):
        """Return the problems of the printed admission block."""
        problems = []
        for key in ("catalog", "guard"):
            if not _names(admission[key]) or not admission[key]:
                problems.append(f"admission.{key} must be a non-empty list of strings")
        if not isinstance(admission["python"], str) or not admission["python"]:
            problems.append("admission.python must be a non-empty string")
        for key in ("peak_ram_gib", "output_gib", "scratch_gib"):
            value = admission[key]
            if type(value) not in (int, float) or not value >= 0:
                problems.append(f"admission.{key} must be a number >= 0")
        return problems

    @staticmethod
    def _context_columns(document):
        """Return the parent columns the context builder reads, in order."""
        return [*document["identity"], *document["context_inputs"]]

    def _placeholders(self):
        """Return the dotted keys whose string value is a named placeholder."""
        found = []

        def walk(value, where):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key != _NOTES:
                        walk(item, [*where, str(key)])
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    walk(item, [*where, str(i)])
            elif isinstance(value, str) and value.startswith(PLACEHOLDER):
                found.append(".".join(where))

        walk(self.document, [])
        return found

    def _refuse_placeholders(self):
        """Refuse a document that still holds a placeholder."""
        found = self._placeholders()
        if found:
            raise ValueError(f"the run document holds {PLACEHOLDER} values at {found}")

    def bounds(self):
        """Return the ``DateBoundedParquet`` bounds of the parent: both clocks, the tighter one if they coincide."""
        d = self.document
        bounds = {d["date_field"]: {"end_before": d["date_upper_exclusive"]},
                  d["end_field"]: {"end_before": d["end_upper_exclusive"]}}
        if d["date_field"] == d["end_field"]:
            bounds[d["date_field"]]["end_before"] = min(d["date_upper_exclusive"], d["end_upper_exclusive"])
        return bounds

    def _paths(self):
        """Return ``(output root, its partial sibling)``."""
        out = Path(self.document["output_root"])
        return out, out.with_name(out.name + PARTIAL_SUFFIX)

    # -- plan --------------------------------------------------------------------------------------------

    def plan(self):
        """Return what a run would read and write and the commands the caller runs first; touches no data.

        Returns
        -------
        dict
            The document hash, parent pin, bounds, symbol count and hash, the adapter parameters, the context
            read projection, the outcome columns, the reads and writes, and the ``catalog`` and ``guard``
            commands (``guard`` reserves the output's parent directory, which holds both the partial and the
            published root, for ``output_gib``; the partial is renamed, never copied).

        Raises
        ------
        ValueError
            When the document holds a placeholder.
        """
        self._refuse_placeholders()
        d, (out, partial) = self.document, self._paths()
        a = d["admission"]
        guard = [*a["guard"], "--write", str(out.parent), format(a["output_gib"], "g"),
                 "--peak-ram-gib", format(a["peak_ram_gib"], "g"), "--",
                 a["python"], "-m", __spec__.name if __spec__ is not None else __name__, "run", "RUN.json"]
        return {
            "document_hash": value_hash(d), "placeholders": [],
            "parent": dict(d["parent"]), "bounds": self.bounds(),
            "symbols": {"count": len(d["symbols"]["names"]), "sha256": d["symbols"]["sha256"]},
            "listed_strikes": d["listed_strikes"],
            "reads": {"parent_context_projection": self._context_columns(d),
                      "parent_copy": "every column, as opaque Arrow arrays, in chunk_rows batches",
                      "outcome_columns_never_given_to_the_adapter": d["outcome_columns"],
                      "archive": (f"one file per (symbol, quote year) present in the parent, each footer-checked "
                                  f"on {d['archive_date_field']!r} first; known only at run time")},
            "writes": {"partial": str(partial), "output_root": str(out), "frame": str(out / FRAME),
                       "frame_sha256": str(out / FRAME_SHA), "receipt": str(out / RECEIPT),
                       "column": d["column"], "compression": d["compression"]},
            "chunk_rows": d["chunk_rows"],
            "resources": {k: a[k] for k in ("peak_ram_gib", "output_gib", "scratch_gib")},
            "catalog": list(a["catalog"]), "guard": guard, "admission": ADMISSION,
        }

    # -- run: inputs -------------------------------------------------------------------------------------

    def _refuse_denied(self, path, what):
        """Refuse a path, or the file it resolves to, that passes through a denied directory name."""
        denied = set(self.document["denied_path_parts"])
        for candidate in (Path(path), Path(os.path.realpath(path))):
            hit = denied & set(candidate.parts)
            if hit:
                raise ValueError(f"{what} {candidate} passes through a denied directory {sorted(hit)}")

    def _refuse_output(self):
        """Refuse an output root that exists and is not empty, and a stale partial."""
        out, partial = self._paths()
        if os.path.lexists(partial):
            raise ValueError(f"a partial build {partial} exists: inspect and remove it by hand first")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise ValueError(f"output_root {out} exists and is not empty: a version is written once")

    def _verify_parent(self):
        """Verify the parent's recorded hash file and full bytes against the pin; return its path."""
        parent = self.document["parent"]
        self._refuse_denied(parent["path"], "parent")
        self._refuse_denied(parent["sha256_file"], "parent.sha256_file")
        recorded = Path(parent["sha256_file"]).read_text().split()
        if recorded[:1] != [parent["sha256"]]:
            raise ValueError(f"parent: the recorded sha256 {recorded[:1]} is not the pin {parent['sha256']}")
        actual = file_digest(parent["path"])
        if actual != parent["sha256"]:
            raise ValueError(f"parent: the file hashes to {actual}, not the pin {parent['sha256']}")
        return parent["path"]

    def _verify_symbols(self):
        """Return the pinned symbol names, refusing a list that does not hash to its pin."""
        names = sorted(self.document["symbols"]["names"])
        digest = hashlib.sha256(json.dumps(names, separators=(",", ":")).encode()).hexdigest()
        if digest != self.document["symbols"]["sha256"]:
            raise ValueError(f"symbols: the names hash to {digest}, not the pin {self.document['symbols']['sha256']}")
        return names

    @staticmethod
    def _footer_max(path, field, bound):
        """Return the largest footer value of ``field``, refusing a file whose footer reaches ``bound``.

        Only the Parquet footer is read: every row group must carry statistics with no nulls, and its maximum
        must lie before the bound (ISO text compares as dates do; a date32 column compares as dates).
        """
        import pyarrow.parquet as pq

        meta = pq.ParquetFile(path).metadata
        schema = meta.schema.to_arrow_schema()
        if field not in schema.names:
            raise ValueError(f"{path}: no column {field!r} for the footer check")
        index = schema.get_field_index(field)
        limit = dt.date.fromisoformat(bound)
        top = None
        for group in range(meta.num_row_groups):
            stats = meta.row_group(group).column(index).statistics
            if stats is None or not stats.has_min_max or stats.null_count != 0:
                raise ValueError(f"{path}: footer of {field!r} in row group {group} has no statistics or holds nulls")
            high = stats.max
            day = high if isinstance(high, dt.date) else dt.date.fromisoformat(str(high))
            if day >= limit:
                raise ValueError(f"{path}: the footer of {field!r} reaches {high} in row group {group}, on or "
                                 f"after the bound {bound}: refused without decoding")
            top = day if top is None or day > top else top
        return None if top is None else top.isoformat()

    def _parent_layout(self, path):
        """Check the parent's schema and footers; return ``(arrow schema, rows, row groups, footer maxima)``."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        d = self.document
        meta = pq.ParquetFile(path).metadata
        schema = pq.ParquetFile(path).schema_arrow
        if any(pa.types.is_nested(field.type) for field in schema) or len(set(schema.names)) != len(schema):
            raise ValueError("parent: the schema must be flat with unique names")
        need = [*self._context_columns(d), d["end_field"], *d["outcome_columns"]]
        missing = [name for name in need if name not in schema.names]
        if missing:
            raise ValueError(f"parent: missing columns {missing}")
        if d["column"] in schema.names:
            raise ValueError(f"parent: already has a column {d['column']!r}")
        maxima = {field: self._footer_max(path, field, limits["end_before"])
                  for field, limits in self.bounds().items()}
        return schema, meta.num_rows, meta.num_row_groups, maxima

    def _reader(self, path, columns):
        """Return the bounded reader of ``columns`` of ``path``, both clocks bounded in the scan."""
        from dskit.pipeline.libs.parquet import DateBoundedParquet
        return DateBoundedParquet(path, columns, self.bounds())

    def _batches(self, path, columns, names):
        """Yield the bounded, symbol-restricted Arrow batches of ``columns`` in file order."""
        import pyarrow.dataset as ds

        where = ds.field(self.document["identity"][0]).isin(names)
        yield from self._reader(path, columns).batches(where=where, batch_size=self.document["chunk_rows"])

    def _identities(self, path, names, rows):
        """Return the context projection of every parent row, refusing when any row is cut by the read."""
        frame = self._projection_frame(path, self._context_columns(self.document), names)
        if len(frame) != rows:
            raise ValueError(f"parent: the bounded, symbol-restricted read kept {len(frame)} of {rows} rows; a "
                             "derived version must keep every parent row")
        return frame

    def _projection_frame(self, path, columns, names):
        """Return the bounded context projection as one pandas frame (a few small columns)."""
        import pyarrow as pa

        import pyarrow.parquet as pq

        batches = list(self._batches(path, columns, names))
        fields = pq.ParquetFile(path).schema_arrow
        return pa.Table.from_batches(batches, schema=pa.schema([fields.field(c) for c in columns])).to_pandas()

    # -- run: the archive ----------------------------------------------------------------------------------

    def _adapter(self):
        """Return the listing adapter, refusing a denied archive location."""
        params = self.document["listed_strikes"]
        for key in ("archive_root", "data_root"):
            if isinstance(params.get(key), str):
                self._refuse_denied(params[key], f"listed_strikes.{key}")
        return _adapter_class()(params)

    def _prefetch(self, adapter, frame):
        """Footer-check, then let the adapter read, each (symbol, quote year) archive file exactly once.

        Returns
        -------
        list of dict
            One entry per file: ``symbol``, ``year``, ``relpath``, ``label``, ``sha256`` (the adapter's: the
            store manifest's digest, or the computed one for a legacy directory), ``footer_max`` and ``rows``
            (the parent rows it serves).
        """
        from index_options.datafiles import archive_relpath

        d = self.document
        symbol, date = d["identity"][0], d["date_field"]
        groups, files = list(frame.groupby([frame[symbol], frame[date].str[:4]], sort=True)), []
        # Every footer first: no archive row is decoded while any needed file could still be refused.
        tops = []
        for (name, year), _ in groups:
            path = adapter.tree.path(archive_relpath(name, year))
            self._refuse_denied(path, "archive file")
            tops.append(self._footer_max(path, d["archive_date_field"], d["date_upper_exclusive"]))
        for ((name, year), part), top in zip(groups, tops):
            relpath = archive_relpath(name, year)
            adapter.contexts(part.reset_index(drop=True))
            label = adapter.tree.label(relpath)
            files.append({"symbol": name, "year": year, "relpath": relpath, "label": label,
                          "sha256": adapter.sources[label], "footer_max": top, "rows": int(len(part))})
        if set(adapter.sources) != {f["label"] for f in files}:
            raise ValueError("the adapter read an archive file the producer did not footer-check")
        return files

    # -- run: the copy -----------------------------------------------------------------------------------

    def _records(self, adapter, batch):
        """Return the adapter's records for one parent batch, from its context projection alone."""
        frame = batch.select(self._context_columns(self.document)).to_pandas()
        records = adapter.contexts(frame)
        if len(records) != batch.num_rows:
            raise ValueError("the adapter returned a context count that is not the batch's row count")
        return frame[self.document["date_field"]].str[:4].tolist(), records

    def _out_schema(self, schema):
        """Return the parent schema with the context column appended (its metadata kept)."""
        import pyarrow as pa
        return schema.append(pa.field(self.document["column"], pa.string()))

    def _copy(self, path, schema, names, adapter, target):
        """Stream the parent into ``target`` with the context column; return ``(parent digests, census)``."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        d = self.document
        out_schema = self._out_schema(schema)
        digests, census = _ColumnDigests(schema), _Census()
        with pq.ParquetWriter(target, out_schema, compression=d["compression"]) as writer:
            for batch in self._batches(path, schema.names, names):
                if batch.num_rows == 0:
                    continue
                years, records = self._records(adapter, batch)
                census.add(years, records)
                digests.update(batch)
                texts = pa.array([json.dumps(r, separators=(",", ":"), allow_nan=False) for r in records],
                                 pa.string())
                writer.write_batch(pa.RecordBatch.from_arrays([*batch.columns, texts], schema=out_schema),
                                   row_group_size=d["chunk_rows"])
        return digests.hexdigests(), census.record()

    def _read_back(self, target, schema, names):
        """Return ``(column digests, rows)`` of a written frame, read through the same bounded reader."""
        digests, rows = _ColumnDigests(self._out_schema(schema)), 0
        for batch in self._batches(str(target), [*schema.names, self.document["column"]], names):
            digests.update(batch)
            rows += batch.num_rows
        return digests.hexdigests(), rows

    def _proof(self, parent_digests, written, schema, target):
        """Return the identity proof, refusing any parent column whose written copy differs."""
        import pyarrow.parquet as pq

        got = pq.ParquetFile(target).schema_arrow
        if got.names[:-1] != schema.names or any(got.field(n).type != schema.field(n).type for n in schema.names):
            raise ValueError("the written frame's parent columns are not the parent's names and types")
        changed = sorted(n for n in schema.names if written[n] != parent_digests[n])
        if changed:
            raise ValueError(f"the written frame differs from the parent in {changed}")
        return {"method": ("per column: sha256 of its Arrow type, then each value's compact JSON and a comma, in "
                           "row order; parent digests from the copied batches, output digests from a read-back"),
                "parent_columns": parent_digests, "context_column": written[self.document["column"]],
                "all_equal": True}

    @staticmethod
    def _code_hashes():
        """Return the sha256 of each module whose source decides the output."""
        return {name: file_digest(importlib.import_module(name).__file__) for name in CODE_MODULES}

    def run(self):
        """Build the new version and publish it by one rename; return the receipt.

        Returns
        -------
        dict
            The receipt, also written to ``<output_root>/receipt.json``.

        Raises
        ------
        ValueError
            For a placeholder, an existing output root or partial, a pin mismatch, a denied input, a footer at or
            past a bound, a row the bounded read would cut, or any difference between a parent column and its copy.
            Nothing is published; the partial is removed.
        """
        self._refuse_placeholders()
        self._refuse_output()
        out, partial = self._paths()
        path = self._verify_parent()
        schema, rows, groups, maxima = self._parent_layout(path)
        names = self._verify_symbols()
        adapter = self._adapter()
        identities = self._identities(path, names, rows)
        files = self._prefetch(adapter, identities)
        del identities
        partial.mkdir(parents=True)
        try:
            target = partial / FRAME
            target.parent.mkdir()
            parent_digests, census = self._copy(path, schema, names, adapter, target)
            if set(adapter.sources) != {f["label"] for f in files}:
                raise ValueError("the adapter read an archive file during the copy")
            written, count = self._read_back(target, schema, names)
            if count != rows:
                raise ValueError(f"the written frame holds {count} rows, not the parent's {rows}")
            proof = self._proof(parent_digests, written, schema, target)
            digest = file_digest(str(target))
            (partial / FRAME_SHA).write_text(digest + "\n")
            receipt = self._receipt(path, rows, schema, groups, maxima, adapter, files, target, digest, proof,
                                    census)
            (partial / RECEIPT).write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n")
            if out.exists():
                out.rmdir()  # refused above unless empty
            os.rename(partial, out)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            raise
        return receipt

    def _receipt(self, path, rows, schema, groups, maxima, adapter, files, target, digest, proof, census):
        """Return the run's receipt."""
        import pyarrow.parquet as pq

        d = self.document
        meta = pq.ParquetFile(target).metadata
        return {
            "schema_version": SCHEMA_VERSION, "name": d["name"], "document": d, "document_hash": value_hash(d),
            "parent": {"path": d["parent"]["path"], "resolved_path": os.path.realpath(path),
                       "sha256": d["parent"]["sha256"], "sha256_file": d["parent"]["sha256_file"],
                       "rows": rows, "columns": len(schema), "row_groups": groups, "footer_max": maxima},
            "bounds": self.bounds(),
            "symbols": {"count": len(d["symbols"]["names"]), "sha256": d["symbols"]["sha256"]},
            "archive": {"params": d["listed_strikes"], "store": adapter.tree.store, "files": files,
                        "file_reads": len(files)},
            "output": {"frame": FRAME, "sha256": digest, "rows": meta.num_rows, "columns": meta.num_columns,
                       "row_groups": meta.num_row_groups, "bytes": os.path.getsize(target), "column": d["column"],
                       "compression": d["compression"]},
            "identity_proof": proof, "contexts": census, "code_sha256": self._code_hashes(),
            "python": sys.version.split()[0], "statement": STATEMENT, "admission": ADMISSION,
        }

    # -- check -------------------------------------------------------------------------------------------

    def _check_cells(self, target, names):
        """Return ``(problems, census)`` from parsing every context cell and binding it to its row."""
        from dskit.pipeline.libs.predictive_cdf import DecisionRegionScores

        d = self.document
        columns = [*d["identity"], d["column"]]
        problems, census = [], _Census()
        for batch in self._batches(str(target), columns, names):
            frame = batch.to_pandas()
            records, years = [], []
            for row in frame.itertuples(index=False, name=None):
                identity, text = tuple(row[:-1]), row[-1]
                try:
                    record = json.loads(text)
                    bound = isinstance(record, dict) and tuple(record.get("identity", ())) == identity
                except (TypeError, ValueError):
                    record, bound = None, False
                if not bound:
                    problems.append(f"{d['column']}: the cell of {identity} does not parse or its identity is "
                                    "not the row's")
                    continue
                records.append(record)
                years.append(identity[d["identity"].index(d["date_field"])][:4])
            try:
                DecisionRegionScores(records)
            except (TypeError, ValueError, KeyError) as error:
                problems.append(f"{d['column']}: a record breaks the decision inventory rules: {error}")
            census.add(years, records)
        return problems, census.record()

    def check(self):
        """Re-verify a published version against its receipt.

        Returns
        -------
        dict
            ``passed`` (bool), ``problems`` (list of str) and the recomputed ``identity_proof`` (None when the
            frame could not be read back).
        """
        import pyarrow.parquet as pq

        d, (out, _) = self.document, self._paths()
        receipt = json.loads((out / RECEIPT).read_text())
        problems = []
        if receipt.get("document_hash") != value_hash(d):
            problems.append("receipt: the document hash is not this document's")
        target = out / FRAME
        digest = file_digest(str(target))
        if (out / FRAME_SHA).read_text().split()[:1] != [digest] or receipt["output"]["sha256"] != digest:
            problems.append(f"frame: sha256 {digest} is not the recorded frame.sha256 and receipt value")
        try:
            if self._verify_parent() and receipt["parent"]["sha256"] != d["parent"]["sha256"]:
                problems.append("receipt: the parent pin is not the document's")
        except (OSError, ValueError) as error:
            problems.append(f"parent: {error}")
        names = self._verify_symbols()
        parent_schema = pq.ParquetFile(target).schema_arrow
        parent_schema = parent_schema.remove(parent_schema.get_field_index(d["column"]))
        written, rows = self._read_back(target, parent_schema, names)
        expected = receipt["identity_proof"]
        changed = sorted(n for n in expected["parent_columns"] if written.get(n) != expected["parent_columns"][n])
        if changed or set(written) - {d["column"]} != set(expected["parent_columns"]):
            problems.append(f"parent columns changed or renamed: {changed}")
        if written[d["column"]] != expected["context_column"]:
            problems.append(f"{d['column']}: its content digest is not the receipt's")
        if rows != receipt["output"]["rows"] or rows != receipt["parent"]["rows"]:
            problems.append(f"frame: {rows} rows, the receipt records {receipt['output']['rows']}")
        cell_problems, census = self._check_cells(target, names)
        problems += cell_problems
        if census != receipt["contexts"]:
            problems.append(f"{d['column']}: the empty-context census is not the receipt's")
        proof = {**expected, "parent_columns": {n: written[n] for n in expected["parent_columns"] if n in written},
                 "context_column": written[d["column"]], "all_equal": not changed}
        return {"passed": not problems, "problems": problems, "identity_proof": proof}


def main(argv=None):
    """Run ``plan``, ``run`` or ``check`` on one run document.

    Parameters
    ----------
    argv : list of str, optional
        ``[verb, run document path]``; otherwise the process arguments.

    Returns
    -------
    int
        0 done (check: passed); 3 check found a mismatch; 1 a refusal or a usage error.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("plan", "run", "check"):
        print(__doc__)
        return REFUSED
    verb, path = argv
    try:
        producer = ListedContextPanel.from_file(path)
        if verb == "plan":
            print(json.dumps(producer.plan(), indent=1))
            return OK
        if verb == "run":
            receipt = producer.run()
            print(json.dumps({"published": producer.document["output_root"], "rows": receipt["output"]["rows"],
                              "contexts": receipt["contexts"]}, indent=1))
            return OK
        report = producer.check()
        print(json.dumps({"passed": report["passed"], "problems": report["problems"]}, indent=1))
        return OK if report["passed"] else MISMATCH
    except (OSError, ValueError) as error:
        print(f"refused: {error}")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
