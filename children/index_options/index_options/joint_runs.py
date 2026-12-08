"""The run plan of one scored year of the Path A0014 joint-scenario test (ADR-0331 amendment 2, decision 3).

:class:`JointRunPlan` reads one per-year JSON (``configs/joint-scenarios-w<u>.json``) and is the one
owner that composes its sections into constructor params: each section is the params tuple of the
class it feeds, less what the year fills in (the session window, the depth history's end, the join's
read bounds, the one seed). It also names the year's forward quarterly folds and composes each
``RankRecord``'s params.

Built so far: the composition and its validation. Not built yet (the ADR's Files table): the fold
records and generated ``copula_terms``/``copula_scenarios`` configs, the nomination, reading the
draws back, and ``DailyCloses``. Nothing here reads data.
"""

import copy
import json
import pathlib

from dskit.pipeline.libs.boundary_writer import BoundaryWindow, iso_day, sealed_day
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin, SnapshotPicker,
                                        SnapshotScores)

__all__ = ["JointRunPlan"]

#: The key every section may carry as documentation; it never reaches a constructor.
_NOTES = "notes"


def _plain(section):
    """Return a deep copy of ``section`` without its ``notes``."""
    return {k: copy.deepcopy(v) for k, v in section.items() if k != _NOTES}


class JointRunPlan:
    """One scored year's plan, composed from its per-year JSON document.

    Parameters
    ----------
    doc : dict
        The parsed per-year document. Copied; never mutated.
    """

    #: The sections this plan reads; each must be an object.
    _SECTIONS = ("year", "ranks", "folds", "layout", "snapshots", "depth", "scores", "pairs", "join")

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
        self.year = (start, before)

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

    def folds(self):
        """Return the forward quarterly folds: every calendar quarter from ``folds.first`` up to the year."""
        out, window = [], BoundaryWindow.calendar_quarter(BoundaryWindow.quarter_name(self.doc["folds"]["first"]))
        while window.start < self.year[0]:
            out.append(window)
            window = BoundaryWindow.calendar_quarter(BoundaryWindow.quarter_name(window.end_before))
        return out

    def record_params(self, cells, train_before, score_before, config_hash, declaration_hash):
        """Return one ``RankRecord``'s params: the ``ranks`` section plus what this record sets."""
        return {**_plain(self.doc["ranks"]), "cells": list(cells), "train_before": train_before,
                "score_before": score_before, "config_hash": config_hash, "declaration_hash": declaration_hash}
