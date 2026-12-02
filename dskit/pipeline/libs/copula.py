"""The copula pack: bounded readers of a chain's record and terms, and the two stage nodes (ADR-0332).

A copula procedure reads two kinds of file a declared update chain and its ``copula_terms``
task write (ADR-0334 D9, ADR-0331 amendment 1), and never one written under a later read
bound than its own:

* :class:`ChainRecordFile` reads the joint record and the issued map versions through the
  record's dated index. Before opening any segment it applies the three rules of ADR-0334 D9:
  the index's read_bound is not later than the reader's; every session the index dates up to
  ``through`` is before the reader's bound; every segment to open, and every row's origin and
  appending session, is a session the index dates. They mirror DskitChain's ``check_record``.
* :class:`CopulaTermsFile` reads the per-origin terms file after its sha256, its manifest's
  read_bound and every ``origin_date`` pass under the reader's bound.

The stage nodes build every unit sum through
:class:`~dskit.pipeline.blocked_comparison.QuarterAlignedBlocks` with the declared ``term`` and
nothing else: :class:`CopulaScreen` (kind ``copula-screen``) nominates, :class:`CopulaConfirm`
(kind ``copula-confirm``) runs the confirmation ladder and writes its verdict.
:func:`chain_config` and :func:`terms_config` build run configs with a required read bound;
:func:`band_family` applies a verdict to one rank. pyarrow is imported inside the readers only.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import pathlib
from abc import abstractmethod

from dskit.pipeline.attempts import AttemptRegistry
from dskit.pipeline.blocked_comparison import BlockedComparison, QuarterAlignedBlocks
from dskit.pipeline.copula_selection import ConfirmationLadder, NominatingScreen
from dskit.pipeline.libs.boundary_writer import BoundaryWindow, iso_day
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL
from dskit.pipeline.node import Node, reject_unknown_params
from dskit.pipeline.records import number_ok

__all__ = ["ChainRecordFile", "CopulaConfirm", "CopulaScreen", "CopulaTermsFile", "NODE_KINDS", "band_family",
           "chain_config", "terms_config"]

#: The table a record index names (DskitChain's RECORD_TABLE).
RECORD_TABLE = "joint_record"
#: The columns of a record row that name a session: the origin and the appending cutoff.
RECORD_SESSION_FIELDS = ("a", "appended_at")


def _bound(read_bound):
    """Return ``read_bound`` as a date string at most DEVELOPMENT_SEAL; a missing one refuses."""
    if read_bound is None:
        raise ValueError("read_bound is required: every copula config and reader carries one")
    day = iso_day(read_bound, "read_bound")
    if day > DEVELOPMENT_SEAL:
        raise ValueError(f"read_bound {day} is past DEVELOPMENT_SEAL {DEVELOPMENT_SEAL}")
    return day


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _arrow_rows(name, raw):
    """Return the rows of an Arrow IPC file's bytes as dicts."""
    import pyarrow as pa

    try:
        return pa.ipc.open_file(pa.BufferReader(raw)).read_all().to_pylist()
    except pa.ArrowInvalid as exc:
        raise ValueError(f"{name} is not an Arrow IPC file: {exc}") from exc


