"""Stage scores of the volatility-correction zoo: stored forecasts through the one scorer (ADR-0335).

Stage 0 of ``docs/plans/volatility-correction-zoo.md`` rescores forecasts that already exist, with no fit;
the same evaluator later scores the Stage 1 to 3 outputs. One JSON score document declares everything: the
forecast files and which columns hold each curve, the references, the published grid and its pinned hash,
the centre-neutral publication rule, the pinned panel the roster comes from, the scored units and regimes,
the listed-strike contexts, the metric, gate, selection and null configuration, the authority lists and the
output root. Unknown keys refuse at every level and a ``PLACEHOLDER:`` value refuses ``plan`` and ``run``.

The order of a run is the order of the ADR's refusals. (1) Authority: every input and output path is
checked against the document's allowed roots and denied fragments and patterns BEFORE any file is opened,
hashed or planned (R8c). (2) Pins: the grid block is re-read from its source file and must hash to the
document's ``value_hash`` (Minor disposition 4); the regime table must equal its pinned source; the panel's
recorded ``frame.sha256`` must equal the document's pin (a full hash of the panel is the ``verify-inputs``
verb, not every call). (3) Footers: before any forecast file is decoded, the parquet footer statistics of its
quote-date column are read and a maximum on or after the quote bound refuses the whole set (Minor
disposition 5). (4) Bounded reads: rows are decoded only through :class:`DateBoundedParquet`, with both clocks
bounded, the symbol list, the band and the fold in the read call itself; a row quoted inside the window
whose label settles past it is never decoded and is counted as ``unsettled_in_window``, the difference of
two bounded counts that project the quote date alone (Revision 3 "Stage 0 path"). (5) Roster: the pinned
panel, read the same way and never for an outcome, gives identity, settlement, sessions to expiry and
eligibility; a forecast row absent from it refuses the whole set, a disagreeing settlement or eligibility
refuses, and an ineligible validation row is counted and excluded (R4). Warm-up parts are scored apart,
labelled diagnostic, and never enter the roster, the gates or the ranking.

Curves are the owners' (R9): every curve is its thirteen published-grid values closed by the published
tail. The published candidate is :meth:`GridCDFMethod.centre_neutral` of its stored curve and the raw curve
is scored beside it as its own diagnostic table; the neutral market is the same map of the raw market and is
never read; a fixed pool is :class:`ConvexCurve` of the neutral candidate (left) and the neutral market
(right) at the document's market weight, learning nothing (R8b). The reference inventory (R3) holds a
reference in a unit only when its stored curve exists on every one of the reference source's base rows of
that unit; :class:`ComparisonRoster` freezes it with the roster, the record is written to the output and read
back to its digest BEFORE :class:`StageEvaluation` scores anything. Gates, sign gates, selection, the null
count and the leaderboard are :mod:`dskit.pipeline.libs.cdf_metrics`' alone.

Outputs are written into a fresh sibling directory and published by one rename; a failed run leaves its
``failure.json`` there and no receipt. ``check`` re-verifies a published output against its receipt.
Nothing here imports or runs the 2019 zoo's ``evaluate_zoo.py``; its hash is provenance only.
"""

import copy
import datetime
import json
import math
import os
import re
import sys
import traceback
from pathlib import Path

__all__ = ["DOCUMENT_SCHEMA", "EXIT_ERROR", "EXIT_HALTED", "EXIT_OK", "EXIT_REFUSED", "OUTPUT_FILES",
           "PLACEHOLDER", "RECEIPT_SCHEMA", "CurveBuilder", "ScoreDocument", "ZooScoreRefusal", "ZooStageScores",
           "main"]

#: The score document's schema name; a document naming another refuses.
DOCUMENT_SCHEMA = "volatility-zoo-scores/v1"
#: The receipt's schema name.
RECEIPT_SCHEMA = "volatility-zoo-scores-receipt/v1"
#: A value starting with this marks something not yet determined; ``plan`` and ``run`` refuse on it.
PLACEHOLDER = "PLACEHOLDER:"
#: Exit codes, the child's convention: ran, error, halted (stopped for the owner, a failed check), refused.
EXIT_OK, EXIT_ERROR, EXIT_HALTED, EXIT_REFUSED = 0, 1, 3, 5
#: Every file a run publishes, in the order written; the warm-up pair only when the document has warm-up parts.
OUTPUT_FILES = ("roster.json", "roster-keys.parquet", "rows.parquet", "metric-table.json", "leaderboard.csv",
                "leaderboard.json", "gates.json", "null.json", "raw-rows.parquet", "raw-metric-table.json",
                "warmup-rows.parquet", "warmup-metric-table.json", "census.json", "restatement.json",
                "receipt.json")
#: The internal frame columns handed to the scorer (wiring, not configuration).
_KEY = ("symbol", "quote_date", "expiry")
_FRAME_COLUMNS = {"identity": list(_KEY), "expiry": "expiry", "symbol": "symbol", "quote_date": "quote_date",
                  "quote_month": "quote_month", "horizon": "horizon", "outcome": "outcome"}
_STRATA = ("unit", "regime", "year", "quarter")
_STOPPED = "stopped_for_owner"
#: The dskit modules whose source hashes every receipt records.
_DSKIT_SOURCES = ("dskit.pipeline.base", "dskit.pipeline.libs.cdf_metrics", "dskit.pipeline.libs.cdf_grid_methods",
                  "dskit.pipeline.libs.predictive_cdf", "dskit.pipeline.libs.parquet")
_CONTEXT_SOURCES = ("index_options.strike_region_scores", "index_options.datafiles")


class ZooScoreRefusal(ValueError):
    """A precondition the evaluator refuses on: schema, authority, placeholder, pin, bound, roster or integrity.

    Examples
    --------
    ::

        raise ZooScoreRefusal("a forecast row is absent from the roster")
    """


def _iso(value):
    """Return ``value`` as a ``YYYY-MM-DD`` string, or None when it is not one."""
    try:
        return value if datetime.date.fromisoformat(value).isoformat() == value else None
    except (TypeError, ValueError):
        return None


def _plain(value):
    """Return ``value`` as plain JSON data: numpy scalars as Python ones, NaN and infinity as None."""
    import numpy as np

    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_plain(v) for v in value.tolist()]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _dump(value):
    """Return the canonical text of a JSON output file."""
    return json.dumps(_plain(value), indent=1, sort_keys=True) + "\n"


def _sha256(path):
    """Return a file's sha256 by the pipeline's one file-hash rule."""
    from dskit.pipeline.workflow import path_hash

    return path_hash(str(path))


