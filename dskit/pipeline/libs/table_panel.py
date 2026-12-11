"""The tier-2 table-panel pack: a flat table as memory-mapped arrays, rows cut in one place (ADR-0342).

A classifier over tens of millions of event rows cannot hold one Python dict per row. The bar panel
(:mod:`dskit.pipeline.libs.array_panel`) avoids that for minute bars, but its contract is a bar
series: unique ``(group, time)`` rows, a reference, a step and horizon labels. This pack is the
sibling for a FLAT table: many rows per instant, one label, any number of integer key columns. It
is domain-neutral: nothing here names a venue, a feature or a column.

**On disk** (:class:`TablePanelBuild`): ``manifest.json`` plus ``features.npy`` (float32, C order,
one row per table row), ``label.npy`` (float64), ``time.npy`` (int64, the split instant) and
``key_<i>.npy`` (int64, one per declared key). Rows keep source order. The directory is
``<root>/<identity>``, where the identity hashes the pinned source members and every knob, so a
second run with the same declaration reuses the build; it is written beside its destination under
a file lock and renamed, so a reader never sees half a panel.

**Reading** is through the store, never a path: :class:`TablePanelBuild` is a
:class:`~dskit.pipeline.libs.parquet.ParquetStreamRows` whose members stream out of
:class:`~dskit.pipeline.libs.parquet.DateBoundedParquet` as Arrow record batches, so the declared
``read_bounds`` are applied at the scan and no row ever becomes a Python object.

**The read-side objects**: :class:`TablePanel` opens the directory read-only and memory-mapped;
:class:`TableRows` is the ONLY place train / validation / test rows are cut, so a fit and its score
cannot disagree.

Wiring is by import path: :data:`NODE_KINDS` is empty. numpy and pyarrow are imported only inside
methods.
"""

import json
import os
import shutil

from dskit.pipeline.base import value_hash
from dskit.pipeline.document import SPLIT_NAMES
from dskit.pipeline.libs.array_panel import DAY_MS, DEFAULT_CHUNK_ROWS, MANIFEST_NAME
from dskit.pipeline.libs.parquet import DateBoundedParquet, ParquetStreamRows
from dskit.pipeline.node import atomic_write, check_int_param
from dskit.pipeline.split_policy import DEFAULT_SPLIT_POLICY

__all__ = [
    "DEFAULT_MAX_CATEGORIES",
    "DEFAULT_MISSING",
    "MISSING_RULES",
    "NODE_KINDS",
    "TABLE_FORMAT",
    "TablePanel",
    "TablePanelBuild",
    "TableRows",
    "names_problem",
]

#: Wiring is by import path; this pack registers no kind.
NODE_KINDS = ()
#: The on-disk layout version, recorded in the manifest and hashed into the identity.
TABLE_FORMAT = 1
#: What a null or NaN feature or label does: refuse the build, or drop the row.
MISSING_RULES = ("refuse", "drop")
#: The missing rule when the document names none.
DEFAULT_MISSING = "refuse"
#: The most distinct values one text key may hold before the build refuses it.
DEFAULT_MAX_CATEGORIES = 100_000
#: Panel file name -> dtype name, for the three fixed arrays. Key files are ``key_<i>.npy``, int64.
_FILES = {"features": ("features.npy", "float32"), "label": ("label.npy", "float64"),
          "time": ("time.npy", "int64")}
_KEY_FILE = "key_{}.npy"
_KEY_DTYPE = "int64"
#: The split kind and policy whose rule :class:`TableRows` restates on arrays.
_SPLIT_KIND = "time"
#: The keys of a row ``sample`` declaration, all required, no other allowed.
_SAMPLE_KEYS = ("fraction", "seed")


def names_problem(name, value, allow_empty):
    """Return a problem unless ``value`` is a list of distinct non-empty strings, else None.

    Parameters
    ----------
    name : str
        The knob's name, quoted in the problem.
    value : object
        The declared value.
    allow_empty : bool
        Whether an empty list is acceptable.

    Returns
    -------
    str or None
        The problem, or None when ``value`` is well formed.
    """
    ok = (isinstance(value, (list, tuple)) and all(isinstance(v, str) and v for v in value)
          and len(set(value)) == len(value) and (allow_empty or value))
    return None if ok else f"{name} must be a list of distinct non-empty strings, got {value!r}"