class ChainRecordFile:
    """The joint record and map versions of a chain run, read under ``read_bound`` up to ``through``.

    Parameters
    ----------
    index_path : str or path
        The record's ``index.json``.
    sha256 : str
        The index's pinned sha256 (from the run's receipt).
    read_bound : str
        This reader's bound, ``YYYY-MM-DD``. Required.
    through : int
        The last cutoff whose segments are opened.
    """

    def __init__(self, index_path, sha256, read_bound, through):
        self.read_bound = _bound(read_bound)
        if type(through) is not int or through < 0:
            raise ValueError(f"through must be a session index >= 0, got {through!r}")
        self.directory, self.through = pathlib.Path(index_path).parent, through
        raw = pathlib.Path(index_path).read_bytes()
        if _sha256(raw) != sha256:
            raise ValueError(f"the sha256 of {index_path} is not {sha256}")
        index = json.loads(raw)
        if not isinstance(index, dict) or index.get("table") != RECORD_TABLE:
            raise ValueError(f"{index_path} is not a record index of table {RECORD_TABLE}")
        self.index = index
        self.dates = {int(e["session"]): iso_day(e["date"], f"session {e['session']}") for e in index["sessions"]}
        self._segments, self._maps = self._check()

    def _check(self):
        """Apply the rules of ADR-0334 D9 and return the record and map segments to open."""
        own = iso_day(self.index["read_bound"], "the index's read_bound")
        if own > self.read_bound:
            raise ValueError(f"the record was written under read_bound {own}, later than this reader's "
                             f"read_bound {self.read_bound}")
        seal = iso_day(self.index["seal"], "the index's seal")
        if seal < self.read_bound:
            raise ValueError(f"the record's seal {seal} is below this reader's read_bound {self.read_bound}")
        for session, day in sorted(self.dates.items()):
            if session <= self.through and day >= self.read_bound:
                raise ValueError(f"the record's session {session} is dated {day}, at or past read_bound "
                                 f"{self.read_bound}")
        opened = []
        for key in ("segments", "map_segments"):
            segments = [s for s in self.index[key] if int(s["session"]) <= self.through]
            for segment in segments:
                if int(segment["session"]) not in self.dates:
                    raise ValueError(f"the record's segment of session {segment['session']} names a session its "
                                     "index does not date")
            opened.append(segments)
        return opened

    def _dated(self, session, field):
        """Refuse a row's session the index does not date, or one dated at or past the bound."""
        day = self.dates.get(session)
        if day is None:
            raise ValueError(f"a record row names session {session} ({field}), which the index does not date")
        if day >= self.read_bound:
            raise ValueError(f"a record row names session {session} ({field}), dated {day}, at or past "
                             f"read_bound {self.read_bound}")
        return day

    def _read(self, segments, fields):
        rows = []
        for segment in segments:
            path = self.directory / segment["file"]
            raw = path.read_bytes()
            if _sha256(raw) != segment["sha256"]:
                raise ValueError(f"the record segment {path} does not match its sha256")
            for row in _arrow_rows(str(path), raw):
                for field in fields:
                    self._dated(row[field], field)
                rows.append(row)
        return rows

    def rows(self):
        """Return the joint-record rows (``a``, ``g``, ``u``, ``w``, ``appended_at``) up to ``through``."""
        return self._read(self._segments, RECORD_SESSION_FIELDS)

    def maps(self):
        """Return the map versions (``stamped_at``, ``cell``, ``values``) stamped up to ``through``."""
        return self._read(self._maps, ("stamped_at",))

    def issued_rows(self, start):
        """Return each row with origin dated on or after ``start``, joined to the map version issued at its origin.

        A row is ``{origin, cell, stamped_at, values, u}`` (the input of
        :class:`~dskit.pipeline.copula_selection.StrengthScreen`), in (origin, cell) order. A row
        with no map stamped at its origin refuses.
        """
        start = iso_day(start, "start")
        versions = {(m["stamped_at"], m["cell"]): m["values"] for m in self.maps()}
        out = []
        for row in sorted(self.rows(), key=lambda r: (r["a"], r["g"])):
            if self.dates[row["a"]] < start:
                continue
            values = versions.get((row["a"], row["g"]))
            if values is None:
                raise ValueError(f"origin {row['a']} cell {row['g']}: no map version stamped at its origin")
            out.append({"origin": row["a"], "cell": row["g"], "stamped_at": row["a"], "values": list(values),
                        "u": row["u"]})
        return out