def _name_hash(names):
    """Return the ADR's name-list hash: sha256 of the sorted compact JSON list."""
    import hashlib

    return hashlib.sha256(json.dumps(sorted(names), separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------------------------------------- document


class _Keys:
    """Exact-key checks of one mapping of the document; every problem names its JSON path."""

    def __init__(self, problems):
        self.problems = problems

    def mapping(self, obj, label, required, optional=()):
        """Append the problems of ``obj`` (a mapping with exactly ``required`` plus any of ``optional``)."""
        if not isinstance(obj, dict):
            self.problems.append(f"{label} must be a mapping")
            return False
        unknown = sorted(set(obj) - set(required) - set(optional) - {"notes"})
        missing = sorted(set(required) - set(obj))
        if unknown:
            self.problems.append(f"{label}: unknown key(s) {unknown}")
        if missing:
            self.problems.append(f"{label}: missing key(s) {missing}")
        return not unknown and not missing

    def check(self, ok, message):
        """Append ``message`` unless ``ok``."""
        if not ok:
            self.problems.append(message)
        return ok


def _names_ok(value):
    """Whether ``value`` is a non-empty list of distinct non-empty strings."""
    return (isinstance(value, list) and bool(value) and all(isinstance(v, str) and v for v in value)
            and len(set(value)) == len(value))


def _abs_path(value):
    """Whether ``value`` is an absolute path string (a placeholder passes the schema)."""
    return isinstance(value, str) and (value.startswith(PLACEHOLDER) or os.path.isabs(value))


def _held(value):
    """Whether ``value`` is a placeholder."""
    return isinstance(value, str) and value.startswith(PLACEHOLDER)


def _sha_ok(value):
    """Whether ``value`` is a sha256 hex digest or a placeholder."""
    return _held(value) or (isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None)


def _count_ok(value, low=0):
    """Whether ``value`` is an exact int of at least ``low``, or a placeholder."""
    return _held(value) or (type(value) is int and value >= low)


class ScoreDocument:
    """One validated score document: the whole of a stage evaluation as JSON.

    Parameters
    ----------
    document : dict
        Top-level keys ``schema`` (:data:`DOCUMENT_SCHEMA`), ``name``, ``diagnostic_only`` (bool: the ranking
        is recorded but never selects), ``authority`` (``allow_roots``, ``deny_fragments``,
        ``deny_patterns``), ``grid`` (``source`` {``path``, ``block``}, ``value_hash``, ``block`` (the
        published grid block itself) and ``labels`` (one column suffix per knot)), ``publication``
        (``centre``, ``probability``, ``raw_suffix``), ``roster`` (the pinned ``panel`` {``path``, ``sha256``,
        ``sha256_file``}, ``symbols`` and ``symbols_sha256``, ``quote_end_before``,
        ``settlement_end_before``, the panel ``columns`` {``symbol``, ``quote_date``, ``expiry``,
        ``settlement_date``, ``horizon``, ``eligible``}, ``min_share_of_base_rows``, ``min_roster_share``),
        ``rows`` (the forecast files' ``columns`` {``symbol``, ``quote_date``, ``expiry``,
        ``settlement_date``, ``fold``, ``band``, ``outcome``, ``market_eligible`` (or null)},
        ``band_value``, ``outcome_tolerance``, ``cdf_bound_tolerance`` (stored values outside [0, 1] by no more
        than this are clipped to the bound and counted; beyond it the run refuses)), ``units`` (``unit_table``
        and ``regime_table``, lists of {``name``, ``first``, ``last``}, and ``regime_pin`` {``path``, ``pointer``, ``value_hash``} or null),
        ``candidates`` (each {``name``, ``identifier`` (int), ``inputs`` (int), ``source``}; a source is
        {``kind`` "rows", ``prefix``, ``filters``, ``parts`` [{``label``, ``role`` "scored" or "warmup",
        ``fold``, ``path``, ``sha256``}]}, {``kind`` "pool", ``of``, ``market_weight``} or {``kind``
        "market_only"}), ``references`` (``source`` (a rows candidate), ``compare_across_candidates``,
        ``required`` and ``optional``: name to {``prefix``}, {``neutral_of``} or, optional only,
        {``absent``: reason}), ``contexts`` ({``source`` "absent", ``reason``} or {``source`` "archive",
        ``listed_strikes``, ``columns`` {``spot``, ``reference_scale``}}), ``metrics`` (a
        :class:`GridCDFMetrics` configuration without ``candidates``, ``references``, ``columns``, ``grid``
        and ``centre``, which come from this document), ``gates``, ``skill_gate``, ``eligibility_gate``,
        ``primary``, ``selection``, ``null`` (passed to :class:`StageEvaluation`), ``restatement``
        (``control``, ``stop_on_cross``, ``items`` [{``metric``, ``quoted``, ``gate``}]), ``disclosures``
        (sentences every receipt carries), ``input_hashing`` (``forecast_files`` and ``panel``: "full" or
        "pinned") and ``output`` (``root``). ``notes`` is allowed on every mapping. Unknown keys refuse.

    Examples
    --------
    Validate a document and list what is still undetermined::

        document = ScoreDocument(json.loads(Path("configs/volatility-correction-zoo/"
                                                 "score-stage0-zoo2019.json").read_text()))
        document.placeholders()
        # -> []
    """

    KEYS = ("authority", "candidates", "contexts", "diagnostic_only", "disclosures", "eligibility_gate", "gates",
            "grid", "input_hashing", "metrics", "name", "null", "output", "primary", "publication", "references",
            "restatement", "roster", "rows", "schema", "selection", "skill_gate", "units")
    _INJECTED = ("candidates", "references", "columns", "grid", "centre")
    _HASHING = ("full", "pinned")

    def __init__(self, document):
        problems = self.problems(document)
        if problems:
            raise ZooScoreRefusal("score document refused: " + "; ".join(problems))
        self.document = copy.deepcopy(document)

    # ------------------------------------------------------------------------------- validation

    @classmethod
    def problems(cls, document):
        """List the problems of ``document``, empty when none.

        Parameters
        ----------
        document : dict
            A score document.

        Returns
        -------
        list of str
            One message per problem; schema only, no file is touched.
        """
        problems = []
        keys = _Keys(problems)
        if not keys.mapping(document, "document", cls.KEYS):
            return problems
        keys.check(document["schema"] == DOCUMENT_SCHEMA, f"schema must be {DOCUMENT_SCHEMA!r}")
        keys.check(isinstance(document["name"], str) and bool(document["name"]), "name must be a non-empty string")
        keys.check(isinstance(document["diagnostic_only"], bool), "diagnostic_only must be true or false")
        for check in (cls._authority, cls._grid, cls._publication, cls._roster, cls._rows, cls._units,
                      cls._candidates, cls._references, cls._contexts, cls._restatement, cls._tail):
            check(keys, document)
        if not problems:
            cls._stage(keys, document)
        return problems

    @staticmethod
    def _authority(keys, d):
        a = d["authority"]
        if keys.mapping(a, "authority", ("allow_roots", "deny_fragments", "deny_patterns")):
            keys.check(_names_ok(a["allow_roots"]),
                       "authority.allow_roots must be distinct paths (absolute, or relative to the document)")
            keys.check(isinstance(a["deny_fragments"], list) and all(isinstance(f, str) and f
                                                                     for f in a["deny_fragments"]),
                       "authority.deny_fragments must be non-empty strings")
            patterns = a["deny_patterns"]
            if keys.check(isinstance(patterns, list) and all(isinstance(p, str) for p in patterns),
                          "authority.deny_patterns must be strings"):
                for p in patterns:
                    try:
                        re.compile(p)
                    except re.error as exc:
                        keys.problems.append(f"authority.deny_patterns {p!r}: {exc}")

    @staticmethod
    def _grid(keys, d):
        from dskit.pipeline.base import value_hash

        g = d["grid"]
        if not keys.mapping(g, "grid", ("block", "labels", "source", "value_hash")):
            return
        if keys.mapping(g["source"], "grid.source", ("block", "path")):
            keys.check(isinstance(g["source"]["path"], str) and bool(g["source"]["path"]),
                       "grid.source.path must be a path (absolute, or relative to the document)")
        block = g["block"]
        if not keys.mapping(block, "grid.block", ("batch_rows", "levels", "score_weights", "tail", "z_grid")):
            return
        z = block["z_grid"]
        if not keys.check(isinstance(z, list) and len(z) >= 2 and all(isinstance(v, (int, float))
                                                                       and not isinstance(v, bool) for v in z)
                          and all(a < b for a, b in zip(z, z[1:])), "grid.block.z_grid must increase"):
            return
        keys.check(_names_ok(g["labels"]) and len(g["labels"]) == len(z), "grid.labels must name every knot once")
        keys.check(_sha_ok(g["value_hash"]), "grid.value_hash must be a sha256")
        if not _held(g["value_hash"]):
            keys.check(value_hash(block) == g["value_hash"],
                       f"grid.value_hash {g['value_hash']} is not the block's value hash {value_hash(block)}")

    @staticmethod
    def _publication(keys, d):
        p = d["publication"]
        if keys.mapping(p, "publication", ("centre", "probability", "raw_suffix")):
            z = d["grid"].get("block", {}).get("z_grid", []) if isinstance(d["grid"], dict) else []
            keys.check(isinstance(p["centre"], (int, float)) and float(p["centre"]) in [float(v) for v in z],
                       "publication.centre must be a knot of the published grid")
            keys.check(isinstance(p["probability"], (int, float)) and 0.0 < p["probability"] < 1.0,
                       "publication.probability must be strictly inside (0, 1)")
            keys.check(isinstance(p["raw_suffix"], str) and bool(p["raw_suffix"]) and "." not in p["raw_suffix"],
                       "publication.raw_suffix must be a non-empty string without a dot")

    @staticmethod
    def _roster(keys, d):
        r = d["roster"]
        if not keys.mapping(r, "roster", ("columns", "min_roster_share", "min_share_of_base_rows", "panel",
                                          "quote_end_before", "settlement_end_before", "symbols",
                                          "symbols_sha256")):
            return
        if keys.mapping(r["panel"], "roster.panel", ("path", "sha256", "sha256_file")):
            keys.check(_abs_path(r["panel"]["path"]) and _abs_path(r["panel"]["sha256_file"]),
                       "roster.panel paths must be absolute")
            keys.check(_sha_ok(r["panel"]["sha256"]), "roster.panel.sha256 must be a sha256")
        keys.mapping(r["columns"], "roster.columns", ("eligible", "expiry", "horizon", "quote_date",
                                                      "settlement_date", "symbol"))
        if keys.check(_names_ok(r["symbols"]), "roster.symbols must be distinct names"):
            keys.check(r["symbols_sha256"] == _name_hash(r["symbols"]),
                       "roster.symbols_sha256 is not the sorted compact JSON hash of roster.symbols")
        for k in ("quote_end_before", "settlement_end_before"):
            keys.check(_iso(r[k]) is not None, f"roster.{k} must be YYYY-MM-DD")
        for k in ("min_roster_share", "min_share_of_base_rows"):
            keys.check(isinstance(r[k], (int, float)) and 0.0 < r[k] <= 1.0, f"roster.{k} must be in (0, 1]")

    @staticmethod
    def _rows(keys, d):
        r = d["rows"]
        if keys.mapping(r, "rows", ("band_value", "cdf_bound_tolerance", "columns", "outcome_tolerance")):
            if keys.mapping(r["columns"], "rows.columns", ("band", "expiry", "fold", "market_eligible", "outcome",
                                                           "quote_date", "settlement_date", "symbol")):
                keys.check(all(isinstance(v, str) and v for k, v in r["columns"].items() if k != "market_eligible")
                           and (r["columns"]["market_eligible"] is None
                                or isinstance(r["columns"]["market_eligible"], str)),
                           "rows.columns must name columns (market_eligible may be null)")
            keys.check(isinstance(r["band_value"], str) and bool(r["band_value"]), "rows.band_value must be a name")
            keys.check(isinstance(r["outcome_tolerance"], (int, float)) and r["outcome_tolerance"] >= 0,
                       "rows.outcome_tolerance must be a nonnegative number")
            t = r["cdf_bound_tolerance"]
            keys.check(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) and t >= 0,
                       "rows.cdf_bound_tolerance must be a finite nonnegative number")

    @staticmethod
    def _table(keys, table, label):
        """Check a list of {name, first, last} windows: distinct names, ISO dates, no overlap."""
        if not keys.check(isinstance(table, list) and bool(table), f"{label} must be a non-empty list"):
            return
        spans = []
        for entry in table:
            if keys.mapping(entry, label + " entry", ("first", "last", "name")):
                first, last = _iso(entry["first"]), _iso(entry["last"])
                if keys.check(first and last and first <= last, f"{label} {entry['name']!r} needs first <= last"):
                    spans.append((first, last, entry["name"]))
        keys.check(_names_ok([s[2] for s in spans]), f"{label} names must be distinct")
        spans.sort()
        keys.check(all(a[1] < b[0] for a, b in zip(spans, spans[1:])), f"{label} windows must not overlap")

    @classmethod
    def _units(cls, keys, d):
        u = d["units"]
        if not keys.mapping(u, "units", ("regime_pin", "regime_table", "unit_table")):
            return
        cls._table(keys, u["unit_table"], "units.unit_table")
        cls._table(keys, u["regime_table"], "units.regime_table")
        pin = u["regime_pin"]
        if pin is not None and keys.mapping(pin, "units.regime_pin", ("path", "pointer", "value_hash")):
            keys.check(isinstance(pin["path"], str) and bool(pin["path"]),
                       "units.regime_pin.path must be a path (absolute, or relative to the document)")
            keys.check(_names_ok(pin["pointer"]), "units.regime_pin.pointer must be a list of keys")
            keys.check(_sha_ok(pin["value_hash"]), "units.regime_pin.value_hash must be a sha256")

    @staticmethod
    def _candidates(keys, d):
        cands = d["candidates"]
        if not keys.check(isinstance(cands, list) and bool(cands), "candidates must be a non-empty list"):
            return
        names = []
        for c in cands:
            if not keys.mapping(c, "candidate", ("identifier", "inputs", "name", "source")):
                continue
            name = c["name"]
            names.append(name)
            keys.check(isinstance(name, str) and bool(name) and "." not in name
                       and name not in ("realized", "context"),
                       f"candidate name {name!r} must be a name without a dot, not 'realized' or 'context'")
            keys.check(type(c["identifier"]) is int, f"candidate {name!r} identifier must be an int")
            keys.check(_count_ok(c["inputs"]), f"candidate {name!r} inputs must be a nonnegative int")
            ScoreDocument._source(keys, c["source"], name)
        keys.check(_names_ok(names), "candidate names must be distinct")
        ids = [c.get("identifier") for c in cands if isinstance(c, dict)]
        keys.check(len(set(map(str, ids))) == len(ids), "candidate identifiers must be distinct")
        rows = {c["name"] for c in cands if isinstance(c, dict) and isinstance(c.get("source"), dict)
                and c["source"].get("kind") == "rows"}
        for c in cands:
            if isinstance(c, dict) and isinstance(c.get("source"), dict) and c["source"].get("kind") == "pool":
                keys.check(c["source"].get("of") in rows, f"pool {c.get('name')!r} must pool a rows candidate")

    @staticmethod
    def _source(keys, s, name):
        label = f"candidate {name!r} source"
        if not isinstance(s, dict) or s.get("kind") not in ("rows", "pool", "market_only"):
            keys.problems.append(f"{label} kind must be rows, pool or market_only")
            return
        if s["kind"] == "market_only":
            keys.mapping(s, label, ("kind",))
        elif s["kind"] == "pool":
            if keys.mapping(s, label, ("kind", "market_weight", "of")):
                keys.check(isinstance(s["market_weight"], (int, float)) and 0.0 < s["market_weight"] < 1.0,
                           f"{label} market_weight must be strictly inside (0, 1)")
        elif keys.mapping(s, label, ("filters", "kind", "parts", "prefix")):
            keys.check(isinstance(s["prefix"], str) and bool(s["prefix"]), f"{label} prefix must be a string")
            keys.check(isinstance(s["filters"], dict) and all(isinstance(k, str) and isinstance(v, (str, int))
                                                              for k, v in s["filters"].items()),
                       f"{label} filters must map columns to values")
            parts = s["parts"]
            if keys.check(isinstance(parts, list) and bool(parts), f"{label} parts must be a non-empty list"):
                for p in parts:
                    if keys.mapping(p, f"{label} part", ("fold", "label", "path", "role", "sha256")):
                        keys.check(p["role"] in ("scored", "warmup"), f"{label} part role must be scored or warmup")
                        keys.check(_count_ok(p["fold"]), f"{label} part fold must be an int")
                        keys.check(_abs_path(p["path"]), f"{label} part path must be absolute")
                        keys.check(_sha_ok(p["sha256"]), f"{label} part sha256 must be a sha256")
                labels = [p.get("label") for p in parts if isinstance(p, dict)]
                keys.check(_names_ok(labels), f"{label} part labels must be distinct")

    @staticmethod
    def _references(keys, d):
        r = d["references"]
        if not keys.mapping(r, "references", ("compare_across_candidates", "optional", "required", "source")):
            return
        rows = {c.get("name") for c in d["candidates"] if isinstance(c, dict) and isinstance(c.get("source"), dict)
                and c["source"].get("kind") == "rows"} if isinstance(d["candidates"], list) else set()
        keys.check(r["source"] in rows, "references.source must be a rows candidate")
        keys.check(isinstance(r["compare_across_candidates"], bool), "references.compare_across_candidates is a bool")
        declared = {}
        for group in ("required", "optional"):
            if not keys.check(isinstance(r[group], dict), f"references.{group} must be a mapping"):
                return
            for name, spec in r[group].items():
                allowed = ("prefix", "neutral_of") + (("absent",) if group == "optional" else ())
                if not isinstance(spec, dict) or len(spec) != 1 or next(iter(spec)) not in allowed:
                    keys.problems.append(f"references.{group}.{name} must be exactly one of {list(allowed)}")
                    continue
                declared[name] = spec
        keys.check(bool(r["required"]), "references.required must not be empty")
        for name, spec in declared.items():
            if "neutral_of" in spec:
                base = declared.get(spec["neutral_of"], {})
                keys.check("prefix" in base, f"reference {name!r} must be the neutral map of a stored reference")
        cands = {c.get("name") for c in d["candidates"] if isinstance(c, dict)} if isinstance(d["candidates"],
                                                                                               list) else set()
        keys.check(not (set(declared) & cands), "reference and candidate names must be distinct")
        primary = d["primary"].get("reference") if isinstance(d["primary"], dict) else None
        keys.check("neutral_of" in declared.get(primary, {}),
                   f"primary reference {primary!r} must be a derived neutral reference (neutral_of), never read")

    @staticmethod
    def _contexts(keys, d):
        c = d["contexts"]
        if not isinstance(c, dict) or c.get("source") not in ("absent", "archive"):
            keys.problems.append("contexts.source must be absent or archive")
        elif c["source"] == "absent":
            keys.mapping(c, "contexts", ("reason", "source"))
        elif keys.mapping(c, "contexts", ("columns", "listed_strikes", "source")):
            keys.mapping(c["columns"], "contexts.columns", ("reference_scale", "spot"))
            ls = c["listed_strikes"]
            if keys.check(isinstance(ls, dict) and ls.get("source") == "archive",
                          "contexts.listed_strikes must be an archive listed_strikes block"):
                from index_options.strike_region_scores import LISTED_SOURCES

                keys.problems.extend(f"contexts: {p}" for p in LISTED_SOURCES["archive"].problems(ls))
            if isinstance(ls, dict) and ls.get("data_root") is not None:
                keys.check(_abs_path(ls["data_root"]), "contexts.listed_strikes.data_root must be absolute")
            if isinstance(ls, dict) and isinstance(ls.get("archive_root"), str):
                keys.check(_abs_path(ls["archive_root"]), "contexts.listed_strikes.archive_root must be absolute")

    @staticmethod
    def _restatement(keys, d):
        r = d["restatement"]
        if not keys.mapping(r, "restatement", ("control", "items", "stop_on_cross")):
            return
        cands = {c.get("name") for c in d["candidates"] if isinstance(c, dict)} if isinstance(d["candidates"],
                                                                                               list) else set()
        keys.check(r["control"] in cands, "restatement.control must be a candidate")
        keys.check(isinstance(r["stop_on_cross"], bool), "restatement.stop_on_cross must be true or false")
        gates = {g.get("name") for g in d["gates"] if isinstance(g, dict)} if isinstance(d["gates"], list) else set()
        if keys.check(isinstance(r["items"], list) and bool(r["items"]), "restatement.items must be a list"):
            for item in r["items"]:
                if keys.mapping(item, "restatement item", ("gate", "metric", "quoted")):
                    keys.check(item["gate"] is None or item["gate"] in gates,
                               f"restatement item {item['metric']!r} names an undeclared gate")
                    keys.check(item["quoted"] is None or isinstance(item["quoted"], (int, float)),
                               "restatement quoted must be a number or null")

    @classmethod
    def _tail(cls, keys, d):
        keys.check(isinstance(d["disclosures"], list) and bool(d["disclosures"])
                   and all(isinstance(s, str) and s for s in d["disclosures"]), "disclosures must be sentences")
        if keys.mapping(d["input_hashing"], "input_hashing", ("forecast_files", "panel")):
            keys.check({d["input_hashing"][k] for k in ("forecast_files", "panel")} <= set(cls._HASHING),
                       f"input_hashing values must be in {list(cls._HASHING)}")
        if keys.mapping(d["output"], "output", ("root",)):
            keys.check(_abs_path(d["output"]["root"]), "output.root must be absolute")
        own = sorted(set(cls._INJECTED) & set(d["metrics"])) if isinstance(d["metrics"], dict) else []
        keys.check(isinstance(d["metrics"], dict) and not own,
                   f"metrics must not carry {own}: they come from the document's grid, publication and roster")
        strata = d["metrics"].get("strata", []) if isinstance(d["metrics"], dict) else []
        keys.check(isinstance(strata, list) and set(strata) <= set(_STRATA), f"metrics.strata must be in {_STRATA}")

    @classmethod
    def _stage(cls, keys, d):
        from dskit.pipeline.libs.cdf_metrics import StageEvaluation

        keys.problems.extend(f"stage: {p}" for p in StageEvaluation.validate_params(cls.stage_config_of(d)))
        refs = d["references"]
        stage_refs = set(refs["required"]) | set(refs["optional"])
        keys.check(d["metrics"].get("market_reference") in refs["required"],
                   "metrics.market_reference must be a required reference")
        keys.check(set(d["eligibility_gate"]["references"]) <= stage_refs,
                   "eligibility_gate names undeclared references")

    # ------------------------------------------------------------------------------- views

    @staticmethod
    def stage_config_of(d):
        """Return the :class:`StageEvaluation` configuration of a document mapping.

        Parameters
        ----------
        d : dict
            A score document.

        Returns
        -------
        dict
            ``metrics`` with the grid, centre and frame columns injected, the references, units, gates, sign
            gates, primary, selection and null blocks.
        """
        block = d["grid"]["block"]
        metrics = {**copy.deepcopy(d["metrics"]), "columns": dict(_FRAME_COLUMNS),
                   "grid": {"knots": [float(v) for v in block["z_grid"]],
                            "score_weights": [float(v) for v in block["score_weights"]],
                            "tail": float(block["tail"])},
                   "centre": float(d["publication"]["centre"])}
        return {"metrics": metrics,
                "references": {"required": list(d["references"]["required"]),
                               "optional": list(d["references"]["optional"])},
                "units": {"unit_column": "unit", "regime_column": "regime"},
                "gates": copy.deepcopy(d["gates"]),
                # The owner's sign-gate, primary, selection and null blocks take no notes; the document's notes
                # explain them and never change what is computed, so they stay in the document only.
                **{k: {key: copy.deepcopy(v) for key, v in d[k].items() if key != "notes"}
                   for k in ("skill_gate", "eligibility_gate", "primary", "selection", "null")}}

    #: The paths a document may write relative to its own directory (repository configuration files and roots).
    RELATIVE = (("grid", "source", "path"), ("units", "regime_pin", "path"))

    def resolved(self, base_dir):
        """Return a copy with every document-relative path joined to ``base_dir`` (unchanged when it is None).

        Parameters
        ----------
        base_dir : str or Path or None
            The directory of the document file.

        Returns
        -------
        dict
            The document with absolute paths wherever ``base_dir`` resolved one.
        """
        out = copy.deepcopy(self.document)
        if base_dir is None:
            return out

        def join(p):
            return p if os.path.isabs(p) or _held(p) else os.path.normpath(os.path.join(base_dir, p))

        for keys in self.RELATIVE:
            parent = out
            for key in keys[:-1]:
                parent = parent[key] if isinstance(parent, dict) else None
            if isinstance(parent, dict):
                parent[keys[-1]] = join(parent[keys[-1]])
        out["authority"]["allow_roots"] = [join(r) for r in out["authority"]["allow_roots"]]
        return out

    def relative_paths(self):
        """Return the document-relative paths that are still unresolved."""
        found = [r for r in self.document["authority"]["allow_roots"] if not os.path.isabs(r)]
        for keys in self.RELATIVE:
            value = self.document
            for key in keys:
                value = value.get(key) if isinstance(value, dict) else None
            if isinstance(value, str) and not os.path.isabs(value) and not _held(value):
                found.append(value)
        return found

    def placeholders(self):
        """Return the JSON paths of every ``PLACEHOLDER:`` value, in document order.

        Returns
        -------
        list of str
        """
        out = []

        def walk(value, path):
            if isinstance(value, dict):
                for k, v in value.items():
                    walk(v, f"{path}.{k}")
            elif isinstance(value, list):
                for i, v in enumerate(value):
                    walk(v, f"{path}[{i}]")
            elif _held(value):
                out.append(f"{path}: {value}")

        walk(self.document, "$")
        return out

    def candidates(self, kind=None):
        """Return the candidate entries, all or of one source kind, in document order."""
        return [c for c in self.document["candidates"] if kind is None or c["source"]["kind"] == kind]

    def candidate(self, name):
        """Return one candidate entry by name."""
        return next(c for c in self.document["candidates"] if c["name"] == name)

    def reads(self):
        """Return every input path with its role, in a stable order.

        Returns
        -------
        list of dict
            ``{"role", "path"}``; forecast files once per distinct path.
        """
        d = self.document
        out = [{"role": "grid source", "path": d["grid"]["source"]["path"]},
               {"role": "panel", "path": d["roster"]["panel"]["path"]},
               {"role": "panel sha256 file", "path": d["roster"]["panel"]["sha256_file"]}]
        if d["units"]["regime_pin"] is not None:
            out.append({"role": "regime pin", "path": d["units"]["regime_pin"]["path"]})
        seen = set()
        for c in self.candidates("rows"):
            for p in c["source"]["parts"]:
                if p["path"] not in seen:
                    seen.add(p["path"])
                    out.append({"role": f"forecast rows ({c['name']})", "path": p["path"]})
        if d["contexts"]["source"] == "archive":
            ls = d["contexts"]["listed_strikes"]
            for key in ("data_root", "archive_root"):
                if isinstance(ls.get(key), str):
                    out.append({"role": f"listed strikes {key}", "path": ls[key]})
        return out


# ------------------------------------------------------------------------------------------- authority


class _Authority:
    """The document's allow and deny lists, applied to path strings (and, when asked, their resolved form)."""

    def __init__(self, spec):
        self.roots = [os.path.normpath(r) for r in spec["allow_roots"]]
        self.fragments = list(spec["deny_fragments"])
        self.patterns = [re.compile(p) for p in spec["deny_patterns"]]

    def refusal(self, role, path, resolve):
        """Return why ``path`` is refused, or None."""
        if _held(path):
            return None
        forms = [os.path.normpath(path)] + ([os.path.realpath(path)] if resolve else [])
        for form in forms:
            for fragment in self.fragments:
                if fragment in form:
                    return f"{role} {path!r} is denied (fragment {fragment!r} in {form!r})"
            for pattern in self.patterns:
                if pattern.search(form):
                    return f"{role} {path!r} is denied (pattern {pattern.pattern!r} in {form!r})"
            if not any(form == r or form.startswith(r.rstrip(os.sep) + os.sep) for r in self.roots):
                return f"{role} {path!r} is not under an allowed root ({form!r})"
        return None

    def check(self, items, resolve):
        """Refuse the whole run unless every ``{"role", "path"}`` passes."""
        found = [r for r in (self.refusal(i["role"], i["path"], resolve) for i in items) if r]
        if found:
            raise ZooScoreRefusal("authority: " + "; ".join(found))


# ------------------------------------------------------------------------------------------- bounded reads


class _BoundedRows:
    """Footer checks, bounded decodes and bounded counts of forecast and panel parquet files."""

    def __init__(self, symbols):
        self.symbols = list(symbols)

    @staticmethod
    def footer_max(path, column):
        """Return the file-footer maximum of ``column`` over every row group as ``YYYY-MM-DD``.

        Raises
        ------
        ZooScoreRefusal
            When a row group has no min/max statistics for the column (the bound cannot be verified).
        """
        import pyarrow.parquet as pq

        meta = pq.ParquetFile(path).metadata
        names = [meta.schema.column(i).name for i in range(meta.num_columns)]
        if column not in names:
            raise ZooScoreRefusal(f"{path}: footer has no column {column!r}")
        index = names.index(column)
        high = None
        for group in range(meta.num_row_groups):
            stats = meta.row_group(group).column(index).statistics
            if stats is None or not stats.has_min_max:
                raise ZooScoreRefusal(f"{path}: row group {group} has no footer statistics for {column!r}; "
                                      "the quote bound cannot be verified before decoding")
            value = stats.max
            value = value.isoformat() if hasattr(value, "isoformat") else (
                value.decode() if isinstance(value, bytes) else str(value))
            high = value if high is None or value > high else high
        return high

    def refuse_past(self, path, column, bound):
        """Refuse the whole set when the footer maximum of ``column`` is on or after ``bound``."""
        high = self.footer_max(path, column)
        if high is not None and high[:10] >= bound:
            raise ZooScoreRefusal(f"{path}: footer maximum of {column!r} is {high}, on or after the quote bound "
                                  f"{bound}: the whole forecast set is refused undecoded")
        return high

    def _where(self, symbol, terms):
        """Return the read-call predicate: the symbol list ANDed with the equality terms."""
        import pyarrow.dataset as ds

        where = ds.field(symbol).isin(self.symbols)
        for column, value in terms.items():
            where = where & (ds.field(column) == value)
        return where

    def read(self, path, columns, bounds, symbol, terms):
        """Return the bounded rows of ``columns`` as a DataFrame (bounds and predicate in the read call)."""
        import pyarrow as pa
        from dskit.pipeline.libs import parquet

        import pandas as pd

        reader = parquet.DateBoundedParquet(str(path), list(columns), bounds)
        batches = list(reader.batches(where=self._where(symbol, terms)))
        if not batches:
            return pd.DataFrame(columns=list(columns))
        return pa.Table.from_batches(batches).to_pandas()

    def count(self, path, quote, bounds, symbol, terms):
        """Return how many rows pass ``bounds`` and the predicate, decoding the quote-date column alone."""
        from dskit.pipeline.libs import parquet

        reader = parquet.DateBoundedParquet(str(path), [quote], bounds)
        return sum(batch.num_rows for batch in reader.batches(where=self._where(symbol, terms)))


# ------------------------------------------------------------------------------------------- curves


class CurveBuilder:
    """The published, neutral and pooled curves on the published grid, through their owners; nothing is fitted.

    Examples
    --------
    Publish a candidate and pool it with the neutral market at a fixed weight::

        published = CurveBuilder.published(knots, raw, 0.0, 0.5)
        neutral = CurveBuilder.published(knots, market, 0.0, 0.5)
        pooled = CurveBuilder.pool(knots, 4.0, published, neutral, 0.25)
    """

    @staticmethod
    def published(knots, cdf, centre, probability):
        """Return the centre-neutral map of every finite row (NaN rows stay NaN).

        Parameters
        ----------
        knots : list of float
            The published grid.
        cdf : numpy.ndarray
            ``(rows, knots)`` probabilities; a wholly NaN row is a row not forecast.
        centre, probability : float
            The publication rule (document values).

        Returns
        -------
        numpy.ndarray
            The mapped curves.

        Raises
        ------
        ZooScoreRefusal
            When the map is undefined on a row (its value at the centre is 0 or 1) or a row is malformed.
        """
        import numpy as np
        from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod

        cdf = np.asarray(cdf, dtype=float)
        out = np.full(cdf.shape, np.nan)
        finite = np.isfinite(cdf).all(axis=1)
        if finite.any():
            try:
                out[finite] = GridCDFMethod.centre_neutral(knots, cdf[finite], centre, probability)
            except ValueError as exc:
                raise ZooScoreRefusal(f"the centre-neutral map is undefined on a row: {exc}") from None
        return out

    @staticmethod
    def pool(knots, tail, left, right, market_weight):
        """Return the fixed convex pool ``(1 - w) left + w right`` at the knots, by :class:`ConvexCurve`.

        Parameters
        ----------
        knots : list of float
            The published grid.
        tail : float
            The published closure: zero at ``knots[0] - tail``, one at ``knots[-1] + tail``.
        left, right : numpy.ndarray
            ``(rows, knots)``: the neutral candidate and the neutral market.
        market_weight : float
            ``w``, the right component's weight (a document value; nothing is learned).

        Returns
        -------
        numpy.ndarray
            The pooled curves; a row missing on either side stays NaN.
        """
        import numpy as np
        from dskit.pipeline.libs import predictive_cdf

        left, right = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
        out = np.full(left.shape, np.nan)
        rows = np.isfinite(left).all(axis=1) & np.isfinite(right).all(axis=1)
        if rows.any():
            n = int(rows.sum())
            x = np.broadcast_to(np.r_[knots[0] - tail, knots, knots[-1] + tail], (n, len(knots) + 2))
            closed = [predictive_cdf.GridCurve(x, np.column_stack([np.zeros(n), part[rows], np.ones(n)]))
                      for part in (left, right)]
            out[rows] = predictive_cdf.ConvexCurve(closed[0], closed[1], float(market_weight)).cdf(
                np.asarray(knots, dtype=float))
        return out


# ------------------------------------------------------------------------------------------- evaluator


class ZooStageScores:
    """Score one stage from one score document: plan, run, check and verify-inputs.

    Parameters
    ----------
    document : dict
        A score document (see :class:`ScoreDocument`); validated on construction, nothing is read.

    Examples
    --------
    Plan, then run, then re-verify the published output::

        scores = ZooStageScores(json.loads(Path("configs/volatility-correction-zoo/"
                                               "score-stage0-quarterly-fl21.json").read_text()))
        scores.plan()
        summary = scores.run()
        ZooStageScores.check(summary["output"])["status"]
        # -> 'ok'
    """

    def __init__(self, document, base_dir=None):
        self.spec = ScoreDocument(document)
        self.original = copy.deepcopy(self.spec.document)
        self.spec.document = self.spec.resolved(base_dir)
        self.d = self.spec.document
        self.authority = _Authority(self.d["authority"])
        self.knots = [float(v) for v in self.d["grid"]["block"]["z_grid"]]
        self.tail = float(self.d["grid"]["block"]["tail"])
        self.reader = _BoundedRows(self.d["roster"]["symbols"])

    # ------------------------------------------------------------------------------- authority and pins

    def _authorize(self, resolve=True):
        """Check every input and the output root against the authority lists (before anything is opened)."""
        relative = self.spec.relative_paths()
        if relative:
            raise ZooScoreRefusal(f"relative path(s) {relative} need the document's directory: run from the CLI "
                                  "or pass base_dir")
        self.authority.check(self.spec.reads() + [{"role": "output root", "path": self.d["output"]["root"]}],
                             resolve)

    def _refuse_placeholders(self):
        held = self.spec.placeholders()
        if held:
            raise ZooScoreRefusal("PLACEHOLDER values must be determined first: " + "; ".join(held))

    @staticmethod
    def _pointer(obj, pointer, label):
        """Return ``obj`` followed down ``pointer`` keys (``records.json_pointer``), or refuse naming ``label``."""
        from dskit.pipeline.records import json_pointer

        try:
            return json_pointer(obj, pointer, label)
        except ValueError as exc:
            raise ZooScoreRefusal(str(exc)) from None

    def _verify_pins(self):
        """Refuse unless the grid, the regime table and the panel's recorded hash agree with the document."""
        from dskit.pipeline.base import value_hash

        g = self.d["grid"]
        source = json.loads(Path(g["source"]["path"]).read_text())
        block = self._pointer(source, [g["source"]["block"]], "grid source")
        if value_hash(block) != g["value_hash"]:
            raise ZooScoreRefusal(f"the grid block of {g['source']['path']} hashes to {value_hash(block)}, not the "
                                  f"pinned {g['value_hash']}: a different grid refuses")
        pin = self.d["units"]["regime_pin"]
        if pin is not None:
            pinned = self._pointer(json.loads(Path(pin["path"]).read_text()), pin["pointer"], "regime pin")
            table = {r["name"]: [r["first"], r["last"]] for r in self.d["units"]["regime_table"]}
            if value_hash(pinned) != pin["value_hash"] or value_hash(table) != pin["value_hash"]:
                raise ZooScoreRefusal("the regime table does not equal its pinned source")
        panel = self.d["roster"]["panel"]
        recorded = Path(panel["sha256_file"]).read_text().split()
        if not recorded or recorded[0] != panel["sha256"]:
            raise ZooScoreRefusal(f"{panel['sha256_file']} does not record the pinned panel sha256 {panel['sha256']}")

    def _refuse_footers(self):
        """Read each forecast file's quote-date footer statistics; any maximum past the bound refuses all."""
        quote, bound = self.d["rows"]["columns"]["quote_date"], self.d["roster"]["quote_end_before"]
        out = {}
        for c in self.spec.candidates("rows"):
            for p in c["source"]["parts"]:
                if p["path"] not in out:
                    out[p["path"]] = self.reader.refuse_past(p["path"], quote, bound)
        return out

    def _input_hashes(self, everything=False):
        """Return every input file's hash record, refusing a forecast file that differs from its pin."""
        records, seen = [], set()
        forecast_full = everything or self.d["input_hashing"]["forecast_files"] == "full"
        for c in self.spec.candidates("rows"):
            for p in c["source"]["parts"]:
                if p["path"] in seen:
                    continue
                seen.add(p["path"])
                if forecast_full:
                    digest = _sha256(p["path"])
                    if digest != p["sha256"]:
                        raise ZooScoreRefusal(f"{p['path']} has sha256 {digest}, not the pinned {p['sha256']}")
                records.append({"role": f"forecast rows ({c['name']})", "path": p["path"], "sha256": p["sha256"],
                                "verification": "hashed" if forecast_full else "pinned, not re-hashed"})
        panel = self.d["roster"]["panel"]
        if everything or self.d["input_hashing"]["panel"] == "full":
            digest = _sha256(panel["path"])
            if digest != panel["sha256"]:
                raise ZooScoreRefusal(f"the panel has sha256 {digest}, not the pinned {panel['sha256']}")
            records.append({"role": "panel", "path": panel["path"], "sha256": digest, "verification": "hashed"})
        else:
            records.append({"role": "panel", "path": panel["path"], "sha256": panel["sha256"],
                            "verification": "pinned", "against": panel["sha256_file"]})
        for item in self.spec.reads():
            if item["role"] in ("grid source", "regime pin", "panel sha256 file"):
                records.append({**item, "sha256": _sha256(item["path"]), "verification": "hashed"})
        return records

    # ------------------------------------------------------------------------------- roster and rows

    def _unit_of(self, dates, table):
        """Return each ISO date's window name in ``table`` (None outside every window)."""
        import numpy as np

        out = np.full(len(dates), None, dtype=object)
        for entry in table:
            inside = (dates >= entry["first"]) & (dates <= entry["last"])
            out[inside] = entry["name"]
        return out

    def _panel(self):
        """Return the pinned panel's bounded identity frame indexed by the key (no outcome column read)."""
        import pandas as pd

        r = self.d["roster"]
        cols = r["columns"]
        bounds = {cols["quote_date"]: {"end_before": r["quote_end_before"]},
                  cols["settlement_date"]: {"end_before": r["settlement_end_before"]}}
        wanted = [cols[k] for k in ("symbol", "quote_date", "expiry", "settlement_date", "horizon", "eligible")]
        frame = self.reader.read(r["panel"]["path"], wanted, bounds, cols["symbol"], {})
        frame = frame.rename(columns={cols[k]: k for k in ("symbol", "quote_date", "expiry", "settlement_date",
                                                           "horizon", "eligible")})
        for k in _KEY + ("settlement_date",):
            frame[k] = frame[k].astype(str)
        values = set(pd.unique(frame["eligible"]).tolist())
        if not values <= {0, 1, True, False}:
            raise ZooScoreRefusal(f"panel eligibility column holds values {sorted(map(str, values))}, not 0/1")
        frame["eligible"] = frame["eligible"].astype(bool)
        frame = frame.set_index(list(_KEY))
        if frame.index.duplicated().any():
            raise ZooScoreRefusal("the panel repeats an identity key")
        return frame

    def _part_columns(self, name):
        """Return the columns one rows candidate's parts are decoded with."""
        d = self.d
        cols = d["rows"]["columns"]
        labels = d["grid"]["labels"]
        wanted = [cols[k] for k in ("symbol", "quote_date", "expiry", "settlement_date", "outcome")]
        if cols["market_eligible"] is not None:
            wanted.append(cols["market_eligible"])
        wanted += [self.spec.candidate(name)["source"]["prefix"] + lab for lab in labels]
        refs = d["references"]
        if name == refs["source"] or refs["compare_across_candidates"]:
            for spec in {**refs["required"], **refs["optional"]}.values():
                if "prefix" in spec:
                    wanted += [spec["prefix"] + lab for lab in labels]
        if name == refs["source"] and d["contexts"]["source"] == "archive":
            wanted += list(d["contexts"]["columns"].values())
        return list(dict.fromkeys(wanted))

    def _read_part(self, name, part, census):
        """Return one part's bounded rows, after the two bounded counts that give its unsettled rows."""
        d = self.d
        cols, r = d["rows"]["columns"], d["roster"]
        terms = {cols["band"]: d["rows"]["band_value"], cols["fold"]: part["fold"],
                 **self.spec.candidate(name)["source"]["filters"]}
        quote_only = {cols["quote_date"]: {"end_before": r["quote_end_before"]}}
        both = {**quote_only, cols["settlement_date"]: {"end_before": r["settlement_end_before"]}}
        quoted = self.reader.count(part["path"], cols["quote_date"], quote_only, cols["symbol"], terms)
        if not quoted:
            raise ZooScoreRefusal(f"{name} {part['label']}: the bounded read with {terms} finds no rows: a part "
                                  "that forecasts nothing is a misdeclared filter, fold or path")
        settled = self.reader.count(part["path"], cols["quote_date"], both, cols["symbol"], terms)
        frame = self.reader.read(part["path"], self._part_columns(name), both, cols["symbol"], terms)
        if len(frame) != settled:
            raise ZooScoreRefusal(f"{name} {part['label']}: decoded {len(frame)} rows, bounded count {settled}")
        census.update(rows_read=len(frame), unsettled_in_window=quoted - settled)
        rename = {cols[k]: k for k in ("symbol", "quote_date", "expiry", "settlement_date", "outcome")}
        if cols["market_eligible"] is not None:
            rename[cols["market_eligible"]] = "market_eligible"
        frame = frame.rename(columns=rename)
        for k in _KEY + ("settlement_date",):
            frame[k] = frame[k].astype(str)
        frame["part"], frame["role"] = part["label"], part["role"]
        return frame

    def _rows_candidate(self, name, panel):
        """Return one rows candidate's joined rows indexed by key, with its census, after every refusal."""
        import numpy as np
        import pandas as pd

        census = {"parts": {}}
        frames = []
        for part in self.spec.candidate(name)["source"]["parts"]:
            census["parts"][part["label"]] = {"role": part["role"], "fold": part["fold"]}
            frames.append(self._read_part(name, part, census["parts"][part["label"]]))
        frame = pd.concat(frames, ignore_index=True).set_index(list(_KEY))
        if frame.index.duplicated().any():
            raise ZooScoreRefusal(f"{name}: a forecast identity appears twice across its parts")
        absent = frame.index.difference(panel.index)
        if len(absent):
            raise ZooScoreRefusal(f"{name}: {len(absent)} forecast row(s) absent from the roster for a reason other "
                                  f"than settling past the bound, e.g. {list(absent[:3])}: the whole set is refused")
        joined = panel.loc[frame.index]
        if (joined["settlement_date"].to_numpy() != frame["settlement_date"].to_numpy()).any():
            raise ZooScoreRefusal(f"{name}: a forecast row's settlement date differs from the pinned panel's")
        frame["horizon"] = joined["horizon"].to_numpy()
        frame["eligible"] = joined["eligible"].to_numpy()
        if "market_eligible" in frame and (frame["market_eligible"].astype(bool).to_numpy()
                                           != frame["eligible"].to_numpy()).any():
            raise ZooScoreRefusal(f"{name}: a forecast row's market eligibility disagrees with the panel's")
        units = self._unit_of(frame.index.get_level_values("quote_date").to_numpy(dtype=str),
                              self.d["units"]["unit_table"])
        scored = frame["role"].to_numpy() == "scored"
        if (scored & (units == None)).any():  # noqa: E711
            raise ZooScoreRefusal(f"{name}: a scored row is quoted outside every declared unit")
        if (~scored & (units != None)).any():  # noqa: E711
            raise ZooScoreRefusal(f"{name}: a warm-up row is quoted inside a scored unit")
        for label, entry in census["parts"].items():
            part = frame["part"].to_numpy() == label
            entry["ineligible_excluded"] = int((part & ~frame["eligible"].to_numpy()).sum())
            entry["eligible_rows"] = int((part & frame["eligible"].to_numpy()).sum())
        frame["outcome"] = frame["outcome"].astype(float)
        census["rows_read"] = int(sum(e["rows_read"] for e in census["parts"].values()))
        census["unsettled_in_window"] = int(sum(e["unsettled_in_window"] for e in census["parts"].values()))
        census["ineligible_excluded"] = int(sum(e["ineligible_excluded"] for e in census["parts"].values()))
        frame["unit"] = units
        frame = frame[np.asarray(frame["eligible"], dtype=bool)].copy()
        census["clipped"] = self._clip_stored(name, frame)
        return frame, census

    def _clip_stored(self, name, frame):
        """Clip, in place, stored values outside [0, 1] by at most the tolerance; return the counts per forecaster.

        Every stored curve of one candidate's file (its own and each reference's) passes here, so all are treated
        alike. Clipping only moves a value toward the bound, so a monotone row stays monotone; a value further
        out is left alone and the centre-neutral map refuses it.
        """
        import numpy as np

        tol, labels, refs = float(self.d["rows"]["cdf_bound_tolerance"]), self.d["grid"]["labels"], self.d["references"]
        prefixes = {name: self.spec.candidate(name)["source"]["prefix"]}
        prefixes.update({n: s["prefix"] for n, s in {**refs["required"], **refs["optional"]}.items() if "prefix" in s})
        counts = {}
        for who, prefix in prefixes.items():
            cols = [prefix + lab for lab in labels if prefix + lab in frame.columns]
            values = frame[cols].to_numpy(dtype=float)
            below, above = (values < 0.0) & (values >= -tol), (values > 1.0) & (values <= 1.0 + tol)
            hit = below | above
            counts[who] = {"values": int(hit.sum()), "rows": int(hit.any(axis=1).sum())}
            if hit.any():
                frame[cols] = np.where(below, 0.0, np.where(above, 1.0, values))
        return counts

    def _universe(self, panel, frames, role):
        """Return the eligible keys of ``role`` rows: the base rows (scored units) or the warm-up rows."""
        import pandas as pd

        if role == "scored":
            dates = panel.index.get_level_values("quote_date").to_numpy(dtype=str)
            inside = self._unit_of(dates, self.d["units"]["unit_table"]) != None  # noqa: E711
            index = panel.index[inside & panel["eligible"].to_numpy()]
        else:
            parts = [f.index[f["role"].to_numpy() == "warmup"] for f in frames.values()]
            index = parts[0]
            for other in parts[1:]:
                index = index.union(other)
        return pd.MultiIndex.from_tuples(sorted(index.tolist()), names=list(_KEY)) if len(index) else \
            pd.MultiIndex.from_tuples([], names=list(_KEY))

    def _aligned(self, frame, columns, index):
        """Return ``frame[columns]`` reindexed on ``index`` as a float array (NaN where absent)."""
        return frame[columns].reindex(index).to_numpy(dtype=float)

    def _outcomes(self, frames, index):
        """Return one outcome per key from the forecast rows, refusing disagreement across candidates."""
        import numpy as np

        tol = self.d["rows"]["outcome_tolerance"]
        stack = np.column_stack([f["outcome"].reindex(index).to_numpy(dtype=float) for f in frames.values()])
        low, high = np.nanmin(np.where(np.isfinite(stack), stack, np.inf), axis=1), \
            np.nanmax(np.where(np.isfinite(stack), stack, -np.inf), axis=1)
        known = np.isfinite(stack).any(axis=1)
        if (known & (high - low > tol)).any():
            raise ZooScoreRefusal("the stored outcome of a row differs between candidates' files")
        return np.where(known, low, np.nan)

    def _curves(self, frames, index):
        """Return ``(raw, published, references, agreement)`` arrays aligned on ``index``."""
        import numpy as np

        d, labels = self.d, self.d["grid"]["labels"]
        centre, q = float(d["publication"]["centre"]), float(d["publication"]["probability"])
        raw = {c["name"]: self._aligned(frames[c["name"]], [c["source"]["prefix"] + lab for lab in labels], index)
               for c in self.spec.candidates("rows")}
        refs, stored = d["references"], {}
        source = frames[refs["source"]]
        declared = {**refs["required"], **refs["optional"]}
        for name, spec in declared.items():
            if "prefix" in spec:
                stored[name] = self._aligned(source, [spec["prefix"] + lab for lab in labels], index)
        references = dict(stored)
        for name, spec in declared.items():
            if "neutral_of" in spec:
                references[name] = CurveBuilder.published(self.knots, stored[spec["neutral_of"]], centre, q)
        agreement = {}
        if refs["compare_across_candidates"]:
            for name, spec in declared.items():
                if "prefix" not in spec:
                    continue
                cols = [spec["prefix"] + lab for lab in labels]
                diffs = {c: float(np.nanmax(np.abs(self._aligned(frames[c], cols, index) - stored[name]),
                                            initial=0.0)) for c in frames if c != refs["source"]}
                agreement[name] = {"source": refs["source"], "max_abs_difference": diffs}
        published = {n: CurveBuilder.published(self.knots, v, centre, q) for n, v in raw.items()}
        market = next(n for n, s in declared.items() if "neutral_of" in s and n == d["primary"]["reference"])
        for c in self.spec.candidates():
            s = c["source"]
            if s["kind"] == "pool":
                published[c["name"]] = CurveBuilder.pool(self.knots, self.tail, published[s["of"]], references[market],
                                                         s["market_weight"])
            elif s["kind"] == "market_only":
                published[c["name"]] = references[market].copy()
        return raw, published, references, agreement

    def _inventory(self, references, source_rows, units):
        """Return the frozen :class:`ReferenceInventory`: stored on every reference-source base row of a unit."""
        import numpy as np
        from dskit.pipeline.libs.cdf_metrics import ReferenceInventory

        d = self.d
        names = [u["name"] for u in d["units"]["unit_table"]]
        available = {}
        for group in ("required", "optional"):
            for name, spec in d["references"][group].items():
                if "absent" in spec:
                    available[name] = []
                    continue
                finite = np.isfinite(references[name]).all(axis=1)
                available[name] = [u for u in names
                                   if (source_rows & (units == u)).any()
                                   and finite[source_rows & (units == u)].all()]
        return ReferenceInventory(units=names, regimes=[r["name"] for r in d["units"]["regime_table"]],
                                  required=list(d["references"]["required"]),
                                  optional=list(d["references"]["optional"]), available=available)

    def _frame(self, index, outcomes, panel, units):
        """Return the scorer's frame on ``index``: identity, horizon, outcome, month, unit, regime and strata."""
        import pandas as pd

        frame = pd.DataFrame(index.tolist(), columns=list(_KEY))
        frame["horizon"] = panel["horizon"].reindex(index).to_numpy().astype(int)
        frame["outcome"] = outcomes
        frame["quote_month"] = frame["quote_date"].str[:7]
        frame["unit"] = units
        frame["regime"] = self._unit_of(frame["quote_date"].to_numpy(dtype=str), self.d["units"]["regime_table"])
        frame["year"] = frame["quote_date"].str[:4]
        month = frame["quote_date"].str[5:7].astype(int)
        frame["quarter"] = frame["year"] + "Q" + ((month - 1) // 3 + 1).astype(str)
        return frame

    def _contexts(self, frame, frames, index):
        """Return one listed-strike context per frame row (the child's archive adapter), or None when absent."""
        import pandas as pd

        c = self.d["contexts"]
        if c["source"] == "absent":
            return None
        from index_options.strike_region_scores import LISTED_SOURCES

        source = frames[self.d["references"]["source"]]
        cols = c["columns"]
        extra = source[[cols["spot"], cols["reference_scale"]]].reindex(index)
        if extra.isna().any().any():
            raise ZooScoreRefusal("a roster row lacks the spot or reference scale its listed strikes need")
        work = pd.DataFrame({"symbol": frame["symbol"], "quote_date": frame["quote_date"],
                             "expiry": frame["expiry"], "spot": extra[cols["spot"]].to_numpy(float),
                             "reference_scale": extra[cols["reference_scale"]].to_numpy(float)})
        adapter = LISTED_SOURCES["archive"](c["listed_strikes"])
        records = adapter.contexts(work)
        self._context_sources.update(adapter.sources)
        return [{**r, "identity": [str(v) for v in r["identity"]]} for r in records]

    # ------------------------------------------------------------------------------- records

    def _roster_record(self, roster):
        """Return the frozen roster record written before scoring (identity hashes, coverage, inventory)."""
        return {"roster": roster.to_obj(), "inventory": roster.inventory.to_obj(), "keys_file": "roster-keys.parquet"}

    @staticmethod
    def _rebuild(record, keys):
        """Return the :class:`FrozenRoster` a written record and its key file describe."""
        from dskit.pipeline.libs.cdf_metrics import FrozenRoster, ReferenceInventory

        inv = record["inventory"]
        inventory = ReferenceInventory(units=inv["units"], regimes=inv["regimes"], required=inv["required"],
                                       optional=inv["optional"], available=inv["available"])
        r = record["roster"]
        return FrozenRoster(keys=[tuple(k) for k in keys], base_rows=r["base_rows"], coverage=r["coverage"],
                            floors=r["floors"], inventory=inventory, status=r["status"], reason=r["reason"])

    def _write_roster(self, pending, roster):
        """Write the roster record and keys, read them back and return the digest they verify to."""
        import pandas as pd

        record = self._roster_record(roster)
        keys = pd.DataFrame([list(k) for k in roster.keys], columns=list(_KEY))
        keys.to_parquet(pending / "roster-keys.parquet", index=False)
        (pending / "roster.json").write_text(_dump(record))
        back = json.loads((pending / "roster.json").read_text())
        read = pd.read_parquet(pending / "roster-keys.parquet")
        rebuilt = self._rebuild(back, read[list(_KEY)].astype(str).itertuples(index=False, name=None))
        if rebuilt.digest != back["roster"]["digest"] or rebuilt.digest != roster.digest:
            raise ZooScoreRefusal("the written roster record does not read back to the frozen roster's digest")
        return back["roster"]["digest"]

    @staticmethod
    def _table_records(table):
        """Return a metric table as plain JSON records."""
        return _plain(table.to_dict("records")) if table is not None else []

    @staticmethod
    def _value(table, metric, curve):
        """Return the all-scope point estimate of ``metric`` for ``curve`` with no reference, or None."""
        if table is None:
            return None
        hit = table[(table["metric"] == metric) & (table["curve"] == curve) & (table["stratum"] == "all")
                    & table["reference"].isna()]
        if hit.empty or hit["status"].iloc[0] != "ok":
            return None
        return float(hit["value"].iloc[0])

    def _restatement(self, table, raw_table):
        """Return the Stage 0 restatement of the control (Minor disposition 6) and whether it stops the run."""
        r = self.d["restatement"]
        control = r["control"]
        raw_name = control + self.d["publication"]["raw_suffix"]
        items, crossed = [], []
        for item in r["items"]:
            bounds = None
            if item["gate"] is not None:
                gate = next(g for g in self.d["gates"] if g["name"] == item["gate"])
                hit = [c["between"] for c in gate["conditions"] if c["metric"] == item["metric"] and "between" in c]
                bounds = hit[0] if hit else None
            value = self._value(table, item["metric"], control)
            inside = lambda v: None if v is None or bounds is None else bounds[0] <= v <= bounds[1]  # noqa: E731
            entry = {**item, "bounds": bounds, "published": value,
                     "raw": self._value(raw_table, item["metric"], raw_name),
                     "inside_restated": inside(value), "inside_quoted": inside(item["quoted"])}
            entry["crossed"] = (entry["inside_restated"] is not None and entry["inside_quoted"] is not None
                                and entry["inside_restated"] != entry["inside_quoted"])
            if entry["crossed"]:
                crossed.append(item["metric"])
            items.append(entry)
        stop = bool(crossed) and r["stop_on_cross"]
        return {"control": control, "curve": "published (centre-neutral, closed by the published tail)",
                "items": items, "crossed": crossed, "stop": stop,
                "notes": "Quoted values are the plan's, measured on unclosed raw mixtures (ADR-0335 R9 pin); a "
                         "restated value on the other side of a gate bound stops the stage for the owner."}

    # ------------------------------------------------------------------------------- verbs

    def plan(self, schema_only=False):
        """Return what a run would read, write and check; touch nothing beyond the authority checks.

        Parameters
        ----------
        schema_only : bool
            Validate the document and list its placeholders only: no path is resolved or opened.

        Returns
        -------
        dict
            ``schema``, ``identity``, ``placeholders`` and, unless ``schema_only``, ``reads``, ``writes``
            and ``checks``.

        Raises
        ------
        ZooScoreRefusal
            On an authority refusal or (unless ``schema_only``) any placeholder.
        """
        from dskit.pipeline.base import value_hash

        out = {"schema": "valid", "name": self.d["name"], "identity": value_hash(self.original),
               "placeholders": self.spec.placeholders()}
        if schema_only:
            return out
        self._authorize()
        self._refuse_placeholders()
        warm = any(p["role"] == "warmup" for c in self.spec.candidates("rows") for p in c["source"]["parts"])
        files = [f for f in OUTPUT_FILES if warm or not f.startswith("warmup-")]
        out.update(reads=self.spec.reads(), writes={"root": self.d["output"]["root"], "files": files},
                   checks=["authority: allow roots and deny lists on every input and the output root (done)",
                           "pins: grid block value hash, regime table, the panel's recorded frame.sha256",
                           "footer: quote-date maximum of every forecast file below the quote bound, undecoded",
                           f"hashing: forecast files {self.d['input_hashing']['forecast_files']}, panel "
                           f"{self.d['input_hashing']['panel']}",
                           "bounded reads: both clocks, symbols, band, fold and filters in the read call",
                           "roster: every forecast row on the pinned panel; settlement and eligibility agree",
                           "frozen roster and reference inventory written and read back before scoring",
                           "output root absent or empty; publication by one rename"])
        return out

    def run(self):
        """Score the stage and publish its outputs; return the summary.

        Returns
        -------
        dict
            ``status`` (``selected``, ``diagnostic`` or ``stopped_for_owner``), ``reason``, ``output``.

        Raises
        ------
        ZooScoreRefusal
            On any refusal; nothing is published and no receipt is written.
        """
        self._authorize()
        self._refuse_placeholders()
        root = Path(self.d["output"]["root"])
        if root.exists() and any(root.iterdir()):
            raise ZooScoreRefusal(f"output root {root} exists and is not empty: every run gets a fresh root")
        self._verify_pins()
        footers = self._refuse_footers()
        inputs = self._input_hashes()
        root.parent.mkdir(parents=True, exist_ok=True)
        pending = root.parent / f"{root.name}.pending-{os.getpid()}-{datetime.datetime.now():%Y%m%dT%H%M%S%f}"
        pending.mkdir()
        try:
            summary = self._score(pending, footers, inputs)
            if root.exists():
                root.rmdir()  # empty, checked above; rename needs it gone on every platform
            os.rename(pending, root)
        except BaseException as exc:
            # The pending directory is kept as evidence of the failure (no automatic deletion); it never holds a
            # receipt, which is written last, and it is never renamed to the output root.
            (pending / "failure.json").write_text(_dump({"error": repr(exc), "trace": traceback.format_exc()}))
            receipt = pending / "receipt.json"
            if receipt.exists():
                receipt.rename(pending / "receipt.unpublished.json")
            raise
        return {**summary, "output": str(root)}

    def _score(self, pending, footers, inputs):
        """Read, join, freeze, score and write every output into ``pending``; return the summary."""
        import numpy as np
        from dskit.pipeline.libs.cdf_metrics import ComparisonRoster, GridCDFMetrics, StageEvaluation

        d = self.d
        self._context_sources = {}
        panel = self._panel()
        frames, census = {}, {"candidates": {}}
        for c in self.spec.candidates("rows"):
            frames[c["name"]], census["candidates"][c["name"]] = self._rows_candidate(c["name"], panel)
        index = self._universe(panel, frames, "scored")
        units = self._unit_of(index.get_level_values("quote_date").to_numpy(dtype=str), d["units"]["unit_table"])
        outcomes = self._outcomes(frames, index)
        raw, published, references, agreement = self._curves(frames, index)
        source = frames[d["references"]["source"]]
        source_rows = index.isin(source.index[source["role"].to_numpy() == "scored"])
        inventory = self._inventory(references, source_rows, units)
        keys = [tuple(k) for k in index.tolist()]
        covered = {c["name"]: [k for k, ok in zip(keys, np.isfinite(published[c["name"]]).all(axis=1)) if ok]
                   for c in self.spec.candidates()}
        roster = ComparisonRoster({"min_share_of_base_rows": d["roster"]["min_share_of_base_rows"],
                                   "min_roster_share": d["roster"]["min_roster_share"]}).freeze(
            keys, covered, inventory)
        digest = self._write_roster(pending, roster)
        on = index.isin(list(roster.keys))
        complete = list(inventory.complete)
        for name in complete:
            if not np.isfinite(references[name][on]).all():
                raise ZooScoreRefusal(f"reference {name!r} is missing on a roster row")
        frame = self._frame(index[on], outcomes[on], panel, units[on])
        contexts = self._contexts(frame, frames, index[on]) if roster.status == "ok" else None
        names = list(roster.eligible)
        info = {n: {"inputs": self.spec.candidate(n)["inputs"], "identifier": self.spec.candidate(n)["identifier"]}
                for n in names}
        curves = {**{n: published[n][on] for n in names}, **{r: references[r][on] for r in complete}}
        stage = StageEvaluation(ScoreDocument.stage_config_of(d))
        result = stage.evaluate(roster, digest, frame, curves, info, contexts)
        raw_result = None
        raw_names = [n for n in names if n in raw]
        if result.metrics is not None and raw_names:
            suffix = d["publication"]["raw_suffix"]
            config = {**stage.config["metrics"], "candidates": [n + suffix for n in raw_names],
                      "references": complete}
            raw_result = GridCDFMetrics(config).score(
                frame, {**{n + suffix: raw[n][on] for n in raw_names}, **{r: references[r][on] for r in complete}},
                contexts)
        warm = self._warmup(panel, frames, stage)
        census.update(self._census(roster, index, frames, footers, agreement, warm))
        restatement = self._restatement(result.metrics.table if result.metrics else None,
                                        raw_result.table if raw_result else None)
        status, reason = result.status, result.reason
        if restatement["stop"]:
            status, reason = _STOPPED, f"restatement: the control crossed a gate bound on {restatement['crossed']}"
        elif status != _STOPPED and d["diagnostic_only"]:
            status, reason = "diagnostic", "diagnostic only: the ranking is recorded and never selects"
        self._write_outputs(pending, result, raw_result, warm, census, restatement, digest)
        self._write_receipt(pending, inputs, status, reason, digest)
        return {"status": status, "reason": reason}

    def _warmup(self, panel, frames, stage):
        """Return the warm-up diagnostic (rows, table, reason): scored apart, never on the roster or ranked."""
        import numpy as np
        from dskit.pipeline.libs.cdf_metrics import GridCDFMetrics

        index = self._universe(panel, frames, "warmup")
        if not len(index):
            return None
        labels = sorted({p["label"] for c in self.spec.candidates("rows") for p in c["source"]["parts"]
                         if p["role"] == "warmup"})
        raw, published, references, _ = self._curves(frames, index)
        whole = [r for r in references if np.isfinite(references[r]).all()]
        market = stage.config["metrics"]["market_reference"]
        if market not in whole:
            return {"label": "diagnostic warm-up, never ranked", "parts": labels, "rows": None, "table": None,
                    "reason": f"market reference {market!r} is not stored on every warm-up row"}
        names = [n for n, v in published.items() if np.isfinite(v).all(axis=1).any()]
        frame = self._frame(index, self._outcomes(frames, index), panel, "warmup")
        config = {**stage.config["metrics"], "candidates": names, "references": whole,
                  "strata": [s for s in stage.config["metrics"].get("strata", []) if s in ("year", "quarter")]}
        contexts = self._contexts(frame, frames, index)
        result = GridCDFMetrics(config).score(frame, {**{n: published[n] for n in names},
                                                      **{r: references[r] for r in whole}}, contexts)
        return {"label": "diagnostic warm-up, never ranked", "parts": labels, "rows": result.rows,
                "table": result.table, "reason": None, "population": result.population}

    def _census(self, roster, index, frames, footers, agreement, warm):
        """Return the stage census beside the per-candidate read counts already gathered."""
        c = self.d["contexts"]
        return {"base_rows": int(len(index)), "roster_rows": len(roster.keys), "roster_share": roster.share,
                "roster_status": roster.status, "roster_reason": roster.reason, "coverage": list(roster.coverage),
                "footer_quote_max": footers, "reference_agreement": agreement,
                "contexts": {"source": c["source"], "reason": c.get("reason"),
                             "archive_files": dict(sorted(self._context_sources.items()))},
                "warmup": {"label": warm["label"] if warm else "diagnostic warm-up: none declared",
                           "parts": warm["parts"] if warm else [],
                           "rows": None if not warm or warm["rows"] is None else int(warm["rows"]["scored"].sum()),
                           "reason": warm["reason"] if warm else None}}

    def _write_outputs(self, pending, result, raw_result, warm, census, restatement, digest):
        """Write every output but the receipt into ``pending``."""
        c = self.d["contexts"]
        consequence = ("listed-strike contexts absent: B is unavailable and G2 cannot pass"
                       if c["source"] == "absent" else "listed-strike contexts from the archive adapter")
        if result.metrics is not None:
            result.metrics.rows.to_parquet(pending / "rows.parquet", index=False)
        (pending / "metric-table.json").write_text(_dump(self._table_records(
            result.metrics.table if result.metrics else None)))
        result.leaderboard.assign(diagnostic_only=self.d["diagnostic_only"]).to_csv(pending / "leaderboard.csv",
                                                                                    index=False)
        (pending / "leaderboard.json").write_text(_dump(
            result.leaderboard.assign(diagnostic_only=self.d["diagnostic_only"]).to_dict("records")))
        (pending / "gates.json").write_text(_dump({
            "stage_status": result.status, "stage_reason": result.reason, "roster_digest": digest,
            "selection": result.selection, "selection_is_diagnostic": self.d["diagnostic_only"],
            "contexts": {"source": c["source"], "consequence": consequence}, "candidates": result.candidates}))
        (pending / "null.json").write_text(_dump(result.null))
        if raw_result is not None:
            raw_result.rows.to_parquet(pending / "raw-rows.parquet", index=False)
        (pending / "raw-metric-table.json").write_text(_dump(self._table_records(
            raw_result.table if raw_result else None)))
        if warm is not None:
            if warm["rows"] is not None:
                warm["rows"].to_parquet(pending / "warmup-rows.parquet", index=False)
            (pending / "warmup-metric-table.json").write_text(_dump(self._table_records(warm["table"])))
        (pending / "census.json").write_text(_dump(census))
        (pending / "restatement.json").write_text(_dump(restatement))

    def _code_hashes(self):
        """Return the source hashes of this module, the child adapters it calls and the dskit modules."""
        import importlib

        modules = [__spec__.name if __name__ == "__main__" else __name__] + list(_DSKIT_SOURCES) + (list(_CONTEXT_SOURCES)
                                                        if self.d["contexts"]["source"] == "archive" else [])
        out = {}
        for name in modules:
            path = Path(importlib.import_module(name).__file__)
            top = name.split(".")[0]
            parts = path.parts
            label = "/".join(parts[len(parts) - parts[::-1].index(top) - 1:])
            out[label] = _sha256(path)
        return out

    def _write_receipt(self, pending, inputs, status, reason, digest):
        """Write the receipt last: the document as run, every input and output hash, code hashes, disclosures."""
        from dskit.pipeline.base import value_hash

        outputs = {p.name: _sha256(p) for p in sorted(pending.iterdir()) if p.name != "receipt.json"}
        receipt = {"schema": RECEIPT_SCHEMA, "status": status, "status_reason": reason, "document": self.original,
                   "document_sha256": value_hash(self.original), "resolved_paths": self.spec.reads(),
                   "roster_digest": digest, "inputs": inputs,
                   "outputs": outputs, "code": self._code_hashes(), "disclosures": list(self.d["disclosures"]),
                   "provenance": {"superseded_evaluator": "evaluate_zoo.py of the 2019 zoo: recorded by hash in the "
                                                          "document's notes, never imported or run"}}
        (pending / "receipt.json").write_text(_dump(receipt))

    @staticmethod
    def check(root):
        """Re-verify a published output directory against its receipt.

        Parameters
        ----------
        root : str or Path
            A published output root.

        Returns
        -------
        dict
            ``status`` ``ok`` or ``failed`` with the ``problems`` found.
        """
        import pandas as pd

        root = Path(root)
        problems = []
        try:
            receipt = json.loads((root / "receipt.json").read_text())
        except (OSError, ValueError) as exc:
            return {"status": "failed", "problems": [f"no readable receipt: {exc}"]}
        for name, digest in receipt.get("outputs", {}).items():
            path = root / name
            if not path.is_file():
                problems.append(f"{name}: missing")
            elif _sha256(path) != digest:
                problems.append(f"{name}: sha256 differs from the receipt")
        extra = sorted(p.name for p in root.iterdir() if p.name not in receipt.get("outputs", {})
                       and p.name != "receipt.json")
        if extra:
            problems.append(f"files not in the receipt: {extra}")
        if not problems:
            record = json.loads((root / "roster.json").read_text())
            keys = pd.read_parquet(root / "roster-keys.parquet")
            rebuilt = ZooStageScores._rebuild(record, keys[list(_KEY)].astype(str).itertuples(index=False, name=None))
            if rebuilt.digest != receipt["roster_digest"] or record["roster"]["digest"] != receipt["roster_digest"]:
                problems.append("the roster record does not rebuild to the receipt's digest")
        return {"status": "failed" if problems else "ok", "problems": problems, "root": str(root)}

    def verify_inputs(self):
        """Hash every input in full, the panel included, and compare each with its pin.

        Returns
        -------
        dict
            ``status`` ``ok`` and the input records.

        Raises
        ------
        ZooScoreRefusal
            On an authority refusal, a placeholder or any differing hash.
        """
        self._authorize()
        self._refuse_placeholders()
        self._verify_pins()
        records = self._input_hashes(everything=True)
        return {"status": "ok", "inputs": records}


# ------------------------------------------------------------------------------------------- CLI


_USAGE = ("usage: python -m index_options.volatility_zoo_scores plan DOC [--schema-only] | run DOC | "
          "verify-inputs DOC | check OUTPUT_ROOT")


def main(argv=None):
    """Run one verb and print its JSON report.

    Parameters
    ----------
    argv : list of str, optional
        ``plan DOC [--schema-only]``, ``run DOC``, ``verify-inputs DOC`` or ``check OUTPUT_ROOT``.

    Returns
    -------
    int
        :data:`EXIT_OK`, :data:`EXIT_HALTED` (stopped for the owner, a failed check), :data:`EXIT_REFUSED`
        or :data:`EXIT_ERROR`.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    verb = argv.pop(0) if argv else ""
    try:
        if verb == "check" and len(argv) == 1:
            report = ZooStageScores.check(argv[0])
            print(_dump(report), end="")
            return EXIT_OK if report["status"] == "ok" else EXIT_HALTED
        flags = [a for a in argv if a.startswith("--")]
        args = [a for a in argv if not a.startswith("--")]
        if verb not in ("plan", "run", "verify-inputs") or len(args) != 1 or set(flags) - {"--schema-only"} \
                or (flags and verb != "plan"):
            print(_USAGE, file=sys.stderr)
            return EXIT_ERROR
        scores = ZooStageScores(json.loads(Path(args[0]).read_text()), base_dir=str(Path(args[0]).resolve().parent))
        if verb == "plan":
            report = scores.plan(schema_only="--schema-only" in flags)
        elif verb == "verify-inputs":
            report = scores.verify_inputs()
        else:
            report = scores.run()
        print(_dump(report), end="")
        return EXIT_HALTED if report.get("status") == _STOPPED else EXIT_OK
    except ZooScoreRefusal as exc:
        print(_dump({"status": "refused", "reason": str(exc)}), end="")
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
