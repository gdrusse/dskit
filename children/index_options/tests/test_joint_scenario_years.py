"""The per-year joint-scenario JSONs of Path A0014 (ADR-0331 amendment 2) and their two registrations.

``configs/joint-scenarios-w<u>.json`` declares one scored year u. Only dates change between the four
years (tex section 11): the year's own two dates, plus the year as a label (``w<u>``, the
``in_cells_<u>`` flag, the year's prediction folder). Every other date (the history starts, the
first scored quarter, the outcome bound) is the same in every year. A section is the params
tuple of the class it feeds, less the keys this module's ``_composed`` fills from the year:
the JSON states each value once, and the existing constructors validate it.
"""

import datetime
import fnmatch
import hashlib
import json
import math
import re
from pathlib import Path

import pytest

from dskit.onboarding.connector import check_config
from dskit.onboarding.libs.localblobs import LocalBlobsConnector
from dskit.pipeline.libs.boundary_writer import BoundaryWindow
from dskit.pipeline.libs.copula import RankRecord
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin, SnapshotPicker,
                                        SnapshotScores)

CHILD = Path(__file__).resolve().parents[1]
CONFIGS = CHILD / "configs"
REPO = CHILD.parents[1]
COPULA_TASKS = REPO / "julia" / "DskitChain" / "src" / "copula_tasks.jl"
YEARS = (2020, 2021, 2022, 2023)
#: Held-out quarters per scored year, tex section 6 (8 for 2020 .. 20 for 2023).
SPEC_FOLDS = {2020: 8, 2021: 12, 2022: 16, 2023: 20}
#: A0014: "the grid {3,4,5,6,8,10,15,20,30,Gaussian}"; the orchestrator's shrinkage grid (ADR decision 5).
SPEC_NU = [3, 4, 5, 6, 8, 10, 15, 20, 30]
SPEC_SHRINKAGE = [0, 0.05, 0.1, 0.2, 0.3]
HEX = "0" * 64
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _doc(year):
    return json.loads((CONFIGS / f"joint-scenarios-w{year}.json").read_text())


def _plain(section):
    """Return ``section`` without its ``notes``."""
    return {k: v for k, v in section.items() if k != "notes"}


def _leaves(node, pointer=""):
    """Yield ``(pointer, value)`` for every non-container value; ``notes`` are documentation and skipped."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key != "notes":
                yield from _leaves(value, f"{pointer}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _leaves(value, f"{pointer}/{index}")
    else:
        yield pointer, node


def _quarters(first, before):
    """Return the (start, after) of every calendar quarter in [first, before), through BoundaryWindow's one owner."""
    out, year, number = [], int(first[:4]), (int(first[5:7]) - 1) // 3 + 1
    while True:
        start, after = BoundaryWindow.quarter_bounds(year, number)
        if start >= before:
            return out
        out.append((start, after))
        year, number = (year + 1, 1) if number == 4 else (year, number + 1)


def _composed(doc):
    """Return the constructor params of each consumer: a section plus what the year fills in."""
    year, layout = doc["year"], _plain(doc["layout"])
    bound = doc["snapshots"]["outcome_bound"]
    return {
        "picker": {**_plain(doc["snapshots"]), "layout": layout, "session_start": year["start"],
                   "session_before": year["before"]},
        "depth": {**_plain(doc["depth"]), "layout": layout, "history_before": year["start"]},
        "landing": {"layout": layout},
        "scores": {**_plain(doc["scores"]), "seed": doc["seed"]},
        "pairs": _plain(doc["pairs"]),
        "join": {**_plain(doc["join"]),
                 "read_bounds": {layout["columns"]["session"]: {"start": year["start"], "end_before": year["before"]},
                                 doc["join"]["outcome_date"]: {"end_before": bound}}},
    }


def _julia_tuple(name):
    """Return the string tuple ``const <name> = (...)`` of copula_tasks.jl: the owner, never restated here."""
    body = re.search(rf"const {name} = \((.*?)\)\n", COPULA_TASKS.read_text(), re.S).group(1)
    return tuple(re.findall(r'"([^"]+)"', body))


def _family_keys():
    """Return {family id: its spec keys} from copula_tasks.jl FAMILIES."""
    source = COPULA_TASKS.read_text()
    return {name: tuple(re.findall(r'"([^"]+)"', keys))
            for name, keys in re.findall(r'"(\w+)" => FamilyEntry\(\(([^)]*)\)', source)}


def _registration(name):
    return json.loads((CONFIGS / name).read_text())


# -- the four years ------------------------------------------------------------------------------------------

def test_there_is_one_document_per_scored_year_and_each_names_itself():
    found = sorted(p.name for p in CONFIGS.glob("joint-scenarios-w*.json"))
    assert found == [f"joint-scenarios-w{u}.json" for u in YEARS]
    for u in YEARS:
        assert _doc(u)["name"] == f"joint-scenarios-w{u}"