class TablePanelBuild(ParquetStreamRows):
    """Stream pinned Parquet members into one memory-mappable table panel (role ``data``).

    The sources, the snapshot pin, the member verification and the ``read_bounds`` are
    :class:`~dskit.pipeline.libs.parquet.ParquetStreamRows`'s; only what happens to a bounded
    batch differs: it is written into arrays instead of records. Every source must project every
    column this node names (by OUTPUT name).

    Parameters
    ----------
    params : dict
        ``sources`` (required): as :class:`ParquetStreamRows`, without ``where`` and
        ``iso_fields``. ``features`` (list of str, required): numeric or boolean columns, stored
        float32 in this order (an integer beyond 2**24 loses precision there). ``label`` (str, required): a numeric or boolean column, stored
        float64. ``time`` (str, required): the split instant, an integer epoch-ms column, a
        timestamp, or a calendar day named in ``dates``. ``keys`` (list of str, default ``[]``):
        integer, boolean, calendar-day or text columns stored int64; text is dictionary-coded and
        its vocabulary kept in the manifest. ``dates`` (list of str, default ``[]``): which of
        ``time`` and ``keys`` are calendar days (a date column or ISO ``YYYY-MM-DD`` text),
        stored as epoch ms at UTC midnight. ``missing`` (``"refuse"`` default, or ``"drop"``): a
        null or NaN feature or label refuses the build or drops the row. ``root`` (str,
        required): the directory panels are kept under. ``batch_rows`` (int ``>= 1``): rows per
        Arrow batch. ``max_categories`` (int ``>= 1``): the vocabulary limit of one text key.

    Examples
    --------
    Build a panel of two features from one pinned snapshot::

        node = TablePanelBuild("panel", {
            "sources": [{"root": ob, "source": "tbl", "stream": "files", "snapshot": pin,
                         "columns": {"d": "d", "x0": "x0", "x1": "x1", "y": "y"},
                         "read_bounds": {"d": {"end_before": "2024-01-01"}}}],
            "features": ["x0", "x1"], "label": "y", "time": "d", "dates": ["d"],
            "root": "/data/panels"})
        out = node.run(ctx, {})
        out["panel"]   # -> "/data/panels/<identity>"
    """

    role = "data"
    outputs = ("panel", "manifest")

    _PARAMS = ("sources", "features", "label", "time", "keys", "dates", "missing", "root",
               "batch_rows", "max_categories")
    _SOURCE_KEYS = ("root", "source", "stream", "snapshot", "columns", "read_bounds", "include")
    DEFAULT_KEYS = ()
    DEFAULT_DATES = ()

    @classmethod
    def validate_params(cls, params):
        """Default-deny the knobs, hold each to its type, and require every source to project them.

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
        for knob in ("label", "time", "root"):
            if not isinstance(params.get(knob), str) or not params[knob]:
                problems.append(f"{knob} is required: a non-empty string, got {params.get(knob)!r}")
        lists = (("features", params.get("features"), False),
                 ("keys", params.get("keys", list(cls.DEFAULT_KEYS)), True),
                 ("dates", params.get("dates", list(cls.DEFAULT_DATES)), True))
        bad = [p for p in (names_problem(name, value, empty) for name, value, empty in lists) if p]
        problems += bad
        if params.get("missing", DEFAULT_MISSING) not in MISSING_RULES:
            problems.append(f"missing must be one of {MISSING_RULES}, got {params.get('missing')!r}")
        check_int_param(problems, "batch_rows", params.get("batch_rows", DEFAULT_CHUNK_ROWS), ge=1)
        check_int_param(problems, "max_categories", params.get("max_categories", DEFAULT_MAX_CATEGORIES), ge=1)
        if not bad and not problems:
            problems += cls._role_problems(params)
        return problems

    @classmethod
    def _role_problems(cls, params):
        """Refuse a column given two jobs, a date outside time/keys, or a source that omits a column."""
        problems = []
        keys, dates = params.get("keys", cls.DEFAULT_KEYS), params.get("dates", cls.DEFAULT_DATES)
        named = [*params["features"], params["label"], params["time"], *keys]
        twice = sorted({name for name in named if named.count(name) > 1})
        if twice:
            problems.append(f"column(s) {twice} are named more than once across features, label, time and keys")
        stray = sorted(set(dates) - {params["time"], *keys})
        if stray:
            problems.append(f"dates names column(s) {stray} that are neither time nor a key")
        for number, source in enumerate(params["sources"]):
            absent = sorted(set(named) - set(source["columns"].values()))
            if absent:
                problems.append(f"sources[{number}].columns does not project {absent}")
        return problems

    def _names(self):
        """Return ``(features, label, time, keys, dates)`` with the defaults applied."""
        p = self.params
        return (list(p["features"]), p["label"], p["time"], list(p.get("keys", self.DEFAULT_KEYS)),
                set(p.get("dates", self.DEFAULT_DATES)))

    def _panel_identity(self, snapshots):
        """Return the panel's identity: the pinned members, each source's projection and bounds, every knob."""
        features, label, time, keys, dates = self._names()
        return value_hash({
            "format": TABLE_FORMAT,
            "sources": [{"identity": item, "columns": snap["columns"], "read_bounds": snap["read_bounds"]}
                        for item, snap in zip(self._identity(snapshots), snapshots)],
            "features": features, "label": label, "time": time, "keys": keys, "dates": sorted(dates),
            "missing": self.params.get("missing", DEFAULT_MISSING),
            "max_categories": self.params.get("max_categories", DEFAULT_MAX_CATEGORIES),
        })

    def run(self, ctx, inputs):
        """Reuse the panel this declaration already built, or build it; return its directory.

        Parameters
        ----------
        ctx : NodeContext
            The run frame (unused).
        inputs : dict
            Unused; a data node has no wired input.

        Returns
        -------
        dict
            ``panel`` (the directory) and ``manifest`` (the parsed ``manifest.json``).

        Raises
        ------
        ValueError
            A source that moved since the fingerprint, a member that fails its digest, a column
            of an unsupported type, a null key or time, an inf, a missing value under
            ``"refuse"``, a text key over ``max_categories``, or no row left.
        """
        import fcntl

        pinned = getattr(self, "_pinned", None)
        snapshots = self._snapshots()
        if pinned is not None and self._identity(snapshots) != self._identity(pinned):
            raise ValueError(f"{self.key}: source snapshot changed between fingerprint and run")
        identity = self._panel_identity(snapshots)
        root = os.path.abspath(self.params["root"])
        os.makedirs(root, exist_ok=True)
        directory = os.path.join(root, identity)
        with open(directory + ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not os.path.isfile(os.path.join(directory, MANIFEST_NAME)):
                self._build(snapshots, identity, directory)
            panel = TablePanel.open(directory)
        if panel.manifest.get("identity") != identity:
            raise ValueError(f"{self.key}: panel at {directory} carries another identity")
        self.log.info("panel %s: %d row(s) x %d feature(s)", directory, len(panel.time), len(panel.columns))
        return {"panel": directory, "manifest": panel.manifest}

    def _build(self, snapshots, identity, directory):
        """Append every bounded batch to files in ``<directory>.pending``, then hash and rename into place."""
        import numpy as np

        from dskit.pipeline.workflow import path_hash

        features, _label, _time, keys, _dates = self._names()
        members = [(snap, rel, path, digest) for snap in snapshots for rel, path, digest in snap["files"]]
        for _snap, rel, path, digest in members:
            if not self._verified_bytes_ok(path, digest):
                raise ValueError(f"{self.key}: {rel!r} no longer matches manifest sha256 {digest}")
        pending = directory + ".pending"
        shutil.rmtree(pending, ignore_errors=True)
        os.makedirs(pending)
        names = {"features": _FILES["features"][0], "label": _FILES["label"][0], "time": _FILES["time"][0],
                 **{("key", key): _KEY_FILE.format(i) for i, key in enumerate(keys)}}
        files = {}
        try:
            for slot, name in names.items():
                files[slot] = _NpyAppender(np, os.path.join(pending, name), _FILES.get(slot, (None, _KEY_DTYPE))[1],
                                           len(features) if slot == "features" else None)
            tally = _BuildTally(self.params.get("max_categories", DEFAULT_MAX_CATEGORIES))
            for snap, rel, path, _digest in members:
                self._write_member(np, snap, rel, path, files, tally)
            if not tally.rows:
                raise ValueError(f"{self.key}: no row survives the bounds and the missing rule")
            for appender in files.values():
                appender.close()
            manifest = self._manifest(identity, snapshots, tally, {
                name: path_hash(os.path.join(pending, name)) for name in names.values()})
            atomic_write(os.path.join(pending, MANIFEST_NAME),
                         json.dumps(manifest, sort_keys=True, indent=1).encode("utf-8"))
            os.replace(pending, directory)
        except BaseException:
            for appender in files.values():
                appender.abandon()
            shutil.rmtree(pending, ignore_errors=True)
            raise

    def _write_member(self, np, snap, rel, path, files, tally):
        """Append one member's bounded batches to the open files, honouring the missing rule."""
        features, label, time, keys, dates = self._names()
        source_of = {out: src for src, out in snap["columns"].items()}
        reader = DateBoundedParquet(path, list(snap["columns"]), snap["read_bounds"])
        batch_rows = self.params.get("batch_rows", DEFAULT_CHUNK_ROWS)
        drop = self.params.get("missing", DEFAULT_MISSING) == "drop"
        for batch in reader.batches(batch_size=batch_rows):
            if not batch.num_rows:
                continue
            where = f"{self.key}: {rel!r}"
            block = np.empty((batch.num_rows, len(features)), dtype=np.float32)
            missing = np.zeros(batch.num_rows, dtype=bool)
            for j, name in enumerate(features):
                block[:, j], absent = _ArrowColumn(batch.column(source_of[name]), name, where).numbers(np.float32)
                missing |= absent
            target, absent = _ArrowColumn(batch.column(source_of[label]), label, where).numbers(np.float64)
            missing |= absent
            tally.read += batch.num_rows
            tally.missing += int(missing.sum())
            if missing.any() and not drop:
                raise ValueError(f"{where}: {int(missing.sum())} row(s) hold a null or NaN feature or label "
                                 "and missing='refuse'")
            keep = ~missing
            files["features"].append(block[keep])
            files["label"].append(target[keep])
            for name in (time, *keys):
                column = _ArrowColumn(batch.column(source_of[name]), name, where)
                codes = (column.days_ms() if name in dates else column.instants() if name == time
                         else column.integers(tally.vocabulary(name)))
                files["time" if name == time else ("key", name)].append(codes[keep])
            tally.rows += int(keep.sum())

    def _manifest(self, identity, snapshots, tally, shas):
        """Return the manifest dict: layout, names, vocabularies, the row census and per-file sha256."""
        features, label, time, keys, dates = self._names()
        return {
            "format": TABLE_FORMAT,
            "identity": identity,
            "n_rows": tally.rows,
            "features": features,
            "label": label,
            "time": time,
            "keys": keys,
            "dates": sorted(dates),
            "categories": {name: tally.vocabularies[name].values() for name in keys if name in tally.vocabularies
                           and tally.vocabularies[name].used},
            "missing": self.params.get("missing", DEFAULT_MISSING),
            "rows_read": tally.read,
            "rows_missing": tally.missing,
            "sources": self._identity(snapshots),
            "files": shas,
        }


