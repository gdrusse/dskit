"""JointRunPlan, the one owner that composes a per-year joint-scenario JSON into constructor params.

ADR-0331 amendment 2, decision 3. This slice composes and validates; the fold records, the
generated copula configs, the nomination and DailyCloses are not built yet (the ADR's Files table).
"""

import copy
import json
from pathlib import Path

import pytest

from dskit.pipeline.libs.copula import RankRecord
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin, SnapshotPicker,
                                        SnapshotScores)
from index_options.joint_runs import JointRunPlan

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
YEARS = (2020, 2021, 2022, 2023)
HEX = "0" * 64


def _doc(year):
    return json.loads((CONFIGS / f"joint-scenarios-w{year}.json").read_text())


@pytest.mark.parametrize("u", YEARS)
def test_load_reads_the_registered_year(u):
    plan = JointRunPlan.load(CONFIGS / f"joint-scenarios-w{u}.json")
    assert plan.year == (f"{u}-01-01", f"{u + 1}-01-01")


@pytest.mark.parametrize("u", YEARS)
def test_every_composed_section_is_exactly_its_consumers_params(u):
    p = JointRunPlan(_doc(u)).consumer_params()
    assert set(p) == {"picker", "depth", "landing", "scores", "pairs", "join"}
    assert set(p["picker"]) == set(SnapshotPicker._PARAMS)
    assert set(p["depth"]) == set(OvershootTable._PARAMS)
    assert set(p["landing"]) == set(LandingRule._PARAMS)
    assert set(p["scores"]) == set(SnapshotScores._PARAMS)
    assert set(p["pairs"]) == set(PairCoItm._PARAMS)
    assert set(p["join"]) == set(PredictionJoin._PARAMS)


@pytest.mark.parametrize("u", YEARS)
def test_the_year_fills_the_session_window_history_end_bounds_and_seed(u):
    doc = _doc(u)
    p = JointRunPlan(doc).consumer_params()
    start, before = f"{u}-01-01", f"{u + 1}-01-01"
    assert (p["picker"]["session_start"], p["picker"]["session_before"]) == (start, before)
    assert p["depth"]["history_before"] == start
    assert p["scores"]["seed"] == doc["seed"]
    session, expiry = doc["layout"]["columns"]["session"], doc["join"]["outcome_date"]
    assert p["join"]["read_bounds"] == {session: {"start": start, "end_before": before},
                                        expiry: {"end_before": doc["snapshots"]["outcome_bound"]}}
    assert all("notes" not in section for section in p.values())


@pytest.mark.parametrize("u", YEARS)
def test_consumers_builds_every_check_that_needs_no_fit(u):
    built = JointRunPlan(_doc(u)).consumers()
    assert set(built) == {"picker", "depth", "landing", "scores", "join"}
    assert isinstance(built["landing"], LandingRule) and built["landing"].table is built["depth"]
    assert built["picker"].session_start == f"{u}-01-01" and built["depth"].before == f"{u}-01-01"


def test_pairs_takes_the_final_fit():
    pairs = JointRunPlan(_doc(2020)).pairs(["A", "B"], [[1.0, 0.0], [0.0, 1.0]])
    assert isinstance(pairs, PairCoItm)


@pytest.mark.parametrize("u", YEARS)
def test_folds_are_the_quarters_from_first_to_the_year(u):
    folds = JointRunPlan(_doc(u)).folds()
    assert len(folds) == 8 + 4 * (u - 2020)
    assert (folds[0].name, folds[0].start) == ("2018Q1", "2018-01-01")
    assert folds[-1].end_before == f"{u}-01-01"
    assert all(a.end_before == b.start for a, b in zip(folds, folds[1:]))


@pytest.mark.parametrize("u", YEARS)
def test_record_params_build_every_fold_and_the_final_record(u):
    plan = JointRunPlan(_doc(u))
    for fold in plan.folds():
        RankRecord(plan.record_params(["A", "B"], fold.start, fold.end_before, HEX, HEX))
    final = plan.record_params(["A", "B"], f"{u}-01-01", f"{u}-01-01", HEX, HEX)
    assert set(final) == set(RankRecord._PARAMS)
    assert final["min_history"] == _doc(u)["ranks"]["min_history"]
    RankRecord(final)


@pytest.mark.parametrize("change, message", [
    (lambda d: d.pop("year"), "year"),
    (lambda d: d["year"].update(start="2020-02-01"), "calendar year"),
    (lambda d: d["year"].update(before="2022-01-01"), "calendar year"),
    (lambda d: d["folds"].update(first="2020-01-01"), "fold"),
    (lambda d: d["folds"].update(first="2018-02-01"), "quarter"),
    (lambda d: d["snapshots"].update(outcome_bound="2020-06-01"), "outcome_bound"),
    (lambda d: d.update(seed=True), "seed"),
])
def test_a_malformed_year_refuses(change, message):
    doc = copy.deepcopy(_doc(2020))
    change(doc)
    with pytest.raises(ValueError, match=message):
        JointRunPlan(doc)


def test_the_plan_never_mutates_the_document():
    doc = _doc(2021)
    frozen = copy.deepcopy(doc)
    plan = JointRunPlan(doc)
    plan.consumer_params()["picker"]["layout"]["columns"]["stock"] = "x"
    plan.consumers()
    layout = {k: v for k, v in frozen["layout"].items() if k != "notes"}
    assert doc == frozen and JointRunPlan(doc).consumer_params()["picker"]["layout"] == layout