@pytest.mark.parametrize("u", YEARS)
def test_the_year_is_its_calendar_year(u):
    assert _plain(_doc(u)["year"]) == {"start": f"{u}-01-01", "before": f"{u + 1}-01-01"}


def test_only_dates_and_the_year_label_change_between_years():
    leaves = {u: dict(_leaves(_doc(u))) for u in YEARS}
    pointers = {u: set(v) for u, v in leaves.items()}
    assert all(p == pointers[YEARS[0]] for p in pointers.values()), "the four documents hold different keys"
    changed = []
    for pointer in sorted(pointers[YEARS[0]]):
        values = {u: leaves[u][pointer] for u in YEARS}
        if len({json.dumps(v) for v in values.values()}) == 1:
            continue
        changed.append(pointer)
        dates = all(isinstance(v, str) and ISO.match(v) for v in values.values())
        labels = {v.replace(str(u), "<u>") if isinstance(v, str) else v for u, v in values.items()}
        assert dates or len(labels) == 1, f"{pointer} changes by more than a date or the year label: {values}"
    # the year's two dates and its labels move; every other date is shared
    assert {"/year/start", "/year/before", "/name"} <= set(changed)
    assert not [p for p in changed if p.startswith(("/ranks", "/folds", "/depth", "/snapshots", "/candidates"))]


def test_the_two_documents_of_a_year_differ_only_where_the_year_label_sits():
    a, b = _doc(2020), _doc(2023)
    labelled = {p for p, v in _leaves(a) if isinstance(v, str) and "2020" in v and not ISO.match(v)}
    assert labelled == {"/name", "/layout/columns/flagged", "/predictions/relpath", "/predictions/carry/relpath"}
    assert b["layout"]["columns"]["flagged"] == "in_cells_2023"


@pytest.mark.parametrize("u", YEARS)
def test_the_folds_are_the_quarters_of_the_spec_and_never_reach_the_year(u):
    doc = _doc(u)
    folds = _quarters(doc["folds"]["first"], doc["year"]["start"])
    assert len(folds) == SPEC_FOLDS[u]
    assert folds[0][0] == "2018-01-01" and folds[-1][1] == doc["year"]["start"]
    assert doc["ranks"]["start"] < folds[0][0]


@pytest.mark.parametrize("u", YEARS)
def test_every_bound_is_at_or_before_the_seal(u):
    doc = _doc(u)
    assert doc["year"]["before"] <= doc["snapshots"]["outcome_bound"] <= DEVELOPMENT_SEAL
    assert all(not ISO.match(v) or v <= DEVELOPMENT_SEAL for _, v in _leaves(doc) if isinstance(v, str))


# -- each section is its consumer's params tuple, and the consumer accepts it --------------------------------

@pytest.mark.parametrize("u", YEARS)
def test_the_joint_checks_constructors_accept_every_section(u):
    p = _composed(_doc(u))
    assert set(p["picker"]) == set(SnapshotPicker._PARAMS)
    assert set(p["depth"]) == set(OvershootTable._PARAMS)
    assert set(p["scores"]) == set(SnapshotScores._PARAMS)
    assert set(p["pairs"]) == set(PairCoItm._PARAMS)
    assert set(p["join"]) == set(PredictionJoin._PARAMS)
    picker = SnapshotPicker(p["picker"])
    table = OvershootTable(p["depth"])
    LandingRule(p["landing"], table)
    SnapshotScores(p["scores"])
    PairCoItm(p["pairs"], ["A", "B"], [[1.0, 0.0], [0.0, 1.0]])
    PredictionJoin(p["join"])
    assert picker.session_start == f"{u}-01-01" and table.before == f"{u}-01-01"


@pytest.mark.parametrize("u", YEARS)
def test_the_rank_record_accepts_every_fold_and_the_final_record(u):
    doc = _doc(u)
    ranks = _plain(doc["ranks"])
    assert set(ranks) | {"cells", "train_before", "score_before", "config_hash", "declaration_hash"} == set(
        RankRecord._PARAMS)
    common = {**ranks, "cells": ["A", "B"], "config_hash": HEX, "declaration_hash": HEX}
    for start, after in _quarters(doc["folds"]["first"], doc["year"]["start"]):
        RankRecord({**common, "train_before": start, "score_before": after})
    RankRecord({**common, "train_before": doc["year"]["start"], "score_before": doc["year"]["start"]})