class _NpyAppender:
    """One ``.npy`` file written by appending row blocks with plain writes (no mapping, any filesystem).

    The row count is unknown until the last batch, so the header is written with room for any
    count and rewritten, padded to the same length, by :meth:`close`.
    """

    #: The header reserves room for any row count below this.
    _ROOM_ROWS = 2 ** 62
    #: Bytes before the header text of a version 1.0 file: the magic string and the two-byte length.
    _PREFIX = 10

    def __init__(self, np, path, dtype, width=None):
        self._np, self.dtype, self.width, self.rows = np, np.dtype(dtype), width, 0
        self._handle = open(path, "wb")
        np.lib.format.write_array_header_1_0(self._handle, self._header(self._ROOM_ROWS))
        self._data_offset = self._handle.tell()

    def _header(self, rows):
        shape = (rows,) if self.width is None else (rows, self.width)
        return {"descr": self._np.lib.format.dtype_to_descr(self.dtype), "fortran_order": False, "shape": shape}

    def append(self, block):
        """Write one block of rows (``(n,)`` or ``(n, width)``) at the end of the file."""
        self._np.ascontiguousarray(block, dtype=self.dtype).tofile(self._handle)
        self.rows += len(block)

    def close(self):
        """Rewrite the header with the true row count and close the file."""
        text = repr(self._header(self.rows))
        room = self._data_offset - self._PREFIX
        self._handle.seek(self._PREFIX)
        self._handle.write((text + " " * (room - len(text) - 1) + "\n").encode("latin1"))
        self._handle.close()

    def abandon(self):
        """Close the file without finalising it (the build failed)."""
        self._handle.close()


