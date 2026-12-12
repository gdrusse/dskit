"""The run of one scored year of the Path A0014 joint-scenario test (ADR-0331 amendment 2, decision 3).

:class:`JointRunPlan` reads one per-year JSON (``configs/joint-scenarios-w<u>.json``) and is the one
owner that composes its sections into constructor params: each section is the params tuple of the
class it feeds, less what the year fills in (the session window, the depth history's end, the join's
read bounds, the one seed). It names the year's forward quarterly folds, composes each
``RankRecord``'s params, the candidate grid, the generated ``copula_terms`` and ``copula_scenarios``
configs, the nomination over folds and the three arms.

:class:`DailyCloses` reads the registered per-stock closes through ``DateBoundedParquet``, bounded
at each record's ``score_before``, and refuses an uncleared split-sized move. :class:`HorizonTable`
measures the horizon table A0014 requires reported (never applied). :class:`JointYear` runs a
whole scored year from its JSON (or one fold, timed, as the pilot); ``python -m
index_options.joint_runs`` is its command line. Julia starts only through ``JuliaRun``.
"""

import copy
import datetime
import fnmatch
import hashlib
import json
import math
import pathlib
import sys
import shutil
import time

from dskit.pipeline.attempts import AttemptRegistry
from dskit.pipeline.base import NON_IDENTITY_SECTIONS, value_hash
from dskit.pipeline.copula_selection import NominatingScreen
from dskit.pipeline.libs.boundary_writer import BoundaryWindow, iso_day, sealed_day
from dskit.pipeline.libs.copula import CopulaDrawsFile, CopulaTermsFile, RankRecord, terms_config
from dskit.pipeline.libs.jump import JULIA_EXECUTABLE, JuliaRun
from dskit.pipeline.libs.parquet import DateBoundedParquet
from dskit.pipeline.records import json_pointer, number_ok
from dskit.pipeline.stages import is_sha256hex
from index_options.datafiles import DataFiles
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin, SnapshotPicker,
                                        SnapshotScores, _checked)

__all__ = ["DailyCloses", "HorizonTable", "JointRunPlan", "JointYear"]

#: The key every section may carry as documentation; it never reaches a constructor.
_NOTES = "notes"
#: The child directory: the per-year JSON's relative paths (registrations, regimes) start here.
_CHILD = pathlib.Path(__file__).resolve().parents[1]
#: The repository root: ``julia.project`` is relative to it.
_REPO = _CHILD.parents[1]
#: The three arms the plan builds; ``scores.arms`` must name exactly these (a runtime refusal pins the two).
_ARMS = ("t", "gaussian", "independence")
#: The table and manifest names ``copula_terms`` and ``copula_scenarios`` write (DskitChain's tables).
_TERMS, _DRAWS, _DISPERSION = "copula_terms", "copula_draws", "copula_dispersion"
#: The Julia task the final fit of each arm runs (DskitChain's ``copula_scenarios``).
_SCENARIOS = "copula_scenarios"
#: The optional ``ranks`` key of the trailing rank window (ADR-0331 amendment 5); never a RankRecord param.
_TRAILING = "trailing_days"


def _plain(section):
    """Return a deep copy of ``section`` without its ``notes``."""
    return {k: copy.deepcopy(v) for k, v in section.items() if k != _NOTES}


def _bounded(path, columns, bounds):
    """Return ``columns`` of the Parquet file at ``path`` read under ``bounds``; a date column the scan cannot bound refuses.

    ``DateBoundedParquet`` pushes ``bounds`` into the Arrow scan; a projected date column it
    cannot bound refuses before a row is decoded.
    """
    reader = DateBoundedParquet(str(path), columns, bounds)
    open_dates = reader.unbounded_dates()
    if open_dates:
        raise ValueError(f"{path}: the scan cannot bound the date column(s) {open_dates}")
    return reader.read()


def _store_members(section, owner):
    """Return ``{member: path}`` of a registered store section, the snapshot pin required.

    The member name is what the registration's one ``include`` pattern matches at its one ``*``
    (``*.parquet`` -> the stock, ``symbol=*/part-0.parquet`` -> the symbol).
    """
    if not is_sha256hex(section.get("snapshot")):
        raise ValueError(f"{owner}: snapshot must be the acquired manifest sha256 (acquire first), got "
                         f"{section.get('snapshot')!r}")
    registration = json.loads((_CHILD / section["registration"]).read_text(encoding="utf-8"))
    include = registration.get("include")
    if not isinstance(include, list) or len(include) != 1 or include[0].count("*") != 1:
        raise ValueError(f"{owner}: the registration must include exactly one pattern with one '*', got {include!r}")
    head, tail = include[0].split("*")
    tree = DataFiles(section["root"]).tree({"source": section["source"], "stream": section["stream"],
                                            "manifest_sha256": section["snapshot"]})
    members = {}
    for rel in tree.relpaths():
        if fnmatch.fnmatchcase(rel, include[0]):
            members[rel[len(head):len(rel) - len(tail)]] = tree.path(rel)
    return members, registration


