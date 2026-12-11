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
* :class:`CopulaDrawsFile` reads a ``copula_scenarios`` table (the draws or the dispersion) after
  the same check, and after its candidate and record match what the caller expects.

The stage nodes build every unit sum through
:class:`~dskit.pipeline.blocked_comparison.QuarterAlignedBlocks` with the declared ``term`` and
nothing else: :class:`CopulaScreen` (kind ``copula-screen``) nominates, :class:`CopulaConfirm`
(kind ``copula-confirm``) runs the confirmation ladder and writes its verdict.
:func:`chain_config` and :func:`terms_config` build run configs with a required read bound;
:func:`band_family` applies a verdict to one rank. pyarrow is imported inside the readers only.
"""

from __future__ import annotations

import bisect
import copy
import datetime
import hashlib
import json
import math
import os
import pathlib
import shutil
import uuid
from abc import abstractmethod

from dskit.pipeline.attempts import AttemptRegistry
from dskit.pipeline.blocked_comparison import BlockedComparison, QuarterAlignedBlocks
from dskit.pipeline.copula_selection import ConfirmationLadder, NominatingScreen
from dskit.pipeline.libs.boundary_writer import BoundaryWindow, SessionCalendar, iso_day, sealed_day
from dskit.pipeline.libs.parquet import write_arrow_file
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL
from dskit.pipeline.node import Node, reject_unknown_params
from dskit.pipeline.ordering import average_ranks
from dskit.pipeline.records import number_ok, price_ok
from dskit.pipeline.stages import is_sha256hex

__all__ = ["ChainRecordFile", "CopulaConfirm", "CopulaDrawsFile", "CopulaScreen", "CopulaTermsFile", "NODE_KINDS",
           "RankRecord", "band_family", "chain_config", "terms_config"]

#: The table a record index names (DskitChain's RECORD_TABLE; pinned by a test against record.jl).
RECORD_TABLE = "joint_record"
#: The columns of a record row that name a session: the origin and the appending cutoff.
RECORD_SESSION_FIELDS = ("a", "appended_at")
#: The index file of a record directory (DskitChain's RECORD_INDEX; pinned by a test against record.jl).
RECORD_INDEX = "index.json"
#: The joint-record segment written at a session (DskitChain's ``write_segments!``; pinned by a test).
RECORD_SEGMENT = "record-{session}.arrow"


def _bound(read_bound):
    """Return ``read_bound`` as a date string at most DEVELOPMENT_SEAL; a missing one refuses."""
    if read_bound is None:
        raise ValueError("read_bound is required: every copula config and reader carries one")
    return sealed_day(read_bound, "read_bound")


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _verified(path, manifest, read_bound):
    """Return ``(manifest document, file bytes)`` of a task table, after its sha256 and read_bound pass.

    The one check every reader of a ``copula_terms`` or ``copula_scenarios`` table applies: the
    file's sha256 is its manifest's, and the manifest's read_bound is not later than ``read_bound``.
    """
    bound = _bound(read_bound)
    doc = json.loads(pathlib.Path(manifest).read_text(encoding="utf-8"))
    raw = pathlib.Path(path).read_bytes()
    if _sha256(raw) != doc.get("sha256"):
        raise ValueError(f"the sha256 of {path} is not its manifest's {doc.get('sha256')}")
    own = iso_day(doc.get("read_bound"), f"the {doc.get('table')} manifest's read_bound")
    if own > bound:
        raise ValueError(f"{path} was written under read_bound {own}, later than this reader's read_bound {bound}")
    return doc, raw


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
        _, raw = _verified(path, manifest, self.read_bound)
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


class CopulaDrawsFile:
    """One table of a ``copula_scenarios`` run, ``copula_draws`` or ``copula_dispersion``, read under ``read_bound``.

    After the check :class:`CopulaTermsFile` applies (sha256, the manifest's read_bound), the
    manifest must name the expected ``candidate`` and ``record_sha256`` (the record index the fit
    read), the rows must be the manifest's ``cells`` in order, and every row must hold ``count``
    uniforms strictly inside (0, 1) (draws) or one finite value per cell (dispersion).

    Parameters
    ----------
    path, manifest : str or path
        The Arrow table and its manifest.
    read_bound : str
        This reader's bound. Required.
    candidate : str
        The candidate id the run must have fit.
    record_sha256 : str
        The sha256 of the record index the run must have read.

    Attributes
    ----------
    table : str
        ``copula_draws`` or ``copula_dispersion``.
    coordinates : list of str
        The rows' coordinates (the manifest's ``cells``).
    matrix : numpy.ndarray
        One row per coordinate: its uniforms (count columns) or its dispersion row (one per cell).
    manifest : dict
        The manifest document.
    """

    #: The tables this reader accepts -> the list column each holds (DskitChain's ``matrix_columns``).
    TABLES = {"copula_draws": "uniforms", "copula_dispersion": "values"}

    def __init__(self, path, manifest, read_bound, candidate, record_sha256):
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        self.read_bound = _bound(read_bound)
        doc, raw = _verified(path, manifest, self.read_bound)
        table = doc.get("table")
        if table not in self.TABLES:
            raise ValueError(f"{manifest} names table {table!r}, not one of {sorted(self.TABLES)}")
        if doc.get("candidate") != candidate:
            raise ValueError(f"{manifest} holds candidate {doc.get('candidate')!r}, not the expected {candidate!r}")
        if doc.get("record_index_sha256") != record_sha256:
            raise ValueError(f"{manifest} was fit on record {doc.get('record_index_sha256')}, not the expected "
                             f"{record_sha256}")
        cells = doc.get("cells")
        try:
            data = pa.ipc.open_file(pa.BufferReader(raw)).read_all()
        except pa.ArrowInvalid as exc:
            raise ValueError(f"{path} is not an Arrow IPC file: {exc}") from exc
        coordinates = data.column("coordinate").to_pylist()
        if not isinstance(cells, list) or coordinates != cells:
            raise ValueError(f"{path} holds coordinates {coordinates[:5]}..., not the manifest's cells in order")
        column = data.column(self.TABLES[table]).combine_chunks()
        width = doc.get("count") if table == "copula_draws" else len(cells)
        if type(width) is not int or width < 1:
            raise ValueError(f"{manifest}: count must be a whole number >= 1, got {width!r}")
        lengths = pc.list_value_length(column)
        if column.null_count or lengths.null_count or column.flatten().null_count:
            raise ValueError(f"{path} holds a null row or value")
        if not np.all(lengths.to_numpy() == width):
            raise ValueError(f"{path}: every row must hold {width} values (length != {width})")
        matrix = column.flatten().to_numpy(zero_copy_only=False).astype(float).reshape(len(cells), width)
        if table == "copula_draws" and not np.all((matrix > 0) & (matrix < 1)):
            raise ValueError(f"{path}: every uniform must lie strictly inside (0, 1)")
        if not np.all(np.isfinite(matrix)):
            raise ValueError(f"{path}: every value must be finite")
        self.table, self.coordinates, self.matrix, self.manifest = table, list(cells), matrix, doc

    def by_coordinate(self):
        """Return ``{coordinate: its row}`` (views of :attr:`matrix`)."""
        return {c: self.matrix[i] for i, c in enumerate(self.coordinates)}


class RankRecord:
    """A joint record of mid-ranked daily log returns, in DskitChain's record layout (ADR-0331 amendment 2).

    Writes what ``record.jl`` ``read_record``/``check_record`` and :class:`ChainRecordFile` read,
    so ``copula_terms`` fits it unchanged. Params (:attr:`_PARAMS`, every one required):

    * ``cells``: the entities, in roster order.
    * ``start``, ``train_before``, ``score_before``: values are dated in [start, score_before);
      returns dated before ``train_before`` are training returns, the rest held out.
      ``start < train_before <= score_before <= DEVELOPMENT_SEAL``; the record's read_bound is
      ``score_before``.
    * ``min_history``: the fewest training returns of a roster cell, and of a score pair.
    * ``session_quorum``: a date is a session when at least this share of the cells live on it
      (between their first and last value; training values only on a training date) have one on it.
    * ``config_hash``, ``declaration_hash``: the build's identity, written into the index.

    A row (a, g, u, w, appended_at) is the return of roster cell ``g`` at session ``a``, known
    at ``appended_at = a``; ``u = w`` is its mid-rank: within the cell's training returns on a
    training day, within the frozen training returns plus that one day on a held-out day.
    Nothing is filled: a return needs a value at its session and the previous one.
    """

    _PARAMS = ("cells", "start", "train_before", "score_before", "min_history", "session_quorum",
               "config_hash", "declaration_hash")

    def __init__(self, params):
        problems = []
        if not isinstance(params, dict):
            raise ValueError("RankRecord params must be an object")
        reject_unknown_params(problems, params, self._PARAMS)
        missing = [name for name in self._PARAMS if name not in params]
        if missing:
            problems.append(f"missing required params {missing}")
        if problems:
            raise ValueError("RankRecord: " + "; ".join(problems))
        cells = params["cells"]
        if (not isinstance(cells, list) or not cells or not all(isinstance(c, str) and c for c in cells)
                or len(set(cells)) != len(cells)):
            raise ValueError("RankRecord: cells must be a non-empty list of distinct names")
        start = iso_day(params["start"], "start")
        train_before = iso_day(params["train_before"], "train_before")
        score_before = _bound(params["score_before"])
        if not start < train_before <= score_before:
            raise ValueError(f"RankRecord needs start < train_before <= score_before, got {start}, "
                             f"{train_before}, {score_before}")
        history, quorum = params["min_history"], params["session_quorum"]
        if type(history) is not int or history < 2:
            raise ValueError(f"RankRecord: min_history must be a whole number >= 2, got {history!r}")
        if not number_ok(quorum) or not 0 < quorum <= 1:
            raise ValueError(f"RankRecord: session_quorum must be a number in (0, 1], got {quorum!r}")
        for name in ("config_hash", "declaration_hash"):
            if not is_sha256hex(params[name]):
                raise ValueError(f"RankRecord: {name} must be a lowercase sha256 hex string")
        self.params = {**copy.deepcopy(params), "start": start, "train_before": train_before,
                       "score_before": score_before}

    def write(self, target, values):
        """Write the record directory ``target`` from ``values``; return what it holds and what it left out.

        ``values`` maps each entity to its (ISO date, value) pairs in increasing date order.
        Returns ``{record: {path, sha256}, roster, score_pairs, absent: {entity: reason},
        off_calendar: {entity: [dates]}, lost_returns: {entity: count}}`` (the last two list only
        entities with something dropped or lost). Every refusal comes before anything is
        written; ``target`` appears whole or not at all.
        """
        target = pathlib.Path(target)
        if os.path.lexists(target):
            raise ValueError(f"the record target {target} exists: a record is written once")
        series = self._checked(values)
        calendar = self._calendar(series)
        returns, off_calendar, lost = {}, {}, {}
        for cell, points in series.items():
            returns[cell], dropped, lost_count = self._returns(points, calendar)
            if dropped:
                off_calendar[cell] = dropped
            if lost_count:
                lost[cell] = lost_count
        train = self.params["train_before"]
        training = {cell: {s: r for s, r in by_session.items() if calendar.date_of(s) < train}
                    for cell, by_session in returns.items()}
        roster, absent = [], {}
        for cell in self.params["cells"]:
            count = len(training.get(cell, {}))
            if not series.get(cell):
                absent[cell] = "no values"
            elif count < self.params["min_history"]:
                absent[cell] = f"{count} training returns, below min_history {self.params['min_history']}"
            else:
                roster.append(cell)
        if len(roster) < 2:
            raise ValueError(f"the roster holds {len(roster)} cells, fewer than 2: absent {absent}")
        rows = self._rows(roster, returns, training)
        record = self._commit(target, calendar, roster, rows)
        return {"record": record, "roster": roster, "score_pairs": self._score_pairs(roster, training),
                "absent": absent, "off_calendar": off_calendar, "lost_returns": lost}

    def _checked(self, values):
        """Return ``{cell: [(date, value)]}`` after the input refusals of the matrix."""
        if not isinstance(values, dict):
            raise ValueError("values must map each entity to its (date, value) pairs")
        start, end = self.params["start"], self.params["score_before"]
        out = {}
        for entity, points in values.items():
            if entity not in self.params["cells"]:
                raise ValueError(f"values name entity {entity!r}, which is not in cells")
            checked = []
            for point in points:
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise ValueError(f"{entity}: each value is a (date, value) pair, got {point!r}")
                day = iso_day(point[0], f"{entity}'s date")
                if not start <= day < end:
                    raise ValueError(f"{entity}: date {day} is outside [{start}, {end})")
                if not price_ok(point[1]):
                    raise ValueError(f"{entity} on {day}: the value must be a finite, positive number, "
                                     f"got {point[1]!r}")
                if checked and day == checked[-1][0]:
                    raise ValueError(f"{entity} has date {day} twice")
                if checked and day < checked[-1][0]:
                    raise ValueError(f"{entity}: dates must be increasing, {day} follows {checked[-1][0]}")
                checked.append((day, point[1]))
            out[entity] = checked
        return out

    def _calendar(self, series):
        """Return the sessions: dates on which at least ``session_quorum`` of the cells live on that date have a value.

        A cell is live on a date between its first and last value. On a training date (before
        ``train_before``) only training values count, so no held-out value moves a training session.
        """
        train, quorum = self.params["train_before"], self.params["session_quorum"]
        counts = {}
        for points in series.values():
            for day, _ in points:
                counts[day] = counts.get(day, 0) + 1
        spans = {True: self._spans(series, train), False: self._spans(series, None)}
        dates = sorted(day for day, count in counts.items()
                       if count >= quorum * self._live(spans[day < train], day))
        if not dates:
            raise ValueError("the values date no session")
        return SessionCalendar(dates, self.params["score_before"])

    @staticmethod
    def _spans(series, before):
        """Return the sorted first and last dates of each cell's values (those before ``before``, if given)."""
        firsts, lasts = [], []
        for points in series.values():
            days = [day for day, _ in points if before is None or day < before]
            if days:
                firsts.append(days[0])
                lasts.append(days[-1])
        return sorted(firsts), sorted(lasts)

    @staticmethod
    def _live(spans, day):
        """Return how many cells of ``spans`` are live on ``day``: first <= day <= last."""
        firsts, lasts = spans
        return bisect.bisect_right(firsts, day) - bisect.bisect_left(lasts, day)

    @staticmethod
    def _returns(points, calendar):
        """Return ``({session: log return}, off-calendar dates, returns lost to gaps)`` of one cell."""
        held, dropped = {}, []
        for day, value in points:
            try:
                held[calendar.session_of(day)] = value
            except ValueError:
                dropped.append(day)
        out, lost = {}, 0
        if held:
            for session in range(min(held) + 1, max(held) + 1):
                if session in held and session - 1 in held:
                    out[session] = math.log(held[session] / held[session - 1])
                else:
                    lost += 1
        return out, dropped, lost

    @staticmethod
    def training_ranks(sample):
        """Return the mid-rank of each value of ``sample`` within it: (r - 0.5) / n, r its ``average_ranks`` rank.

        The record's rank rule on a training sample, public so a reader of other returns of the same
        cells (the child's horizon table) ranks them by this rule and no other.
        """
        sample = list(sample)
        if not sample:
            raise ValueError("training_ranks needs a non-empty sample")
        return [(r - 0.5) / len(sample) for r in average_ranks(sample)]

    @staticmethod
    def _held_out_rank(training_sorted, y):
        """Return the mid-rank of ``y`` in the frozen training sample plus ``y``: (below + equal/2 + 1/2) / (n + 1)."""
        below = bisect.bisect_left(training_sorted, y)
        equal = bisect.bisect_right(training_sorted, y) - below
        return (below + 0.5 * equal + 0.5) / (len(training_sorted) + 1)

    @classmethod
    def _rows(cls, roster, returns, training):
        """Return the rows ``{session: [(g, rank)]}``: training mid-ranks, held-out ranks on the frozen sample."""
        rows = {}
        for g, cell in enumerate(roster, 1):
            sessions = list(training[cell])
            sample = [training[cell][s] for s in sessions]
            ranks = dict(zip(sessions, cls.training_ranks(sample)))
            frozen = sorted(sample)
            for session, value in returns[cell].items():
                rank = ranks[session] if session in ranks else cls._held_out_rank(frozen, value)
                rows.setdefault(session, []).append((g, rank))
        return rows

    def _score_pairs(self, roster, training):
        """Return the roster pairs with at least ``min_history`` shared training returns, in roster order."""
        masks = [sum(1 << s for s in training[cell]) for cell in roster]
        need = self.params["min_history"]
        return [[roster[i], roster[j]] for i in range(len(roster)) for j in range(i + 1, len(roster))
                if (masks[i] & masks[j]).bit_count() >= need]

    def _index(self, calendar, roster, segments):
        """Return the record index document: every key of DskitChain's ``index_doc``."""
        dates = calendar.dates
        return {"table": RECORD_TABLE, "config_hash": self.params["config_hash"],
                "declaration_hash": self.params["declaration_hash"], "read_bound": self.params["score_before"],
                "seal": DEVELOPMENT_SEAL, "cells": list(roster), "date_range": {"min": dates[0], "max": dates[-1]},
                "sessions": [{"session": s, "date": d} for s, d in enumerate(dates, 1)],
                "segments": segments, "map_segments": []}

    def _commit(self, target, calendar, roster, rows):
        """Write segments then the index into a temporary sibling, rename it to ``target``; return {path, sha256}."""
        import pyarrow as pa

        schema = pa.schema([("a", pa.int64()), ("g", pa.int64()), ("u", pa.float64()), ("w", pa.float64()),
                            ("appended_at", pa.int64())])
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.parent / f".{target.name}-{uuid.uuid4().hex}.partial"
        staging.mkdir()  # not mkdtemp: its 0700 would survive the rename; this follows the umask
        try:
            segments = []
            for session in sorted(rows):
                new = sorted(rows[session])
                columns = {"a": [session] * len(new), "g": [g for g, _ in new], "u": [r for _, r in new],
                           "w": [r for _, r in new], "appended_at": [session] * len(new)}
                file = RECORD_SEGMENT.format(session=session)
                sha = write_arrow_file(str(staging / file), pa.table(columns, schema=schema))
                segments.append({"session": session, "file": file, "sha256": sha, "rows": len(new)})
            raw = json.dumps(self._index(calendar, roster, segments), sort_keys=True).encode("utf-8")
            (staging / RECORD_INDEX).write_bytes(raw)
            os.rename(staging, target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return {"path": str(target / RECORD_INDEX), "sha256": _sha256(raw)}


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