@pytest.mark.parametrize("u", YEARS)
def test_the_candidate_grid_is_a0014s_and_speaks_the_julia_grammar(u):
    c = _doc(u)["candidates"]
    families = _family_keys()
    grid = c["grid"]
    assert [g["family"] for g in grid] == [{"id": "gaussian"}] + [{"id": "fixed", "df": nu}
                                                                 for nu in sorted(SPEC_NU, reverse=True)]
    assert c["shrinkage"] == SPEC_SHRINKAGE
    for entry in [*grid, c["independence"]]:
        family = entry["family"]
        assert set(family) == set(families[family["id"]])
        assert entry["df_grid"] and all(isinstance(df, (int, float)) for df in entry["df_grid"])
    for entry in grid:
        if entry["family"]["id"] == "fixed":  # the fewest in-sample scorings: its own df (Inf always competes)
            assert entry["df_grid"] == [entry["family"]["df"]]
    assert c["independence"]["family"] == {"id": "independence"}
    # every candidate key comes from exactly one place: the grid entry, the common settings, or the plan
    shared = {"eigen_floor", "epsilon", "overlap_pseudocount"}
    planned = {"id", "min_overlap", "score_pairs", "shrinkage"}
    assert set(_julia_tuple("CANDIDATE_KEYS")) == {"family", "df_grid"} | shared | planned
    assert shared <= set(c) and not (set(c) & {"min_overlap", "score_pairs", "id"})


@pytest.mark.parametrize("u", YEARS)
def test_min_overlap_is_declared_once_as_min_history(u):
    doc = _doc(u)
    assert doc["ranks"]["min_history"] == 125
    assert not [p for p, _ in _leaves(doc) if p.endswith("/min_overlap")]


@pytest.mark.parametrize("u", YEARS)
def test_one_seed_serves_scenarios_exceedance_and_scores(u):
    doc = _doc(u)
    assert type(doc["seed"]) is int
    assert [p for p, _ in _leaves(doc) if p.endswith("/seed")] == ["/seed"]
    assert set(_plain(doc["exceedance"])) == {"levels", "draws"}
    assert set(_plain(doc["scenarios"])) == {"count"} and "scenarios" in _julia_tuple("COPULA_SCENARIOS_KEYS")


def test_the_seed_and_every_shared_setting_are_the_same_every_year():
    first = _doc(YEARS[0])
    for u in YEARS[1:]:
        doc = _doc(u)
        for key in ("seed", "candidates", "exceedance", "scenarios", "selection", "scores", "pairs", "ranks",
                    "folds", "depth", "snapshots", "closes", "regimes", "join"):
            assert doc[key] == first[key], key


@pytest.mark.parametrize("u", YEARS)
def test_the_regime_periods_are_pinned_to_mio_selection(u):
    regimes = _doc(u)["regimes"]
    path = CHILD / regimes["path"]
    periods = SnapshotScores.load_periods(path, regimes["sha256"], regimes["pointer"])
    assert [name[:2] for name in periods] == ["S0", "S1", "S2", "S3", "S4"]


@pytest.mark.parametrize("u", YEARS)
def test_the_layout_flags_the_years_cells(u):
    columns = _doc(u)["layout"]["columns"]
    assert columns["flagged"] == f"in_cells_{u}"
    assert columns["session"] in _doc(u)["join"]["fields"] and _doc(u)["join"]["outcome_date"] == columns["expiry"]


# -- the registrations ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["closes", "predictions"])
def test_each_registration_passes_the_connector_spec(key):
    source = _doc(YEARS[0])[key]
    registration = _registration(Path(source["registration"]).name)
    check_config(LocalBlobsConnector(), registration)
    assert registration["path"].startswith("/") and not registration["path"].endswith("/")
    assert registration["as_of"] <= datetime.datetime.now(datetime.timezone.utc).isoformat()
    assert source["snapshot"] is None or re.fullmatch(r"[0-9a-f]{64}", source["snapshot"])


def test_the_excluded_series_are_kept_out_of_the_store_by_name():
    closes = _doc(YEARS[0])["closes"]
    registration = _registration(Path(closes["registration"]).name)
    excluded = sorted(p[: -len(".parquet")] for p in registration["exclude"])
    assert all(p.endswith(".parquet") and "*" not in p for p in registration["exclude"])
    assert len(excluded) == 15
    listed = Path(closes["excluded_series"]["path"])
    if not listed.exists():
        pytest.skip(f"{listed} is not on this machine")
    raw = listed.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == closes["excluded_series"]["sha256"]
    header, *rows = raw.decode().splitlines()
    symbol = header.split(",").index("symbol")
    assert excluded == sorted({row.split(",")[symbol] for row in rows if row})


@pytest.mark.parametrize("u", YEARS)
def test_the_years_prediction_files_are_inside_the_registration(u):
    predictions = _doc(u)["predictions"]
    include = _registration(Path(predictions["registration"]).name)["include"]
    for relpath in (predictions["relpath"], predictions["carry"]["relpath"]):
        assert relpath.startswith(f"w{u}/")
        assert any(fnmatch.fnmatchcase(relpath, pattern) for pattern in include), relpath


def test_the_close_columns_and_the_split_check_are_declared():
    closes = _doc(YEARS[0])["closes"]
    assert (closes["date_column"], closes["close_column"]) == ("date", "close")
    assert closes["split_check"] == pytest.approx(math.log(2))
    assert closes["cleared_moves"] == []