class DailyCloses:
    """The registered daily closes, one Parquet file per stock, read bounded at a record's ``score_before``.

    Each file is read through ``DateBoundedParquet`` with ``{date_column: {start, end_before}}``
    pushed into the Arrow scan; a projected column the scan cannot bound refuses before a row is
    decoded. A one-day ``|ln(close_t / close_prev)|`` above ``split_check`` refuses naming the stock
    and date, unless ``cleared_moves`` lists that stock and date with the owner's note. Nothing is
    filled: a null close or a repeated date refuses.

    Params (:attr:`_PARAMS`, all required): the per-year JSON's ``closes`` section (``registration``,
    ``root``, ``source``, ``stream``, ``snapshot``, ``date_column``, ``close_column``, ``basis``,
    ``split_check``, ``cleared_moves`` [{stock, date, note}], ``excluded_series`` {path, sha256,
    name_column, rule}) plus ``start`` (``ranks.start``).
    """

    _PARAMS = ("registration", "root", "source", "stream", "snapshot", "date_column", "close_column", "basis",
               "split_check", "cleared_moves", "excluded_series", "start")

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        for name in ("registration", "root", "source", "stream", "date_column", "close_column", "basis"):
            if not isinstance(p[name], str) or not p[name]:
                raise ValueError(f"{owner}: {name} must be a non-empty string")
        if p["date_column"] == p["close_column"]:
            raise ValueError(f"{owner}: date_column and close_column must differ")
        if not number_ok(p["split_check"]) or not p["split_check"] > 0:
            raise ValueError(f"{owner}: split_check must be a positive number, got {p['split_check']!r}")
        cleared = p["cleared_moves"]
        if not isinstance(cleared, list) or not all(
                isinstance(c, dict) and set(c) == {"stock", "date", "note"} and isinstance(c["stock"], str)
                and isinstance(c["note"], str) and c["note"].strip() for c in cleared):
            raise ValueError(f"{owner}: cleared_moves must list {{stock, date, note}} objects with the owner's note")
        self.cleared = {(c["stock"], iso_day(c["date"], f"{owner}: cleared_moves date")) for c in cleared}
        series = p["excluded_series"]
        if (not isinstance(series, dict) or not {"path", "sha256", "name_column"} <= set(series)
                or not is_sha256hex(series["sha256"]) or not isinstance(series["name_column"], str)
                or not series["name_column"]):
            raise ValueError(f"{owner}: excluded_series must be a pinned file {{path, sha256, name_column, ...}}")
        self.start = iso_day(p["start"], f"{owner}: start")
        self.params = p

    def excluded(self):
        """Return the excluded series, sorted: the registration's ``exclude`` names, equal to the pinned list's.

        The list's sha256 must pass; then only its ``name_column`` is converted (its dated columns
        are never decoded) and its distinct names must be exactly the registration's ``exclude``
        names, which keep those files out of the store. Any difference refuses, naming both sides.
        """
        import pyarrow as pa
        import pyarrow.csv as pacsv

        series = self.params["excluded_series"]
        raw = pathlib.Path(series["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != series["sha256"]:
            raise ValueError(f"{series['path']} does not match its pinned sha256 {series['sha256']}")
        column = series["name_column"]
        listed = pacsv.read_csv(pa.BufferReader(raw), convert_options=pacsv.ConvertOptions(
            include_columns=[column], column_types={column: pa.string()})).column(column).to_pylist()
        if not all(isinstance(name, str) and name for name in listed):
            raise ValueError(f"{series['path']}: excluded_series.name_column {column!r} holds an empty name")
        registration = json.loads((_CHILD / self.params["registration"]).read_text(encoding="utf-8"))
        include = registration.get("include") or [""]
        head, _, tail = include[0].partition("*")
        registered = {name[len(head):len(name) - len(tail)] for name in registration.get("exclude", [])}
        if registered != set(listed):
            raise ValueError(f"excluded_series {series['path']} and the registration's exclude disagree: only "
                             f"listed {sorted(set(listed) - registered)}, only in the registration "
                             f"{sorted(registered - set(listed))}")
        return sorted(registered)

    def members(self):
        """Return ``{stock: path}`` of the pinned snapshot; an excluded series held by the store refuses."""
        members, _ = _store_members(self.params, type(self).__name__)
        held = sorted(set(members) & set(self.excluded()))
        if held:
            raise ValueError(f"the closes store holds excluded series {held}")
        return members

    def read(self, members, cells, end_before):
        """Return ``({stock: [(ISO date, close)]}, missing)`` for ``cells``, every date in [start, end_before).

        ``missing`` lists, sorted, the cells with no member; they are absent from every record.
        """
        end_before = sealed_day(end_before, "end_before")
        date, close = self.params["date_column"], self.params["close_column"]
        values, missing = {}, []
        for stock in cells:
            if stock not in members:
                missing.append(stock)
                continue
            table = _bounded(members[stock], [date, close],
                             {date: {"start": self.start, "end_before": end_before}}).to_pydict()
            values[stock] = self._series(stock, table[date], table[close])
        return values, sorted(missing)

    def _series(self, stock, dates, closes):
        """Return one stock's (date, close) pairs in date order after the null, repeat and split refusals."""
        pairs = []
        for day, value in zip(dates, closes):
            day = iso_day(day, f"{stock} date")
            if not number_ok(value) or value <= 0:
                raise ValueError(f"{stock} on {day}: the close must be a positive number, got {value!r}")
            pairs.append((day, float(value)))
        pairs.sort()
        for (prev_day, prev), (day, value) in zip(pairs, pairs[1:]):
            if day == prev_day:
                raise ValueError(f"{stock} has date {day} twice")
            move = abs(math.log(value / prev))
            if move > self.params["split_check"] and (stock, day) not in self.cleared:
                raise ValueError(f"{stock} on {day}: |ln return| {move:.4f} exceeds split_check "
                                 f"{self.params['split_check']:.4f} and is not in cleared_moves (the owner clears "
                                 "a move, never the agent)")
        return pairs


def _sign_rho(concordance, count):
    """Return the sign estimator's correlation sin(pi/2 * c / N), or None when ``count`` is 0.

    DskitCopulas ``_dispersion`` owns this formula (with no pseudocount); Python cannot call it, so
    ``test_joint_runs`` pins this one line to ``fit_copula``'s dispersion through Julia.
    """
    return math.sin(math.pi / 2 * concordance / count) if count else None


class HorizonTable:
    """The measured horizon table A0014 requires reported beside the square-root rule, never applied.

    For each pair of horizons (h, h') among the one-day baseline and ``trading_days`` (one per
    snapshot range), every training session t starts two overlapping windows, ln(S[t+h]/S[t]) and
    ln(S[t+h']/S[t]), over the sessions of the final record. A window exists only when both its
    ends have a close (nothing filled). Each stock's windows of one horizon are ranked by
    ``RankRecord.training_ranks`` and signed above or below one half, as DskitCopulas signs ranks;
    concordance and counts are pooled over every stock pair (n != m) and, separately, over each
    stock with itself, and turned into a correlation by the sign estimator (:func:`_sign_rho`).
    The rule says ``same_stock`` = sqrt(h/h') and ``cross_over_daily`` = sqrt(h/h').

    Params (:attr:`_PARAMS`): ``trading_days`` (label -> whole trading days >= 1).
    """

    _PARAMS = ("trading_days",)
    #: The label of the one-day baseline row; no range may take it.
    DAILY = "1-day"

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        days = p["trading_days"]
        if (not isinstance(days, dict) or not days or self.DAILY in days
                or not all(type(h) is int and h >= 1 for h in days.values())):
            raise ValueError(f"{owner}: trading_days must map labels (not {self.DAILY!r}) to whole trading days >= 1")
        self.horizons = {self.DAILY: 1, **days}

    def measure(self, sessions, values, cells):
        """Return the table over ``sessions`` (ISO, ascending) for ``cells``' ``values`` ({cell: [(date, close)]})."""
        import numpy as np

        sessions = [iso_day(d, "session") for d in sessions]
        if any(a >= b for a, b in zip(sessions, sessions[1:])):
            raise ValueError("sessions must be strictly increasing")
        index = {d: i for i, d in enumerate(sessions)}
        prices = np.full((len(sessions), len(cells)), np.nan)
        for j, cell in enumerate(cells):
            for day, value in values.get(cell, ()):
                if day in index:
                    prices[index[day], j] = math.log(value)
        signs = {label: self._signs(prices, h) for label, h in self.horizons.items()}
        labels = list(self.horizons)
        pooled = {}
        for i, a in enumerate(labels):
            for b in labels[i:]:
                pooled[(a, b)] = self._pooled(signs[a], signs[b])
        daily = _sign_rho(*pooled[(self.DAILY, self.DAILY)]["cross"])
        rows = []
        for (a, b), counts in pooled.items():
            short, long_ = sorted((self.horizons[a], self.horizons[b]))
            cross = _sign_rho(*counts["cross"])
            rows.append({"a": a, "b": b, "h_a": self.horizons[a], "h_b": self.horizons[b],
                         "rule": math.sqrt(short / long_), "same_stock": _sign_rho(*counts["same"]),
                         "cross_stock": cross,
                         "cross_over_daily": None if cross is None or not daily else cross / daily,
                         "windows_same": counts["same"][1], "windows_cross": counts["cross"][1]})
        return {"sessions": len(sessions), "cells": len(cells), "first": sessions[0] if sessions else None,
                "last": sessions[-1] if sessions else None, "daily_cross_stock": daily, "rows": rows}

    @staticmethod
    def _signs(prices, h):
        """Return (signs, observed) of the h-session windows starting at each session: +1 above the stock's median."""
        import numpy as np

        signs = np.zeros(prices.shape)
        windows = prices[h:] - prices[:-h] if h < len(prices) else np.empty((0, prices.shape[1]))
        for j in range(prices.shape[1]):
            seen = np.flatnonzero(~np.isnan(windows[:, j]))
            if seen.size:
                ranks = np.asarray(RankRecord.training_ranks(windows[seen, j].tolist()))
                signs[seen, j] = np.where(ranks > 0.5, 1.0, -1.0)
        return signs, signs != 0

    @staticmethod
    def _pooled(a, b):
        """Return {cross: (c, N) over stock pairs n != m, same: (c, N) over each stock with itself}."""
        (sa, oa), (sb, ob) = a, b
        same_c, same_n = float((sa * sb).sum()), int((oa & ob).sum())
        all_c = float((sa.sum(axis=1) * sb.sum(axis=1)).sum())
        all_n = int((oa.sum(axis=1) * ob.sum(axis=1)).sum())
        return {"cross": (all_c - same_c, all_n - same_n), "same": (same_c, same_n)}


class JointRunPlan:
    """One scored year's plan, composed from its per-year JSON document.

    Parameters
    ----------
    doc : dict
        The parsed per-year document. Copied; never mutated.
    """

    #: The sections this plan reads; each must be an object.
    _SECTIONS = ("year", "ranks", "folds", "layout", "snapshots", "depth", "scores", "pairs", "join", "closes",
                 "candidates", "exceedance", "selection", "scenarios", "julia", "predictions", "dataset",
                 "regimes", "horizons")

    def __init__(self, doc):
        if not isinstance(doc, dict):
            raise ValueError("JointRunPlan: the document must be an object")
        missing = [s for s in self._SECTIONS if not isinstance(doc.get(s), dict)]
        if missing:
            raise ValueError(f"JointRunPlan: missing or non-object sections {missing}")
        if type(doc.get("seed")) is not int:
            raise ValueError(f"JointRunPlan: seed must be an integer, got {doc.get('seed')!r}")
        self.doc = copy.deepcopy(doc)
        start = sealed_day(doc["year"].get("start"), "year.start")
        before = sealed_day(doc["year"].get("before"), "year.before")
        if start[4:] != "-01-01" or before != f"{int(start[:4]) + 1}-01-01":
            raise ValueError(f"JointRunPlan: year must be one calendar year [YYYY-01-01, YYYY+1-01-01), "
                             f"got [{start}, {before})")
        bound = sealed_day(doc["snapshots"].get("outcome_bound"), "snapshots.outcome_bound")
        if bound < before:
            raise ValueError(f"JointRunPlan: snapshots.outcome_bound {bound} is before year.before {before}")
        first = iso_day(doc["folds"].get("first"), "folds.first")
        if BoundaryWindow.calendar_quarter(BoundaryWindow.quarter_name(first)).start != first:
            raise ValueError(f"JointRunPlan: folds.first {first} does not start a calendar quarter")
        if first >= start:
            raise ValueError(f"JointRunPlan: folds.first {first} leaves no fold before year.start {start}")
        if list(doc["scores"].get("arms", [])) != list(_ARMS):
            raise ValueError(f"JointRunPlan: scores.arms must be {list(_ARMS)}, the arms the plan builds")
        if set(doc["horizons"].get("trading_days", {})) != set(doc["snapshots"].get("ranges", {})):
            raise ValueError("JointRunPlan: horizons.trading_days must name exactly the snapshot ranges")
        trailing = doc["ranks"].get(_TRAILING)
        if _TRAILING in doc["ranks"] and (type(trailing) is not int or trailing < 1):
            raise ValueError(f"JointRunPlan: ranks.{_TRAILING} must be a whole number of calendar days >= 1, "
                             f"got {trailing!r}")
        history = doc["ranks"].get("min_history")
        if _TRAILING in doc["ranks"] and type(history) is int and trailing < history:
            raise ValueError(f"JointRunPlan: ranks.{_TRAILING} {trailing} is below ranks.min_history {history}: a "
                             "window of fewer calendar days than the sessions a cell needs can never hold a roster")
        self.year = (start, before)
        if _TRAILING in doc["ranks"]:  # absent: nothing new is called, so a document constructs as before
            try:  # the earliest record, at folds.first, reaches furthest back
                self.record_start(first)
            except OverflowError:
                raise ValueError(f"JointRunPlan: ranks.{_TRAILING} {trailing} reaches before the first calendar "
                                 f"date from folds.first {first}") from None
        self._grid = self._candidates()

    @classmethod
    def load(cls, path):
        """Return the plan of the per-year JSON at ``path``."""
        return cls(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))

    def consumer_params(self):
        """Return ``{picker, depth, landing, scores, pairs, join}``: each consumer's constructor params."""
        doc, (start, before) = self.doc, self.year
        layout = _plain(doc["layout"])
        session = layout["columns"]["session"]
        outcome = doc["join"]["outcome_date"]
        return {
            "picker": {**_plain(doc["snapshots"]), "layout": layout, "session_start": start,
                       "session_before": before},
            "depth": {**_plain(doc["depth"]), "layout": copy.deepcopy(layout), "history_before": start},
            "landing": {"layout": copy.deepcopy(layout)},
            "scores": {**_plain(doc["scores"]), "seed": doc["seed"]},
            "pairs": _plain(doc["pairs"]),
            "join": {**_plain(doc["join"]),
                     "read_bounds": {session: {"start": start, "end_before": before},
                                     outcome: {"end_before": doc["snapshots"]["outcome_bound"]}}},
        }

    def consumers(self):
        """Return the checks that need no fit, built (and so validated) from :meth:`consumer_params`."""
        p = self.consumer_params()
        depth = OvershootTable(p["depth"])
        return {"picker": SnapshotPicker(p["picker"]), "depth": depth, "landing": LandingRule(p["landing"], depth),
                "scores": SnapshotScores(p["scores"]), "join": PredictionJoin(p["join"])}

    def pairs(self, coordinates, rho):
        """Return the year's :class:`PairCoItm` over the final fit's ``coordinates`` and fitted ``rho``."""
        return PairCoItm(self.consumer_params()["pairs"], coordinates, rho)

    def closes(self):
        """Return the year's :class:`DailyCloses`: the ``closes`` section from ``ranks.start``."""
        return DailyCloses({**_plain(self.doc["closes"]), "start": self.doc["ranks"]["start"]})

    def horizons(self):
        """Return the year's :class:`HorizonTable`."""
        return HorizonTable(_plain(self.doc["horizons"]))

    def folds(self):
        """Return the forward quarterly folds: every calendar quarter from ``folds.first`` up to the year."""
        out, window = [], BoundaryWindow.calendar_quarter(BoundaryWindow.quarter_name(self.doc["folds"]["first"]))
        while window.start < self.year[0]:
            out.append(window)
            window = BoundaryWindow.calendar_quarter(BoundaryWindow.quarter_name(window.end_before))
        return out

    def record_start(self, train_before):
        """Return the first date of the record that trains before ``train_before``.

        ``ranks.start``; with ``ranks.trailing_days`` (ADR-0331 amendment 5), the later of it and
        ``train_before`` less that many calendar days. Only the rank history the copula is fitted
        on moves: the closes are still read from ``ranks.start`` (:meth:`closes`).
        """
        ranks = self.doc["ranks"]
        if _TRAILING not in ranks:
            return ranks["start"]
        window = datetime.date.fromisoformat(iso_day(train_before, "train_before")) - datetime.timedelta(
            days=ranks[_TRAILING])
        return max(iso_day(ranks["start"], "ranks.start"), window.isoformat())

    def record_values(self, values, train_before):
        """Return ``values`` ({cell: [(ISO date, value)]}) less the dates before :meth:`record_start`.

        The one place the closes read from ``ranks.start`` are cut to the record's window;
        ``RankRecord`` refuses a value dated before its ``start``.
        """
        first = self.record_start(train_before)
        return {cell: [p for p in points if p[0] >= first] for cell, points in values.items()}

    def record_params(self, cells, train_before, score_before, config_hash, declaration_hash):
        """Return one ``RankRecord``'s params: the ``ranks`` section plus what this record sets.

        The ``start`` is :meth:`record_start`; ``ranks.trailing_days`` never reaches the record.
        """
        ranks = {k: v for k, v in _plain(self.doc["ranks"]).items() if k != _TRAILING}
        return {**ranks, "start": self.record_start(train_before), "cells": list(cells),
                "train_before": train_before, "score_before": score_before, "config_hash": config_hash,
                "declaration_hash": declaration_hash}

    def identity(self):
        """Return the per-year JSON's identity hash (``config_hash`` less ``outputs``): the records' and the nomination's recipe."""
        return value_hash(self.doc, exclude=NON_IDENTITY_SECTIONS)

    # -- candidates and arms -------------------------------------------------------------------------------

    def _candidates(self):
        """Return the grid crossed with every shrinkage, simplest first, each without score_pairs."""
        c = _plain(self.doc["candidates"])
        common = {"min_overlap": self.doc["ranks"]["min_history"], "eigen_floor": c["eigen_floor"],
                  "epsilon": c["epsilon"], "overlap_pseudocount": c["overlap_pseudocount"]}
        if "repair" in c:  # optional; absent is copula_tasks.jl's uniform shrink (ADR-0331 amendment 3)
            common["repair"] = copy.deepcopy(c["repair"])
        out = []
        for entry in c["grid"]:
            family = entry["family"]
            for shrinkage in c["shrinkage"]:
                out.append({"id": self._candidate_id(family, shrinkage), "family": copy.deepcopy(family),
                            "df_grid": list(entry["df_grid"]), "shrinkage": shrinkage, **common})
        ids = [x["id"] for x in out]
        if len(set(ids)) != len(ids):
            raise ValueError("JointRunPlan: the candidate grid repeats a candidate")
        infinite = [e["family"] for e in c["grid"] if "df" not in e["family"]]
        if len(infinite) != 1:
            raise ValueError(f"JointRunPlan: the grid needs exactly one family without a df (the Gaussian control), "
                             f"got {infinite}")
        independence = c["independence"]
        self._independence = {"id": self._candidate_id(independence["family"], independence["shrinkage"]),
                              "family": copy.deepcopy(independence["family"]),
                              "df_grid": list(independence["df_grid"]), "shrinkage": independence["shrinkage"],
                              **common}
        return out

    @staticmethod
    def _candidate_id(family, shrinkage):
        """Return a candidate id from its family spec and shrinkage: ``<id><df>-s<shrinkage>``."""
        return f"{family['id']}{family.get('df', '')}-s{shrinkage:g}"

    def candidates(self):
        """Return copies of the candidate grid (t and Gaussian, crossed with shrinkage), simplest first."""
        return copy.deepcopy(self._grid)

    @staticmethod
    def with_pairs(candidate, score_pairs, cells):
        """Return ``candidate`` with the ``score_pairs`` whose two cells are both in ``cells``."""
        held = set(cells)
        return {**copy.deepcopy(candidate), "score_pairs": [list(p) for p in score_pairs if p[0] in held
                                                            and p[1] in held]}

    @staticmethod
    def cutoffs(index, train_before):
        """Return (fit_cutoff, known_through) of a fold record: its first held-out session and one past its last."""
        held = [e["session"] for e in index["sessions"] if e["date"] >= train_before]
        if not held:
            raise ValueError(f"the record holds no session on or after {train_before}: the fold scores nothing")
        return min(held), max(held) + 1

    def _base(self, task, root, settings):
        """Return a run config of ``task`` writing under ``root`` (its record and bound set by ``terms_config``)."""
        julia = _plain(self.doc["julia"])
        return {"julia": {"project": str((_REPO / julia["project"]).resolve()), "module": julia["module"]},
                "task": task, "boundary": {"read_bound": None, "files": {}}, "outputs": {"root": str(root)},
                "settings": settings}

    def terms_doc(self, fold_id, record, index, cells, score_pairs, train_before, read_bound, root):
        """Return one fold's ``copula_terms`` config: every candidate fit at the first held-out session."""
        fit, known = self.cutoffs(index, train_before)
        settings = {"record": None, "sessions": {"origin_before": known, "known_through": known},
                    "cells": list(cells), "folds": [{"id": fold_id, "fit_cutoff": fit, "score_cutoff": known}],
                    "candidates": [self.with_pairs(c, score_pairs, cells) for c in self._grid],
                    "exceedance": {**_plain(self.doc["exceedance"]), "seed": self.doc["seed"]}}
        return terms_config(self._base(_TERMS, root, settings), record, read_bound)

    def scenarios_doc(self, record, index, cells, score_pairs, candidate, root):
        """Return a ``copula_scenarios`` config fitting ``candidate`` on the final record through its last session."""
        settings = {"record": None, "cutoff": max(e["session"] for e in index["sessions"]) + 1,
                    "cells": list(cells), "candidate": self.with_pairs(candidate, score_pairs, cells),
                    "scenarios": {**_plain(self.doc["scenarios"]), "seed": self.doc["seed"]}}
        return terms_config(self._base(_SCENARIOS, root, settings), record, self.year[0])

    @staticmethod
    def fold_values(rows):
        """Return ``{candidate: sum pair / sum pair_terms}`` over one fold's terms rows."""
        sums = {}
        for row in rows:
            pair, terms = sums.get(row["candidate"], (0.0, 0))
            sums[row["candidate"]] = (pair + row["pair"], terms + row["pair_terms"])
        empty = sorted(c for c, (_, terms) in sums.items() if terms <= 0)
        if empty:
            raise ValueError(f"candidates {empty} have no pair terms in the fold")
        return {c: pair / terms for c, (pair, terms) in sums.items()}

    def nominate(self, values, registry):
        """Nominate over folds: ``values`` is ``{fold name: {candidate: value}}``; return the nomination.

        Every attempt is recorded in the ``AttemptRegistry`` at ``registry`` under the context of
        ADR-0331 amendment 2: ``window`` ``w<u>:`` plus the fold names, the JSON's identity as the
        recipe, the declared term and epsilon, and null MIO-chain fields.
        """
        ids = [c["id"] for c in self._grid]
        names = list(values)
        unit_sums = {cid: {name: values[name][cid] for name in names} for cid in ids}
        settings = {c["id"]: {k: v for k, v in c.items() if k != "id"} for c in self._grid}
        context = {"window": f"w{self.year[0][:4]}:{','.join(names)}",
                   "epsilon": self.doc["candidates"]["epsilon"], "band": None, "block": None, "gap": None,
                   "zeta": None, "recipe_sha256": self.identity(), "term": self.doc["selection"]["term"]}
        return NominatingScreen(AttemptRegistry(str(registry)), ids).nominate(unit_sums, settings, context)

    def arms(self, nomination):
        """Return ``{t, gaussian, independence}`` candidates (no score_pairs) from a nomination.

        The t arm is the best-ranked candidate with a finite df even when the Gaussian wins; the
        Gaussian control takes the t arm's shrinkage; independence is the declared control.
        """
        by_id = {c["id"]: c for c in self._grid}
        finite = [cid for cid in nomination["ranking"] if "df" in by_id[cid]["family"]]
        if not finite:
            raise ValueError("the nomination ranks no candidate with a finite df")
        t = by_id[finite[0]]
        gaussian = [c for c in self._grid if "df" not in c["family"] and c["shrinkage"] == t["shrinkage"]]
        if len(gaussian) != 1:
            raise ValueError(f"no single Gaussian candidate at shrinkage {t['shrinkage']}")
        return {"t": copy.deepcopy(t), "gaussian": copy.deepcopy(gaussian[0]),
                "independence": copy.deepcopy(self._independence)}


class JointYear:
    """Run one scored year from its per-year JSON: records, Julia fits, nomination, draws, checks, report.

    Every output goes under ``outputs`` (outside the repository; ``JuliaRun`` refuses one inside).
    :meth:`pilot` runs one fold (record and ``copula_terms``), times each stage and stops;
    :meth:`run` runs the year and writes ``report.json``. No pass rule: the report reports.

    Parameters
    ----------
    plan : JointRunPlan
    outputs : str or path
        The year's output root; created, and one that already holds anything refuses (:meth:`_fresh`).
    executable : str
        The Julia executable ``JuliaRun`` starts.
    """

    def __init__(self, plan, outputs, executable=JULIA_EXECUTABLE):
        self.plan, self.outputs, self.executable = plan, pathlib.Path(outputs), executable
        self.timings = {}

    def _fresh(self):
        """Refuse an output root that already holds anything: each run and each pilot takes its own root.

        Checked before any input is read, so a run after a pilot (or a second run) on one root
        refuses at once rather than after its first folds.
        """
        if self.outputs.exists() and (not self.outputs.is_dir() or any(self.outputs.iterdir())):
            raise ValueError(f"{self.outputs} exists and is not empty: each run and each pilot takes its own "
                             "output root")

    def _timed(self, name, call, *args):
        began = time.monotonic()
        out = call(*args)
        self.timings[name] = self.timings.get(name, 0.0) + time.monotonic() - began
        return out

    # -- inputs -----------------------------------------------------------------------------------------------

    def predictions(self):
        """Return ``(flagged predictions, count, panel, sessions)`` of the year, after the manifest count passes.

        The whole file is read under the join's bounds and counted against the run's declared row
        count (``carry.count``); only flagged rows (``layout`` role ``flagged``) are kept for the
        join, whose own count check then takes their number. ``sessions`` are the year's sessions
        of every prediction, flagged or not (the snapshot calendar of the year).
        """
        section = self.plan.doc["predictions"]
        if not is_sha256hex(section["snapshot"]):
            raise ValueError(f"predictions.snapshot must be the acquired manifest sha256 (acquire first), got "
                             f"{section['snapshot']!r}")
        tree = DataFiles(section["root"]).tree({"source": section["source"], "stream": section["stream"],
                                                "manifest_sha256": section["snapshot"]})
        file = self._one(tree, section["relpath"])
        carry = self._one(tree, section["carry"]["relpath"])
        carried = json.loads(pathlib.Path(carry).read_text(encoding="utf-8"))
        count, panel = (json_pointer(carried, section["carry"][key], f"carry {key}") for key in ("count", "panel"))
        if "panel_root" in section["carry"]:
            panel = str(pathlib.Path(section["carry"]["panel_root"]) / pathlib.Path(panel).name)
        if not number_ok(count) or count != int(count) or count < 0:
            raise ValueError(f"carry {section['carry']['count']} must be a whole row count, got {count!r}")
        import pyarrow.parquet as pq
        bounds = self.plan.consumer_params()["join"]["read_bounds"]
        table = _bounded(file, pq.read_schema(str(file)).names, bounds)
        if table.num_rows != int(count):
            raise ValueError(f"{file} holds {table.num_rows} rows, but the run declares {int(count)}")
        import pyarrow.compute as pc
        columns = self.plan.doc["layout"]["columns"]
        sessions = sorted({iso_day(d, "prediction session") for d in pc.unique(table[columns["session"]]).to_pylist()})
        return self._flagged_rows(table), int(count), panel, sessions

    @staticmethod
    def open_panel(directory):
        """Open the classifier's panel, every file re-hashed; refuse one whose identity is not its folder name.

        A panel lives at ``<root>/<identity>`` and its identity leaves the root out, so a rebuild
        under ``carry.panel_root`` is the same panel only if its manifest names that identity.
        """
        from dskit.pipeline.libs.table_panel import TablePanel
        panel = TablePanel.open(directory, verify=True)
        name = pathlib.Path(directory).name
        if panel.manifest.get("identity") != name:
            raise ValueError(f"panel {directory} carries identity {panel.manifest.get('identity')!r}, not {name!r}")
        return panel

    def _flagged_rows(self, table):
        """Return the rows of ``table`` the layout's flag rule keeps; a value it refuses (null too) refuses.

        The rule (``SnapshotPicker.layout.flagged``) is the one owner: each distinct flag value goes
        through it, and the rows kept are those whose value it calls flagged, whatever the column's
        type (int8, int64 or bool), so no row leaves the year unseen.
        """
        import pyarrow as pa
        import pyarrow.compute as pc
        layout = self.plan.consumers()["picker"].layout
        column = layout.columns["flagged"]
        values = pc.unique(table[column])
        kept = [v for v in values.to_pylist() if layout.flagged({column: v})]
        return table.filter(pc.is_in(table[column], value_set=pa.array(kept, values.type))).to_pylist()

    @staticmethod
    def _one(tree, pattern):
        """Return the path of the one file of ``tree`` matching ``pattern``; none or several refuses."""
        found = [rel for rel in tree.relpaths() if fnmatch.fnmatchcase(rel, pattern)]
        if len(found) != 1:
            raise ValueError(f"{pattern!r} must match exactly one file of the snapshot, matched {found}")
        return tree.path(found[0])

    # -- folds, nomination, draws ---------------------------------------------------------------------------

    def _write_config(self, path, doc):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1, sort_keys=True), encoding="utf-8")
        return path

    def _launch(self, path):
        run = JuliaRun(path, executable=self.executable)
        problems = run.problems()
        if problems:
            raise ValueError(f"{path} refused: {problems}")
        code = run.run()
        if code != 0:
            raise RuntimeError(f"julia exited {code} on {path}")

    def _record(self, directory, cells, train_before, score_before, closes, members):
        """Write one RankRecord from closes bounded at ``score_before``, cut to the record's window.

        Returns (result, index, missing, values): ``values`` are what the record was given.
        """
        values, missing = self._timed("closes", closes.read, members, cells, score_before)
        values = self.plan.record_values(values, train_before)
        params = self.plan.record_params([c for c in cells if c in values], train_before, score_before,
                                         self.plan.identity(), self.plan.doc["closes"]["snapshot"])
        result = self._timed("record", RankRecord(params).write, directory / "record", values)
        index = json.loads(pathlib.Path(result["record"]["path"]).read_text(encoding="utf-8"))
        return result, index, missing, values

    def fold(self, k, window, cells, closes, members):
        """Record and fit one fold; return its summary with ``values`` ({candidate: pair mean})."""
        directory = self.outputs / "folds" / window.name
        result, index, missing, _ = self._record(directory, cells, window.start, window.end_before, closes, members)
        doc = self.plan.terms_doc(k, result["record"], index, result["roster"], result["score_pairs"],
                                  window.start, window.end_before, directory / "terms")
        path = self._write_config(directory / "terms-config.json", doc)
        self._timed("copula_terms", self._launch, path)
        rows = CopulaTermsFile(directory / "terms" / f"{_TERMS}.arrow", directory / "terms" / f"{_TERMS}.json",
                               read_bound=window.end_before).rows()
        fit, known = self.plan.cutoffs(index, window.start)
        summary = {"fold": window.name, "roster": len(result["roster"]), "absent": result["absent"],
                   "missing": missing, "score_pairs": len(result["score_pairs"]), "fit_cutoff": fit,
                   "known_through": known, "config_bytes": path.stat().st_size, "terms_rows": len(rows),
                   "values": self.plan.fold_values(rows)}
        summary["scratch_bytes_removed"] = self._drop_fold_scratch(directory)
        return summary

    @staticmethod
    def _drop_fold_scratch(directory):
        """Remove a fold's rebuildable bulk once its values are read; return the bytes freed.

        Nothing reads a fold's rank record, run config or terms table after ``fold`` (owner,
        2026-12-08: about 2.2 GB a fold); the manifests (``terms/*.json``, ``fits.json``, the
        receipt) stay as the fold's provenance, and the record rebuilds from the pinned closes.
        """
        scratch = [directory / "record", directory / "terms-config.json", directory / "terms" / f"{_TERMS}.arrow"]
        freed = 0
        for path in scratch:
            if path.is_dir():
                freed += sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
                shutil.rmtree(path)
            elif path.is_file():
                freed += path.stat().st_size
                path.unlink()
        return freed

    def cells(self, flagged):
        """Return (holdout cells, excluded flagged stocks): the year's flagged stocks less the excluded series."""
        stock = self.plan.doc["layout"]["columns"]["stock"]
        stocks = sorted({r[stock] for r in flagged})
        excluded = set(self.plan.closes().excluded())
        return [s for s in stocks if s not in excluded], sorted(set(stocks) & excluded)

    def pilot(self, fold_name):
        """Time one fold (inputs, record, ``copula_terms``) and write ``pilot.json``; return it."""
        began = time.monotonic()
        windows = {w.name: (k, w) for k, w in enumerate(self.plan.folds(), 1)}
        if fold_name not in windows:
            raise ValueError(f"no fold {fold_name!r}; the year's folds are {list(windows)}")
        self._fresh()
        flagged, count, _, _ = self._timed("predictions", self.predictions)
        cells, excluded = self.cells(flagged)
        closes = self.plan.closes()
        members = closes.members()
        k, window = windows[fold_name]
        summary = self.fold(k, window, cells, closes, members)
        out = {"fold": summary, "cells": len(cells), "excluded_series_flagged": excluded, "predictions": count,
               "seconds": {**self.timings, "total": time.monotonic() - began}, "folds_in_year": len(windows)}
        self._write_json(self.outputs / "pilot.json", out)
        return out

    def _write_json(self, path, doc):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise ValueError(f"{path} exists: a run writes its outputs once")
        path.write_text(json.dumps(doc, indent=1, sort_keys=True, default=str), encoding="utf-8")

    def final(self, cells, closes, members, arms):
        """Record the training years, fit each arm through their last session; return draws, rho and the table."""
        start = self.plan.year[0]
        directory = self.outputs / "final"
        result, index, missing, values = self._record(directory, cells, start, start, closes, members)
        draws, manifests = {}, {}
        for arm, candidate in arms.items():
            root = directory / arm
            doc = self.plan.scenarios_doc(result["record"], index, result["roster"], result["score_pairs"],
                                          candidate, root)
            self._timed("copula_scenarios", self._launch, self._write_config(directory / f"{arm}-config.json", doc))
            got = {name: CopulaDrawsFile(root / f"{name}.arrow", root / f"{name}.json", read_bound=start,
                                         candidate=candidate["id"], record_sha256=result["record"]["sha256"])
                   for name in (_DRAWS, _DISPERSION)}
            draws[arm] = got[_DRAWS].by_coordinate()
            manifests[arm] = {k: v for k, v in got[_DRAWS].manifest.items() if k != "versions"}
            if arm == "t":
                rho = (got[_DISPERSION].coordinates, got[_DISPERSION].matrix)
        sessions = [e["date"] for e in index["sessions"]]
        horizon = self._timed("horizons", self.plan.horizons().measure, sessions, values, result["roster"])
        return {"roster": result["roster"], "absent": result["absent"], "missing": missing, "draws": draws,
                "manifests": manifests, "rho": rho, "horizons": horizon, "record": result["record"]}

    # -- the checks -----------------------------------------------------------------------------------------

    def history(self, depth, members):
        """Build the depth table from the dataset members; return (the calendar's past, rows with nulls, skipped).

        Every member is read except the series of ``closes.excluded_series`` (owner rule of
        2026-12-08), which is never opened; ``skipped`` lists, sorted, those that were members.
        Two bounded reads per member. The depth rows (``depth.columns()``) need session and expiry
        in [history_start, year start). The calendar is every session quoted in
        [history_start, year start) whatever its expiry: the session column alone is read, so the
        last sessions before the year (whose options all expire in it) are in the calendar and no
        in-year session stands in for a first session in the prior year.
        """
        session, expiry = (self.plan.doc["layout"]["columns"][role] for role in ("session", "expiry"))
        columns = depth.columns()
        window = {"start": depth.start, "end_before": depth.before}
        sessions, dropped = set(), 0
        excluded = set(self.plan.closes().excluded())
        for member in sorted(set(members) - excluded):
            path = members[member]
            calendar = _bounded(path, [session], {session: window}).column(session)
            sessions.update(iso_day(d, "history session") for d in calendar.unique().to_pylist())
            rows = _bounded(path, columns, {session: window, expiry: {"end_before": depth.before}}).to_pylist()
            complete = [r for r in rows if all(r[c] is not None for c in columns)]
            dropped += len(rows) - len(complete)
            depth.build(complete)
        return sorted(sessions), dropped, sorted(set(members) & excluded)

    def score(self, built, joined, calendar, final):
        """Score every snapshot of the year for each arm with the checks ``built``; return scores, pairs and counts."""
        plan, layout = self.plan, self.plan.doc["layout"]["columns"]
        picker, landing, scores = built["picker"], built["landing"], built["scores"]
        coordinates, rho = final["rho"]
        pairs = {arm: plan.pairs(coordinates, rho) for arm in _ARMS}
        roster = set(final["roster"])
        by_key, expiries = {}, set()
        for row in joined:
            key = (iso_day(row[layout["session"]], "session"), iso_day(row[layout["expiry"]], "expiry"))
            by_key.setdefault(key, []).append(row)
            expiries.add(key[1])
        excluded = {"thin_cell": 0, "roster_absent": 0, "zero_scale": 0}
        counts = {arm: {"disagree": 0, "both_sides": 0} for arm in _ARMS}
        for snapshot in picker.pick(calendar, expiries):
            rows = picker.rows(snapshot, by_key.get((snapshot["session"], snapshot["expiry"]), []))
            kept, dropped = landing.included(rows, roster)
            for k, v in dropped.items():
                excluded[k] += v
            if not kept:
                scores.add_empty(snapshot)
                continue
            stocks = {row[layout["stock"]] for row in kept}
            realized = landing.realized(kept)
            simulated = {}
            for arm in _ARMS:
                sim = landing.simulate(kept, {s: final["draws"][arm][s] for s in stocks})
                simulated[arm] = {"count": sim["count"], "loss": sim["loss"]}
                counts[arm]["disagree"] += sim["disagree"]
                counts[arm]["both_sides"] += sim["both_sides"]
                pairs[arm].add(snapshot, sim["stock_itm"], realized["stock_itm"])
            scores.add(snapshot, simulated, {"count": realized["count"], "loss": realized["loss"]})
        regimes = plan.doc["regimes"]
        periods = SnapshotScores.load_periods(_CHILD / regimes["path"], regimes["sha256"], regimes["pointer"])
        return {"summary": scores.summary(periods), "snapshots": len(scores.rows), "empty": len(scores.empty),
                "excluded_options": excluded, "landing": counts, "truncation": picker.truncation(),
                "pairs": {arm: p.summary() for arm, p in pairs.items()}}

    def run(self):
        """Run the year and write ``report.json``; return the report."""
        began = time.monotonic()
        self._fresh()
        report_path = self.outputs / "report.json"
        plan = self.plan
        flagged, count, panel_path, year_sessions = self._timed("predictions", self.predictions)
        cells, excluded = self.cells(flagged)
        closes = plan.closes()
        members = closes.members()
        folds = [self.fold(k, w, cells, closes, members) for k, w in enumerate(plan.folds(), 1)]
        nomination = plan.nominate({f["fold"]: f["values"] for f in folds}, self.outputs / "attempts.jsonl")
        arms = plan.arms(nomination)
        final = self.final(cells, closes, members, arms)
        built = plan.consumers()
        dataset, _ = _store_members(plan.doc["dataset"], "dataset")
        history_sessions, history_dropped, history_skipped = self._timed("depth", self.history, built["depth"], dataset)
        panel = self.open_panel(panel_path)
        joined = self._timed("join", built["join"].join, flagged, panel, dataset, len(flagged))
        calendar = sorted(set(history_sessions) | set(year_sessions))
        checks = self._timed("checks", self.score, built, joined, calendar, final)
        report = {"name": plan.doc["name"], "identity": plan.identity(), "year": list(plan.year),
                  "predictions": count, "flagged_predictions": len(flagged), "cells": len(cells),
                  "excluded_series_flagged": excluded,
                  "folds": [{k: v for k, v in f.items() if k != "values"} for f in folds],
                  "nomination": nomination, "arms": {a: c["id"] for a, c in arms.items()},
                  "fits": final["manifests"], "final": {k: final[k] for k in ("absent", "missing", "record")},
                  "roster": len(final["roster"]), "horizon_table": final["horizons"],
                  "depth": built["depth"].report(), "history_rows_with_nulls": history_dropped,
                  "history_excluded_series": history_skipped,
                  **checks, "seconds": {**self.timings, "total": time.monotonic() - began}}
        self._write_json(report_path, report)
        return report


def _main(argv=None):
    """``python -m index_options.joint_runs run|pilot <year JSON> --outputs DIR [--fold NAME]``."""
    import argparse
    parser = argparse.ArgumentParser(prog="python -m index_options.joint_runs",
                                     description="Run one scored year of the A0014 joint-scenario test.")
    parser.add_argument("verb", choices=("run", "pilot"))
    parser.add_argument("config", help="configs/joint-scenarios-w<u>.json")
    parser.add_argument("--outputs", required=True, help="the year's output root (outside the repository); empty or absent: "
                        "each run and each pilot takes its own")
    parser.add_argument("--fold", help="pilot only: the fold to time, e.g. 2018Q1")
    parser.add_argument("--julia", default=JULIA_EXECUTABLE, help="the Julia executable")
    args = parser.parse_args(argv)
    year = JointYear(JointRunPlan.load(args.config), args.outputs, executable=args.julia)
    if args.verb == "pilot":
        if not args.fold:
            parser.error("pilot needs --fold")
        out = year.pilot(args.fold)
    else:
        out = year.run()
    print(json.dumps({"seconds": out["seconds"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