class CopulaTermsFile:
    """The per-origin terms of a ``copula_terms`` run, read under ``read_bound``.

    Parameters
    ----------
    path : str or path
        The terms Arrow file.
    manifest : str or path
        Its manifest, holding the file's ``sha256`` and the ``read_bound`` it was written under.
    read_bound : str
        This reader's bound. Required.
    """

    DATE_FIELD = "origin_date"

    def __init__(self, path, manifest, read_bound):
        self.read_bound = _bound(read_bound)
        doc = json.loads(pathlib.Path(manifest).read_text(encoding="utf-8"))
        raw = pathlib.Path(path).read_bytes()
        if _sha256(raw) != doc.get("sha256"):
            raise ValueError(f"the sha256 of {path} is not its manifest's {doc.get('sha256')}")
        own = iso_day(doc.get("read_bound"), "the terms manifest's read_bound")
        if own > self.read_bound:
            raise ValueError(f"the terms were written under read_bound {own}, later than this reader's "
                             f"read_bound {self.read_bound}")
        rows = _arrow_rows(str(path), raw)
        for row in rows:
            day = row[self.DATE_FIELD]
            day = day.isoformat() if isinstance(day, datetime.date) else iso_day(day, self.DATE_FIELD)
            if day >= self.read_bound:
                raise ValueError(f"a terms row has origin_date {day}, at or past read_bound {self.read_bound}")
            row[self.DATE_FIELD] = day
        self._rows = rows

    def rows(self):
        """Return copies of the terms rows, ``origin_date`` as ``YYYY-MM-DD``."""
        return [dict(r) for r in self._rows]


def chain_config(base, zeta, read_bound):
    """Return a copy of the chain run config ``base`` with ``settings.zeta`` and ``boundary.read_bound`` set."""
    bound = _bound(read_bound)
    if not number_ok(zeta) or zeta < 0:
        raise ValueError(f"zeta must be a finite number >= 0, got {zeta!r}")
    doc = copy.deepcopy(base)
    doc.setdefault("settings", {})["zeta"] = zeta
    doc.setdefault("boundary", {})["read_bound"] = bound
    return doc


def terms_config(base, record_index, read_bound):
    """Return a copy of the ``copula_terms`` config ``base`` reading ``record_index`` under ``read_bound``.

    The index reference {path, sha256} goes under both ``settings.record`` and
    ``boundary.files.record``, so the launcher checks its manifest before Julia starts.
    """
    bound = _bound(read_bound)
    if not isinstance(record_index, dict) or set(record_index) != {"path", "sha256"}:
        raise ValueError("record_index must be a file reference {path, sha256}")
    doc = copy.deepcopy(base)
    doc.setdefault("settings", {})["record"] = dict(record_index)
    boundary = doc.setdefault("boundary", {})
    boundary["read_bound"] = bound
    boundary["files"] = {**(boundary.get("files") or {}), "record": dict(record_index)}
    return doc


def band_family(verdict, horizon):
    """Return the family a rank of ``horizon`` sessions uses: the verdict's inside its band, else its control."""
    if type(horizon) is not int or horizon < 0:
        raise ValueError(f"horizon must be a whole number of sessions, got {horizon!r}")
    return verdict["family"] if horizon <= verdict["band"] else verdict["control"]