class _Vocabulary:
    """One key's kind (text or number, pinned on first use) and, for text, its value -> code map."""

    def __init__(self, name, limit):
        self.name, self.limit, self.codes, self.kind = name, limit, {}, None

    @property
    def used(self):
        """Whether the key is text, so its vocabulary belongs in the manifest."""
        return self.kind == "text"

    def pin(self, kind, where):
        """Record the key's kind on first use; refuse a later batch of the other kind."""
        if self.kind not in (None, kind):
            raise ValueError(f"{where}: key {self.name!r} is {kind} here but {self.kind} in an earlier batch")
        self.kind = kind

    def encode(self, np, values):
        """Return the global codes of one batch's distinct ``values`` (a list of str), in order."""
        for value in values:
            if value not in self.codes:
                if len(self.codes) >= self.limit:
                    raise ValueError(f"text key {self.name!r} holds more than max_categories={self.limit} values")
                self.codes[value] = len(self.codes)
        return np.array([self.codes[value] for value in values], dtype=np.int64)

    def values(self):
        """Return the vocabulary as a list, position = code."""
        return list(self.codes)


class _BuildTally:
    """The running state of one build: rows written, rows read, rows missing, and each key's vocabulary."""

    def __init__(self, max_categories):
        self.rows, self.read, self.missing = 0, 0, 0
        self.max_categories, self.vocabularies = max_categories, {}

    def vocabulary(self, name):
        """Return the (lazily created) vocabulary of key ``name``."""
        if name not in self.vocabularies:
            self.vocabularies[name] = _Vocabulary(name, self.max_categories)
        return self.vocabularies[name]