class _CopulaStage(Node):
    """A copula stage over a terms file: unit sums of the declared ``term``, then :meth:`decide`.

    Params ``term`` (the column every unit sum reads) and ``blocks`` (``block_sessions``,
    ``gap_sessions``, ``blocks_per_period``); a subclass extends :attr:`_PARAMS` and checks
    its own in :meth:`_own_problems`. Input ``terms``: rows of :class:`CopulaTermsFile`. Each
    calendar quarter of ``origin_date`` is a period, its sessions the origins scored in it.
    """

    role = "transform"
    _PARAMS = ("term", "blocks")
    BLOCK_KEYS = ("block_sessions", "gap_sessions", "blocks_per_period")

    @classmethod
    def validate_params(cls, params):
        """Return the problems of ``params``: unknown or missing names, a bad term or blocks, the subclass's."""
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        missing = sorted(set(cls._PARAMS) - set(params))
        if missing:
            problems.append(f"missing required params {missing}")
        if "term" in params and (not isinstance(params["term"], str) or not params["term"]):
            problems.append("term must name the per-origin column every unit sum reads")
        blocks = params.get("blocks")
        if "blocks" in params:
            if not isinstance(blocks, dict) or set(blocks) != set(cls.BLOCK_KEYS):
                problems.append(f"blocks must hold exactly {list(cls.BLOCK_KEYS)}")
            else:
                try:
                    QuarterAlignedBlocks(**blocks, term="term")
                except ValueError as exc:
                    problems.append(str(exc))
        return problems + (cls._own_problems(params) if not missing else [])

    @classmethod
    def _own_problems(cls, params):
        """Return the subclass's own param problems (none here)."""
        return []

    def blocks(self):
        """Return the unit maker of this stage: its blocks and its term."""
        return QuarterAlignedBlocks(**self.params["blocks"], term=self.params["term"])

    @staticmethod
    def by_candidate(terms):
        """Return ``{candidate: {origin: row}}``; a candidate with an origin twice refuses."""
        out = {}
        for row in terms:
            rows = out.setdefault(row["candidate"], {})
            if row["origin"] in rows:
                raise ValueError(f"candidate {row['candidate']!r} has origin {row['origin']} twice")
            rows[row["origin"]] = row
        return out

    def units(self, terms):
        """Return the units of the terms' origins, each calendar quarter one period."""
        dated, periods = {}, {}
        for row in terms:
            if dated.setdefault(row["origin"], row["origin_date"]) != row["origin_date"]:
                raise ValueError(f"origin {row['origin']} carries two dates")
        for origin, day in dated.items():
            periods.setdefault(BoundaryWindow.quarter_name(day), []).append(origin)
        return self.blocks().plan({p: sorted(o) for p, o in periods.items()})

    def candidate_sums(self, rows, units):
        """Return the unit sums of one candidate's rows (``{origin: row}``)."""
        return self.blocks().unit_sums(rows.values(), units)

    def difference_sums(self, candidate, control, units):
        """Return the unit sums of the per-origin ``term`` of ``candidate`` minus ``control``."""
        if set(candidate) != set(control):
            raise ValueError("a comparison needs both candidates scored on the same origins")
        term = self.params["term"]
        rows = []
        for origin, row in candidate.items():
            for side in (row, control[origin]):
                if term not in side:
                    raise ValueError(f"a terms row has no {term!r} column")
            rows.append({QuarterAlignedBlocks.ORIGIN_FIELD: origin, term: row[term] - control[origin][term]})
        return self.blocks().unit_sums(rows, units)

    def run(self, ctx, inputs):
        """Hand the input ``terms`` to :meth:`decide`."""
        return self.decide(list(inputs["terms"]), ctx)

    @abstractmethod
    def decide(self, terms, ctx):
        """Return this stage's outputs from the terms rows."""


class CopulaScreen(_CopulaStage):
    """Kind ``copula-screen``: nominate a candidate on its unit sums and record every attempt.

    Extra params: ``candidates`` (``[{id, settings}]``, simplest first), ``registry`` (the
    attempt file) and ``context`` (``window``, ``epsilon``, ``band``, ``zeta``,
    ``recipe_sha256``; block, gap and term come from this node). Output ``nomination``.
    """

    outputs = ("nomination",)
    _PARAMS = _CopulaStage._PARAMS + ("candidates", "registry", "context")
    CONTEXT_KEYS = ("window", "epsilon", "band", "zeta", "recipe_sha256")

    @classmethod
    def _own_problems(cls, params):
        problems = []
        candidates = params["candidates"]
        if (not isinstance(candidates, list) or not candidates
                or any(not isinstance(c, dict) or set(c) != {"id", "settings"} for c in candidates)):
            problems.append("candidates must be a nonempty list of {id, settings}, simplest first")
        if not isinstance(params["registry"], str) or not params["registry"]:
            problems.append("registry must be the attempt file's path")
        if not isinstance(params["context"], dict) or set(params["context"]) != set(cls.CONTEXT_KEYS):
            problems.append(f"context must hold exactly {list(cls.CONTEXT_KEYS)}")
        return problems

    def decide(self, terms, ctx):
        """Return ``{nomination}`` over the listed candidates."""
        units, rows = self.units(terms), self.by_candidate(terms)
        ids = [c["id"] for c in self.params["candidates"]]
        absent = [i for i in ids if i not in rows]
        if absent:
            raise ValueError(f"the terms hold no rows of candidates {absent}")
        blocks = self.blocks()
        context = {**self.params["context"], "block": blocks.block, "gap": blocks.gap, "term": blocks.term}
        screen = NominatingScreen(AttemptRegistry(self.params["registry"]), ids)
        sums = {i: self.candidate_sums(rows[i], units) for i in ids}
        settings = {c["id"]: c["settings"] for c in self.params["candidates"]}
        return {"nomination": screen.nominate(sums, settings, context)}