class _ArrowColumn:
    """One Arrow array of a batch, turned into a numpy column without a Python object per row."""

    def __init__(self, array, name, where):
        self.array, self.name, self.where = array, name, where

    def _refuse(self, expected):
        raise ValueError(f"{self.where}: column {self.name!r} has type {self.array.type}, expected {expected}")

    def numbers(self, dtype):
        """Return ``(values, missing)``: the column as ``dtype`` and a mask of null or NaN cells.

        A boolean becomes 0/1. An infinite value (including one made by narrowing to float32)
        refuses; anything but a boolean, integer or float column refuses by type.
        """
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        kind = self.array.type
        if pa.types.is_boolean(kind):
            filled = pc.fill_null(self.array, False)
        elif pa.types.is_integer(kind) or pa.types.is_floating(kind):
            filled = pc.fill_null(self.array, 0)
        else:
            self._refuse("a boolean, integer or float column")
        missing = self.array.is_null().to_numpy(zero_copy_only=False)
        with np.errstate(over="ignore"):
            values = filled.to_numpy(zero_copy_only=False).astype(dtype)
        missing = missing | np.isnan(values)
        if np.isinf(values).any():
            raise ValueError(f"{self.where}: column {self.name!r} holds an infinite value as {np.dtype(dtype).name}")
        return values, missing

    def _no_nulls(self):
        if self.array.null_count:
            raise ValueError(f"{self.where}: key or time column {self.name!r} holds {self.array.null_count} null(s)")

    def days_ms(self):
        """Return a calendar-day column (a date, or ISO ``YYYY-MM-DD`` text) as epoch ms at UTC midnight."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        kind = self.array.type
        if not (pa.types.is_date(kind) or pa.types.is_string(kind) or pa.types.is_large_string(kind)):
            self._refuse("a date column or ISO YYYY-MM-DD text (it is listed in dates)")
        self._no_nulls()
        days = pc.cast(pc.cast(self.array, pa.date32()), pa.int32()).to_numpy(zero_copy_only=False)
        return days.astype(np.int64) * DAY_MS

    def _whole_numbers(self, np, pa, pc):
        """Return an integer or timestamp column as int64 (a timestamp as epoch ms); uint64 refuses."""
        kind = self.array.type
        if pa.types.is_uint64(kind):
            self._refuse("a column that fits int64 (uint64 can wrap)")
        if pa.types.is_timestamp(kind):
            return pc.cast(pc.cast(self.array, pa.timestamp("ms", tz=kind.tz)), pa.int64()).to_numpy(
                zero_copy_only=False)
        return self.array.to_numpy(zero_copy_only=False).astype(np.int64)

    def instants(self):
        """Return the split-instant column as int64 epoch ms: an integer or a timestamp, nothing else.

        Text or a boolean refuses: a time that is a calendar day must be listed in ``dates``, and a
        dictionary code compared with a split cut would put every row in train.
        """
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        kind = self.array.type
        if not (pa.types.is_timestamp(kind) or pa.types.is_integer(kind)):
            self._refuse("an integer epoch-ms or timestamp column (list a calendar-day time in dates)")
        self._no_nulls()
        return self._whole_numbers(np, pa, pc)

    def integers(self, vocabulary):
        """Return an integer, boolean, timestamp or text key as int64 (text through ``vocabulary``).

        The key's kind (text or number) is pinned by ``vocabulary`` on its first batch, so a member
        that stores the same key the other way refuses instead of mixing codes with raw values.
        """
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        kind = self.array.type
        text = pa.types.is_string(kind) or pa.types.is_large_string(kind)
        if not (text or pa.types.is_timestamp(kind) or pa.types.is_boolean(kind) or pa.types.is_integer(kind)):
            self._refuse("an integer, boolean, timestamp or text column (a calendar day belongs in dates)")
        self._no_nulls()
        vocabulary.pin("text" if text else "number", self.where)
        if text:
            coded = pc.dictionary_encode(self.array)
            lookup = vocabulary.encode(np, coded.dictionary.to_pylist())
            return lookup[coded.indices.to_numpy(zero_copy_only=False)]
        return self._whole_numbers(np, pa, pc)


class TablePanel:
    """A table-panel directory opened memory-mapped and read-only.

    Attributes
    ----------
    features : numpy.memmap
        float32, ``(n_rows, len(columns))``, C order.
    label, time : numpy.memmap
        float64 targets and int64 split instants, one per row.
    keys : dict
        Key name -> int64 memmap, one per row.
    columns : list of str
        Feature names, in file order.
    categories : dict
        Text key name -> its vocabulary (position = stored code).
    dates : list of str
        Which of time and the keys are epoch-ms calendar days.
    manifest : dict
        The parsed manifest.

    Examples
    --------
    Open a panel and read one key::

        panel = TablePanel.open("/data/panels/<identity>")
        panel.column("expiry")   # -> int64 memmap, epoch ms
    """

    def __init__(self, directory, manifest, arrays, keys):
        self.directory, self.manifest = directory, manifest
        self.features, self.label, self.time = arrays["features"], arrays["label"], arrays["time"]
        self.keys = keys
        self.columns = list(manifest["features"])
        self.categories = dict(manifest["categories"])
        self.dates = list(manifest["dates"])

    @classmethod
    def open(cls, directory, verify=False):
        """Open a panel directory read-only.

        Parameters
        ----------
        directory : str
            A directory written by :class:`TablePanelBuild`.
        verify : bool, optional
            Re-hash every file against the manifest first; default False.

        Returns
        -------
        TablePanel

        Raises
        ------
        ValueError
            Another format, a missing file, a failed sha256, or a shape the manifest contradicts.
        """
        import numpy as np

        from dskit.pipeline.workflow import path_hash

        directory = str(directory)
        with open(os.path.join(directory, MANIFEST_NAME), "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        if manifest.get("format") != TABLE_FORMAT:
            raise ValueError(f"panel {directory!r} has format {manifest.get('format')!r}, this pack reads {TABLE_FORMAT}")
        n, width = manifest["n_rows"], len(manifest["features"])
        names = {slot: spec[0] for slot, spec in _FILES.items()}
        names.update({("key", key): _KEY_FILE.format(i) for i, key in enumerate(manifest["keys"])})
        loaded = {}
        for slot, name in names.items():
            path = os.path.join(directory, name)
            if not os.path.isfile(path):
                raise ValueError(f"panel {directory!r} is missing {name}")
            if verify and path_hash(path) != manifest["files"][name]:
                raise ValueError(f"panel file {name} fails its sha256 in the manifest")
            array = np.load(path, mmap_mode="r")
            want = (n, width) if slot == "features" else (n,)
            dtype = _FILES[slot][1] if slot in _FILES else _KEY_DTYPE
            if array.shape != want or array.dtype != np.dtype(dtype):
                raise ValueError(f"panel file {name} is {array.dtype}{array.shape}, manifest says {dtype}{want}")
            loaded[slot] = array
        keys = {slot[1]: array for slot, array in loaded.items() if isinstance(slot, tuple)}
        return cls(directory, manifest, loaded, keys)

    def column(self, name):
        """Return the int64 array of the time column or a key, by name.

        Parameters
        ----------
        name : str
            The panel's time name or one of its keys.

        Returns
        -------
        numpy.memmap

        Raises
        ------
        ValueError
            A name that is neither.
        """
        if name == self.manifest["time"]:
            return self.time
        if name not in self.keys:
            raise ValueError(f"panel has no key {name!r}; it holds time {self.manifest['time']!r} and keys "
                             f"{sorted(self.keys)}")
        return self.keys[name]

    def feature_indices(self, names):
        """Return the panel column index of each feature name, in the order given.

        Parameters
        ----------
        names : list of str
            Feature names.

        Returns
        -------
        list of int

        Raises
        ------
        ValueError
            A name the panel does not hold.
        """
        absent = [name for name in names if name not in self.columns]
        if absent:
            raise ValueError(f"panel has no feature column(s) {absent}")
        return [self.columns.index(name) for name in names]

    def gather(self, rows, columns, chunk_rows=DEFAULT_CHUNK_ROWS):
        """Return the float32 ``(len(rows), len(columns))`` block of the given rows and feature columns.

        The file is read in windows of ``chunk_rows`` panel rows with plain sequential reads (a
        window holding no wanted row is skipped), so the only large allocation is the result and
        no page of the mapping is touched.

        Parameters
        ----------
        rows : numpy.ndarray
            Ascending global row indices.
        columns : list of int
            Panel feature column indices.
        chunk_rows : int, optional
            Panel rows read per step.

        Returns
        -------
        numpy.ndarray
            C-contiguous float32.
        """
        import numpy as np

        rows = np.asarray(rows, dtype=np.int64)
        out = np.empty((len(rows), len(columns)), dtype=np.float32)
        width = self.features.shape[1]
        whole = list(columns) == list(range(width))
        path = os.path.join(self.directory, _FILES["features"][0])
        edges = np.searchsorted(rows, np.arange(0, len(self.time) + chunk_rows, chunk_rows))
        for start, stop in zip(edges[:-1], edges[1:]):
            if start == stop:
                continue
            lo, hi = int(rows[start]), int(rows[stop - 1]) + 1
            span = np.fromfile(path, dtype=np.float32, count=(hi - lo) * width,
                               offset=self.features.offset + lo * width * self.features.itemsize).reshape(-1, width)
            block = span if hi - lo == stop - start else span[rows[start:stop] - lo]
            out[start:stop] = block if whole else block[:, columns]
        return out

    def fingerprint(self):
        """Return the panel's identity: its declared identity and every file's sha256.

        Returns
        -------
        dict
            ``{"kind", "identity", "files"}``.
        """
        return {"kind": type(self).__name__, "identity": self.manifest["identity"],
                "files": dict(self.manifest["files"])}


class TableRows:
    """The row cut of one panel under one split declaration: the only place rows are selected.

    The split of a row is the ``TimeSplitConfig`` rule applied to the panel's time column (kind
    ``time``, the default record policy; anything else refuses). With no split declaration every
    row is in every split, as the owned ``validate`` kind reads it. A ``purge`` column narrows
    TRAIN only: a row trains when its purge instant is also ``<= train_end_ms``, which under a
    walk-forward fold is strictly before the cutoff minus the embargo. A mask column narrows the
    rows :meth:`rows` returns to those where it is nonzero, and a seeded ``sample`` keeps a fixed random
    subset of the panel's rows (one draw per panel row, whatever the split).

    Parameters
    ----------
    panel : TablePanel
        The opened panel.
    splits : object or None
        ``ctx.splits``.
    purge : str, optional
        The time column or a calendar-day key (one of the panel's ``dates``) whose instant must
        also precede the train end.

    Examples
    --------
    Rows to fit on, and the masked rows to score::

        cut = TableRows(panel, ctx.splits, purge="expiry")
        fit_rows = cut.rows("train")
        val_rows = cut.rows("val", mask="scored")
    """

    def __init__(self, panel, splits, purge=None):
        self.panel, self.splits, self.purge = panel, splits, purge
        if splits is None:
            if purge is not None:
                raise ValueError("purge needs a splits declaration: there is no train end to purge against")
            return
        if getattr(splits, "kind", None) != _SPLIT_KIND or getattr(splits, "policy", None) != DEFAULT_SPLIT_POLICY:
            raise ValueError(
                f"table panels cut rows under a {_SPLIT_KIND!r} split with the {DEFAULT_SPLIT_POLICY!r} policy, got "
                f"kind {getattr(splits, 'kind', None)!r}, policy {getattr(splits, 'policy', None)!r}")
        if purge is not None:
            panel.column(purge)
            if purge != panel.manifest["time"] and purge not in panel.dates:
                raise ValueError(f"purge column {purge!r} is not an instant: name the time column or a key listed "
                                 f"in the panel's dates {panel.dates}")

    def _in_split(self, np, split):
        """Return the boolean row mask of ``split``: the ``TimeSplitConfig.split_of`` rule on arrays."""
        s, t = self.splits, np.asarray(self.panel.time)
        if s is None:
            return np.ones(len(t), dtype=bool)
        if split == "train":
            inside = t <= s.train_end_ms
            if s.train_start_ms is not None:
                inside &= t >= s.train_start_ms
            if self.purge is not None:
                inside &= np.asarray(self.panel.column(self.purge)) <= s.train_end_ms
            return inside
        after_train = t > s.train_end_ms
        if s.val_start_ms is not None:
            after_train &= t >= s.val_start_ms
        if split == "test":
            return after_train & (t > s.val_end_ms) & (t <= s.test_end_ms)
        in_val = after_train & (t <= s.val_end_ms)
        if s.cal_start_ms is None:
            return in_val if split == "val" else np.zeros(len(t), dtype=bool)
        return in_val & ((t >= s.cal_start_ms) if split == "cal" else (t < s.cal_start_ms))

    @staticmethod
    def sample_problems(sample):
        """Return the problems of a row ``sample`` declaration (empty when it is well formed).

        Parameters
        ----------
        sample : object
            ``{"fraction": f, "seed": s}``: ``f`` a real number in ``(0, 1]``, ``s`` an integer ``>= 0``
            (``numpy.random.default_rng`` refuses a negative seed); no other key.

        Returns
        -------
        list of str
        """
        if not isinstance(sample, dict) or set(sample) != set(_SAMPLE_KEYS):
            return [f"sample must be an object with exactly the keys {list(_SAMPLE_KEYS)}, got {sample!r}"]
        problems = []
        fraction, seed = sample["fraction"], sample["seed"]
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not 0.0 < fraction <= 1.0:
            problems.append(f"sample.fraction must be a number in (0, 1], got {fraction!r}")
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            problems.append(f"sample.seed must be an integer >= 0, got {seed!r}")
        return problems

    def rows(self, split, mask=None, sample=None):
        """Return the ascending global row indices of one split.

        Parameters
        ----------
        split : str
            One of the document grammar's split names.
        mask : str, optional
            A key column; only rows where it is nonzero are returned.
        sample : dict, optional
            ``{"fraction", "seed"}``: one uniform number per PANEL row is drawn from
            ``numpy.random.default_rng(seed).random(n_rows)`` and a row is kept when its number is below
            ``fraction``. The draw covers the whole panel, so whether a row is sampled does not depend on
            the split, the mask, the purge or any other row.

        Returns
        -------
        numpy.ndarray
            int64 row indices.

        Raises
        ------
        ValueError
            An unknown split name, a mask that is not a panel key, or a malformed sample.
        """
        import numpy as np

        if split not in SPLIT_NAMES:
            raise ValueError(f"split must be one of {SPLIT_NAMES}, got {split!r}")
        inside = self._in_split(np, split)
        if mask is not None:
            inside &= np.asarray(self.panel.column(mask)) != 0
        if sample is not None:
            problems = self.sample_problems(sample)
            if problems:
                raise ValueError("; ".join(problems))
            inside &= np.random.default_rng(sample["seed"]).random(len(inside)) < sample["fraction"]
        return np.flatnonzero(inside)