class CopulaConfirm(_CopulaStage):
    """Kind ``copula-confirm``: the confirmation ladder on unit sums of differences, and its verdict.

    Extra params: ``ladder`` (``n_boot``, ``seed``, ``alpha_family``, ``resolution_factor``),
    ``comparisons`` (``[{key, candidate, control}]``, the gate first), ``ledger`` (``path``,
    ``family``), ``lineage_overlap``, ``verdict`` (the verdict file's path) and ``band``.
    Each key is tested by :class:`~dskit.pipeline.blocked_comparison.BlockedComparison`.
    Output ``verdict``.
    """

    outputs = ("verdict",)
    _PARAMS = _CopulaStage._PARAMS + ("ladder", "comparisons", "ledger", "lineage_overlap", "verdict", "band")
    LADDER_KEYS = ("n_boot", "seed", "alpha_family", "resolution_factor")

    @classmethod
    def _own_problems(cls, params):
        problems = []
        if not isinstance(params["ladder"], dict) or set(params["ladder"]) != set(cls.LADDER_KEYS):
            problems.append(f"ladder must hold exactly {list(cls.LADDER_KEYS)}")
        comparisons = params["comparisons"]
        if (not isinstance(comparisons, list) or not comparisons
                or any(not isinstance(c, dict) or set(c) != {"key", "candidate", "control"} for c in comparisons)):
            problems.append("comparisons must be a nonempty list of {key, candidate, control}, the gate first")
        if not isinstance(params["ledger"], dict) or set(params["ledger"]) != {"path", "family"}:
            problems.append("ledger must hold exactly path and family")
        if not isinstance(params["verdict"], str) or not params["verdict"]:
            problems.append("verdict must be the verdict file's path")
        try:
            ConfirmationLadder.checked_lineage(params["lineage_overlap"])
        except ValueError as exc:
            problems.append(str(exc))
        return problems

    def decide(self, terms, ctx):
        """Return ``{verdict}``: the ledger prepared, the keys tested in order, the verdict written."""
        units, rows = self.units(terms), self.by_candidate(terms)
        comparisons = self.params["comparisons"]
        keys = [c["key"] for c in comparisons]
        named = {c["key"]: (c["candidate"], c["control"]) for c in comparisons}
        absent = sorted({name for pair in named.values() for name in pair} - set(rows))
        if absent:
            raise ValueError(f"the terms hold no rows of candidates {absent}")
        test = BlockedComparison(**self.params["ladder"], keys=keys)
        ledger = self.params["ledger"]
        ladder = ConfirmationLadder(ledger["path"], ledger["family"], keys, self.params["ladder"]["alpha_family"],
                                    self.params["lineage_overlap"], named, self.params["band"])

        def test_key(key):
            candidate, control = named[key]
            return test.test(self.difference_sums(rows[candidate], rows[control], units), key)

        results = ladder.run(test_key)
        verdict = ladder.verdict(results, self.params["lineage_overlap"], self.params["term"], self.params["verdict"])
        return {"verdict": verdict}


#: The pack's kinds; registered only by an explicit ``registry.register`` (never at import).
NODE_KINDS = (("copula-screen", CopulaScreen), ("copula-confirm", CopulaConfirm))
