"""JointRunPlan and the run of one scored year of the A0014 joint-scenario test (ADR-0331 amendment 2, decision 3).

The plan's composition and validation; DailyCloses, the generated copula configs, the nomination and
arms, the horizon table; and a whole synthetic year (and its one-fold pilot) through the real Julia tasks.
"""

import copy
import datetime
import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from dskit.pipeline.attempts import AttemptRegistry  # noqa: E402
from dskit.pipeline.libs.copula import RankRecord  # noqa: E402
from dskit.pipeline.libs.jump import JuliaRun  # noqa: E402
from index_options import joint_runs  # noqa: E402
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin,  # noqa: E402
                                        SnapshotPicker, SnapshotScores)
from index_options.joint_runs import DailyCloses, HorizonTable, JointRunPlan, JointYear  # noqa: E402

REPO = Path(__file__).resolve().parents[3]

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


# -- slice 5: DailyCloses, the generated configs, the nomination, the horizon table, the year ----------------



def _julia():
    found = shutil.which("julia") or os.path.expanduser("~/.local/bin/julia")
    return found if os.path.exists(found) else None


def _weekdays(first, last):
    day, out = datetime.date.fromisoformat(first), []
    while day.isoformat() <= last:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += datetime.timedelta(days=1)
    return out


def _closes(names, days, seed=7, loading=0.6):
    """Seeded closes: a common factor with ``loading`` plus noise; one close per weekday per name."""
    rng = np.random.default_rng(seed)
    out, prices = {n: [] for n in names}, {n: 100.0 for n in names}
    for day in days:
        common = rng.normal(0, 0.015)
        for n in names:
            prices[n] *= math.exp(loading * common + rng.normal(0, 0.01))
            out[n].append((day, round(prices[n], 4)))
    return out


def _closes_files(directory, book):
    directory.mkdir(parents=True, exist_ok=True)
    members = {}
    for name, series in book.items():
        path = directory / f"{name}.parquet"
        pq.write_table(pa.table({"symbol": [name] * len(series), "date": [d for d, _ in series],
                                 "close": [c for _, c in series]}), path)
        members[name] = path
    return members


def _registered_exclusions():
    """Return the stock names the closes registration excludes (its ``exclude`` file names less ``.parquet``)."""
    registration = json.loads((CONFIGS.parent / _doc(2020)["closes"]["registration"]).read_text())
    return sorted(name[: -len(".parquet")] for name in registration["exclude"])


def _excluded_list(tmp_path, names=None):
    """Write a synthetic pinned list (a date column first, as the real one has) naming ``names``."""
    path = tmp_path / "excluded.csv"
    names = _registered_exclusions() if names is None else names
    path.write_text("date,close,symbol\n" + "".join(f"2019-08-12,1.0,{n}\n" for n in names))
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "name_column": "symbol",
            "rule": "test"}


def _daily(tmp_path, **over):
    doc = _doc(2020)
    params = {**{k: v for k, v in doc["closes"].items() if k != "notes"}, "start": doc["ranks"]["start"],
              "excluded_series": _excluded_list(tmp_path), **over}
    return DailyCloses(params)


def test_daily_closes_reads_inside_its_bounds_only(tmp_path):
    book = _closes(["A", "B"], _weekdays("2016-06-01", "2019-12-31"))
    members = _closes_files(tmp_path / "c", book)
    values, missing = _daily(tmp_path).read(members, ["A", "B", "Z"], "2018-04-01")
    assert missing == ["Z"]
    for name in ("A", "B"):
        assert values[name] == [(d, c) for d, c in book[name] if "2017-01-01" <= d < "2018-04-01"]


def test_daily_closes_refuses_an_uncleared_split_sized_move_and_takes_a_cleared_one(tmp_path):
    days = _weekdays("2017-01-02", "2017-03-31")
    series = [(d, 100.0 if d < "2017-02-01" else 49.0) for d in days]  # ln(100/49) > ln 2
    members = _closes_files(tmp_path / "c", {"A": series})
    with pytest.raises(ValueError, match="A on 2017-02-01.*split_check"):
        _daily(tmp_path).read(members, ["A"], "2017-04-01")
    cleared = [{"stock": "A", "date": "2017-02-01", "note": "owner: 2-for-1 split"}]
    values, _ = _daily(tmp_path, cleared_moves=cleared).read(members, ["A"], "2017-04-01")
    assert values["A"] == series
    with pytest.raises(ValueError, match="note"):
        _daily(tmp_path, cleared_moves=[{"stock": "A", "date": "2017-02-01", "note": " "}])


def test_daily_closes_refuses_a_missing_column_a_null_close_and_a_repeated_date(tmp_path):
    days = _weekdays("2017-01-02", "2017-01-31")
    path = tmp_path / "A.parquet"
    pq.write_table(pa.table({"date": days, "price": [100.0] * len(days)}), path)
    with pytest.raises(Exception, match="close"):
        _daily(tmp_path).read({"A": path}, ["A"], "2017-04-01")
    pq.write_table(pa.table({"date": days, "close": [100.0] * (len(days) - 1) + [None]}), path)
    with pytest.raises(ValueError, match="positive number"):
        _daily(tmp_path).read({"A": path}, ["A"], "2017-04-01")
    pq.write_table(pa.table({"date": days + days[-1:], "close": [100.0] * (len(days) + 1)}), path)
    with pytest.raises(ValueError, match="twice"):
        _daily(tmp_path).read({"A": path}, ["A"], "2017-04-01")


def test_daily_closes_refuses_a_date_column_the_scan_cannot_bound(tmp_path):
    path = tmp_path / "A.parquet"
    pq.write_table(pa.table({"date": [20170102, 20170103], "close": [1.0, 1.0]}), path)
    with pytest.raises(Exception):
        _daily(tmp_path).read({"A": path}, ["A"], "2017-04-01")


def test_the_excluded_series_are_the_registration_s_after_the_list_pin(tmp_path):
    closes = _daily(tmp_path)
    excluded = closes.excluded()
    assert len(excluded) == 17 and {"APRN", "CHK.1", "I", "WLL.1"} <= set(excluded)
    bad = _daily(tmp_path, excluded_series={**_excluded_list(tmp_path), "sha256": "0" * 64})
    with pytest.raises(ValueError, match="pinned sha256"):
        bad.excluded()


@pytest.mark.parametrize("change", ["drop", "add"])
def test_excluded_series_whose_pinned_list_and_registration_disagree_refuse(tmp_path, change):
    names = _registered_exclusions()
    names = names[1:] if change == "drop" else names + ["ZZZZ"]
    (tmp_path / "other").mkdir()
    closes = _daily(tmp_path, excluded_series=_excluded_list(tmp_path / "other", names))
    with pytest.raises(ValueError, match="excluded_series.*registration"):
        closes.excluded()


def test_excluded_series_needs_a_name_column_the_list_holds(tmp_path):
    listed = _excluded_list(tmp_path)
    with pytest.raises(ValueError, match="name_column"):
        _daily(tmp_path, excluded_series={k: v for k, v in listed.items() if k != "name_column"})
    with pytest.raises(Exception, match="ticker"):
        _daily(tmp_path, excluded_series={**listed, "name_column": "ticker"}).excluded()


def test_a_closes_snapshot_that_is_not_pinned_refuses_before_any_read(tmp_path):
    with pytest.raises(ValueError, match="acquire first"):
        _daily(tmp_path, snapshot=None).members()


# the plan's candidates, configs and nomination -----------------------------------------------------------

@pytest.mark.parametrize("u", YEARS)
def test_the_candidates_are_the_grid_times_shrinkage_simplest_first(u):
    doc = _doc(u)
    plan = JointRunPlan(doc)
    grid = plan.candidates()
    assert len(grid) == len(doc["candidates"]["grid"]) * len(doc["candidates"]["shrinkage"]) == 50
    assert len({c["id"] for c in grid}) == 50
    assert [c["family"] for c in grid[:5]] == [{"id": "gaussian"}] * 5
    assert [c["shrinkage"] for c in grid[:5]] == doc["candidates"]["shrinkage"]
    assert [c["family"].get("df") for c in grid[5::5]] == [30, 20, 15, 10, 8, 6, 5, 4, 3]
    assert all(c["min_overlap"] == doc["ranks"]["min_history"] and "score_pairs" not in c for c in grid)


def _fold_record(tmp_path, plan, window, names=("A", "B", "C")):
    book = _closes(list(names), _weekdays("2017-01-02", "2019-12-31"))
    values = {n: [(d, c) for d, c in s if d < window.end_before] for n, s in book.items()}
    params = plan.record_params(list(names), window.start, window.end_before, plan.identity(), HEX)
    result = RankRecord(params).write(tmp_path / "record", values)
    return result, json.loads(Path(result["record"]["path"]).read_text())


def test_a_fold_config_passes_the_launcher_and_never_reaches_past_the_fold(tmp_path):
    plan = JointRunPlan(_doc(2020))
    window = plan.folds()[1]                                      # 2018Q2
    result, index = _fold_record(tmp_path, plan, window)
    pairs = result["score_pairs"] + [["A", "Z"]]
    doc = plan.terms_doc(2, result["record"], index, ["A", "B"], pairs, window.start, window.end_before,
                         tmp_path / "out")
    path = tmp_path / "terms.json"
    path.write_text(json.dumps(doc))
    assert JuliaRun(path).problems() == []
    s = doc["settings"]
    assert doc["boundary"]["read_bound"] == window.end_before <= plan.year[0]
    held = [e for e in index["sessions"] if e["date"] >= window.start]
    assert s["folds"] == [{"id": 2, "fit_cutoff": held[0]["session"], "score_cutoff": held[-1]["session"] + 1}]
    assert s["sessions"] == {"origin_before": held[-1]["session"] + 1, "known_through": held[-1]["session"] + 1}
    assert all(e["date"] < window.end_before for e in index["sessions"])
    assert all(c["score_pairs"] == [["A", "B"]] for c in s["candidates"])         # filtered to the cells
    assert all(c["min_overlap"] == plan.doc["ranks"]["min_history"] for c in s["candidates"])
    assert s["exceedance"]["seed"] == plan.doc["seed"]
    again = plan.terms_doc(2, result["record"], index, ["A", "B"], pairs, window.start, window.end_before,
                           tmp_path / "out")
    assert json.dumps(again, sort_keys=True) == json.dumps(doc, sort_keys=True)


def test_a_fold_with_no_held_out_session_refuses():
    with pytest.raises(ValueError, match="scores nothing"):
        JointRunPlan.cutoffs({"sessions": [{"session": 1, "date": "2018-03-30"}]}, "2018-04-01")


def test_a_scenarios_config_passes_the_launcher_and_fits_through_the_last_session(tmp_path):
    plan = JointRunPlan(_doc(2020))
    start = plan.year[0]
    book = _closes(["A", "B", "C"], _weekdays("2017-01-02", "2019-12-31"))
    params = plan.record_params(["A", "B", "C"], start, start, plan.identity(), HEX)
    result = RankRecord(params).write(tmp_path / "record", book)
    index = json.loads(Path(result["record"]["path"]).read_text())
    t = plan.candidates()[7]
    doc = plan.scenarios_doc(result["record"], index, result["roster"], result["score_pairs"], t, tmp_path / "o")
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps(doc))
    assert JuliaRun(path).problems() == []
    assert doc["settings"]["cutoff"] == len(index["sessions"]) + 1
    assert doc["boundary"]["read_bound"] == start
    assert doc["settings"]["scenarios"] == {"count": plan.doc["scenarios"]["count"], "seed": plan.doc["seed"]}
    assert doc["settings"]["candidate"]["id"] == t["id"]


def _values(plan, best, folds=("2018Q1", "2018Q2")):
    """Fold values where ``best`` wins every fold by a margin and the rest tie lower."""
    ids = [c["id"] for c in plan.candidates()]
    return {f: {cid: (0.02 if cid == best else 0.01 - 1e-4 * i) for i, cid in enumerate(ids)} for f in folds}


def test_a_gaussian_winner_still_gives_three_distinct_arms(tmp_path):
    plan = JointRunPlan(_doc(2020))
    nomination = plan.nominate(_values(plan, "gaussian-s0.1"), tmp_path / "attempts.jsonl")
    assert nomination["nominated"] == "gaussian-s0.1"
    arms = plan.arms(nomination)
    assert len({a["id"] for a in arms.values()}) == 3
    finite = [cid for cid in nomination["ranking"] if not cid.startswith("gaussian")]
    assert "df" in arms["t"]["family"] and arms["t"]["id"] == finite[0] == "fixed30-s0"
    assert arms["gaussian"]["shrinkage"] == arms["t"]["shrinkage"] and "df" not in arms["gaussian"]["family"]
    assert arms["independence"]["family"] == {"id": "independence"}


def test_a_t_winner_is_the_t_arm_and_the_gaussian_takes_its_shrinkage(tmp_path):
    plan = JointRunPlan(_doc(2021))
    arms = plan.arms(plan.nominate(_values(plan, "fixed5-s0.2"), tmp_path / "a.jsonl"))
    assert arms["t"]["id"] == "fixed5-s0.2" and arms["gaussian"]["id"] == "gaussian-s0.2"


def test_two_years_with_identical_settings_write_different_cell_ids(tmp_path):
    ids = {}
    for u in (2020, 2021):
        plan = JointRunPlan(_doc(u))
        plan.nominate(_values(plan, "gaussian-s0"), tmp_path / f"{u}.jsonl")
        ids[u] = set(AttemptRegistry(str(tmp_path / f"{u}.jsonl")).cells())
        assert len(ids[u]) == 50
    assert not ids[2020] & ids[2021]


def test_fold_values_are_the_pair_mean_and_a_fold_without_terms_refuses():
    rows = [{"candidate": "a", "pair": 1.0, "pair_terms": 2}, {"candidate": "a", "pair": 2.0, "pair_terms": 4}]
    assert JointRunPlan.fold_values(rows) == {"a": 0.5}
    with pytest.raises(ValueError, match="no pair terms"):
        JointRunPlan.fold_values([{"candidate": "a", "pair": 0.0, "pair_terms": 0}])


@pytest.mark.parametrize("change, message", [
    (lambda d: d["scores"].update(arms=["t", "gaussian"]), "scores.arms"),
    (lambda d: d["horizons"]["trading_days"].pop("8-14"), "horizons"),
    (lambda d: d["candidates"]["grid"].pop(0), "without a df"),
    (lambda d: d.pop("closes"), "closes"),
])
def test_a_year_the_run_cannot_build_refuses(change, message):
    doc = copy.deepcopy(_doc(2020))
    change(doc)
    with pytest.raises(ValueError, match=message):
        JointRunPlan(doc)


# the horizon table ----------------------------------------------------------------------------------------

def test_the_horizon_table_reports_the_rule_beside_the_measured_links():
    days = _weekdays("2017-01-02", "2019-12-31")
    book = _closes(["A", "B", "C", "D"], days, loading=1.0)
    table = HorizonTable({"trading_days": {"short": 5, "long": 20}}).measure(days, book, ["A", "B", "C", "D"])
    rows = {(r["a"], r["b"]): r for r in table["rows"]}
    assert set(rows) == {("1-day", "1-day"), ("1-day", "short"), ("1-day", "long"), ("short", "short"),
                         ("short", "long"), ("long", "long")}
    assert rows[("short", "long")]["rule"] == pytest.approx(math.sqrt(5 / 20))
    assert all(rows[(k, k)]["same_stock"] == pytest.approx(1.0) for k in ("1-day", "short", "long"))
    assert table["daily_cross_stock"] > 0.3                        # a common factor
    n = len(days)
    assert rows[("long", "long")]["windows_cross"] == 4 * 3 * (n - 20)
    # independent walks: the pooled cross-stock link sits near zero at every horizon
    loose = HorizonTable({"trading_days": {"long": 20}}).measure(days, _closes(["A", "B", "C"], days, loading=0.0),
                                                                 ["A", "B", "C"])
    assert abs(loose["daily_cross_stock"]) < 0.1


def test_the_horizon_table_fills_nothing():
    days = _weekdays("2018-01-01", "2018-03-30")
    book = _closes(["A", "B"], days)
    book["B"] = [p for p in book["B"] if p[0] != days[10]]
    table = HorizonTable({"trading_days": {"w": 2}}).measure(days, book, ["A", "B"])
    rows = {(r["a"], r["b"]): r for r in table["rows"]}
    n = len(days)
    assert rows[("1-day", "1-day")]["windows_same"] == (n - 1) + (n - 1 - 2)
    assert rows[("w", "w")]["windows_same"] == (n - 2) + (n - 2 - 2)


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_the_sign_estimator_is_dskitcopulas_s_on_a_shared_panel():
    """The pooled table's one-line sign formula equals fit_copula's raw dispersion (shrinkage and pseudocount 0)."""
    rng = np.random.default_rng(3)
    z = rng.normal(size=(200, 1))
    pits = (np.argsort(np.argsort(np.hstack([z + rng.normal(size=(200, 1)), z + 0.5 * rng.normal(size=(200, 1))]),
                                  axis=0), axis=0) + 0.5) / 200
    signs = np.where(pits > 0.5, 1.0, -1.0)
    python = joint_runs._sign_rho(float((signs[:, 0] * signs[:, 1]).sum()), 200)
    records = ",".join(f'(origin={i + 1}, coordinate="{c}", known_at={i + 1}, pit={float(pits[i, j])!r})'
                       for i in range(200) for j, c in enumerate("AB"))
    script = ("using DskitCopulas; r = [" + records + "]; f = fit_copula(r, 201, [\"A\", \"B\"]; "
              "score_pairs=[(1, 2)], min_overlap=2, shrinkage=0.0, eigen_floor=0.01, df_grid=[5.0], "
              "epsilon=1e-6, family=FixedDf(Inf), overlap_pseudocount=0.0); println(f.model.dispersion[1, 2])")
    out = subprocess.run([_julia(), f"--project={REPO / 'julia' / 'DskitCopulas'}", "-e", script],
                         capture_output=True, text=True, timeout=600, check=True).stdout
    assert float(out.split()[-1]) == pytest.approx(python, abs=1e-12)


# the whole year, on synthetic stores, through the real Julia tasks ---------------------------------------

SYNTH_NAMES = ("A", "B", "C", "D")
SYNTH_FLAGGED = ("A", "B", "C")


def _acquire(tmp_path, name, folder):
    """Acquire ``folder`` with localblobs into its own onboarding root; return (root, manifest sha256)."""
    import itertools

    import dskit.onboarding.acquire as acquire_module
    from dskit.onboarding import OnboardingRoot, run_acquisition
    from dskit.onboarding.artifacts import payload_files

    ticks = itertools.count()
    start = datetime.datetime(2026, 6, 1, 12, tzinfo=datetime.timezone.utc)
    patch = pytest.MonkeyPatch()
    patch.setattr(acquire_module, "utc_now",
                  lambda: (start + datetime.timedelta(seconds=next(ticks))).isoformat(timespec="seconds"))
    try:
        root = OnboardingRoot.create(str(tmp_path / f"ob-{name}"))
        registry = root.registry()
        version = registry.register("source_config", {
            "name": name, "catalog_source": name, "connector": "localblobs",
            "config": {"path": str(folder), "as_of": "2026-01-01T00:00:00+00:00"}}, origin="test")
        registry.transition(version, "active", origin="test")
        run_acquisition(root, registry, name, "files", "backfill")
    finally:
        patch.undo()
    return root.root, payload_files(root.root, name, "files")["manifest_sha256"]


def _option_rows(book, ranges):
    """One put (0.97 S) and one call (1.03 S) per stock, Friday expiry and range, at the range's first session."""
    closes = {n: dict(s) for n, s in book.items()}
    days = sorted(closes[SYNTH_NAMES[0]])
    fridays = [d for d in days if datetime.date.fromisoformat(d).weekday() == 4 and d >= "2016-03-01"]
    rows = []
    for name in SYNTH_NAMES:
        for expiry in fridays:
            end = datetime.date.fromisoformat(expiry)
            for label, (lo, hi) in ranges.items():
                first = (end - datetime.timedelta(days=hi)).isoformat()
                session = next(d for d in days if d >= first)
                dte = (end - datetime.date.fromisoformat(session)).days
                if not lo < dte <= hi:
                    continue
                spot, terminal = closes[name][session], closes[name][expiry]
                for kind, m in (("put", 0.97), ("call", 1.03)):
                    strike = round(spot * m, 4)
                    pay = max(strike - terminal, 0.0) if kind == "put" else max(terminal - strike, 0.0)
                    rows.append({"symbol": name, "quote_date": session, "expiry": expiry, "type": kind,
                                 "strike": strike, "spot": spot, "z": math.log(strike / spot) / 0.05,
                                 "ST": terminal, "itm": int(pay > 0), "bid": 0.3, "growth": 1.0,
                                 "seller_loss": int(0.3 * 1.0 - pay < 0), "zb": 0.75,
                                 "actual_calendar_dte": dte, "db": label,
                                 "in_cells_2018": int(name in SYNTH_FLAGGED and session >= "2018-01-01")})
    return rows


#: The predictions columns that change type between the plain and the real file (read from the real
#: w2020 and w2023 footers, no row decoded): dates are date32, labels dictionary-encoded, the flag int64.
LABELS = ("symbol", "type", "db")
DATES = ("quote_date", "expiry")


def _predictions_table(rows, flag, types="real"):
    """Return ``rows`` as a predictions table: ``plain`` (string dates, int8 flag), ``real`` or ``bool`` (a bool flag)."""
    columns = {}
    for name in rows[0]:
        values = [r[name] for r in rows]
        if types != "plain" and name in DATES:
            columns[name] = pa.array([datetime.date.fromisoformat(v) for v in values], pa.date32())
        elif types != "plain" and name in LABELS:
            columns[name] = pa.array(values, pa.string()).dictionary_encode()
        elif name == flag:
            kind = {"plain": pa.int8(), "real": pa.int64(), "bool": pa.bool_()}[types]
            columns[name] = pa.array([bool(v) for v in values] if types == "bool" else values, kind)
        else:
            columns[name] = pa.array(values)
    return pa.table(columns)


def _predictions_store(tmp_path, table, year, n, panel, runs=("r1",)):
    """Acquire a predictions store holding ``table`` under each run folder; return (root, manifest sha256)."""
    for name in runs:
        run = tmp_path / "predictions" / f"w{year}" / "runs" / name
        (run / "artifacts" / "forecast").mkdir(parents=True)
        pq.write_table(table, run / "artifacts" / "forecast" / "predictions.parquet")
        (run / "carry.json").write_text(json.dumps({"forecast": {"metrics": {"n": float(n)}},
                                                    "data": {"panel": str(panel)}}))
    return _acquire(tmp_path, "itm-forecast-predictions", tmp_path / "predictions")


DATASET_TYPES = {"symbol": pa.string(), "quote_date": pa.string(), "expiry": pa.string(), "type": pa.string(),
                 "strike": pa.float64(), "spot": pa.float64(), "z": pa.float64(), "ST": pa.float64(),
                 "itm": pa.int8(), "bid": pa.float64(), "growth": pa.float64(), "seller_loss": pa.int8(),
                 "zb": pa.float64(), "actual_calendar_dte": pa.int64(), "db": pa.string(), "in_cells_2018": pa.int8()}


def _synthetic_year(tmp_path):
    """Build the closes, dataset, panel and predictions stores of a synthetic 2018; return the year document."""
    from dskit.pipeline.libs.table_panel import TablePanel, TablePanelBuild
    from dskit.pipeline.node import NodeContext

    doc = copy.deepcopy(_doc(2020))
    book = _closes(list(SYNTH_NAMES), _weekdays("2016-01-04", "2018-12-31"), seed=11, loading=0.8)
    closes_root, closes_pin = _acquire(tmp_path, "daily-closes", _closes_files(tmp_path / "closes", book)["A"].parent)
    rows = _option_rows(book, doc["snapshots"]["ranges"])
    schema = pa.schema(list(DATASET_TYPES.items()))
    for name in SYNTH_NAMES:
        folder = tmp_path / "dataset" / f"symbol={name}"
        folder.mkdir(parents=True)
        part = [r for r in rows if r["symbol"] == name]
        pq.write_table(pa.table({k: [r[k] for r in part] for k in schema.names}, schema=schema),
                       folder / "part-0.parquet")
    data_root, data_pin = _acquire(tmp_path, "itm-dataset", tmp_path / "dataset")
    source = {"root": data_root, "source": "itm-dataset", "stream": "files", "snapshot": data_pin,
              "include": ["symbol=*/part-0.parquet"], "columns": {n: n for n in DATASET_TYPES},
              "read_bounds": {"quote_date": {"end_before": "2019-01-01"}, "expiry": {"end_before": "2019-01-01"}}}
    node = TablePanelBuild("panel", {"sources": [source], "features": ["z"], "label": "itm", "time": "quote_date",
                                     "keys": ["symbol", "expiry", "type"], "dates": ["quote_date", "expiry"],
                                     "missing": "drop", "root": str(tmp_path / "panels")})
    panel_dir = node.run(NodeContext(name="t", asof="2026-01-10", run_dir=str(tmp_path / "run")), {})["panel"]
    panel = TablePanel.open(panel_dir)
    by_key = {(r["symbol"], r["quote_date"], r["expiry"], r["type"]): r for r in rows}
    epoch, cats = datetime.date(1970, 1, 1), panel.categories
    day = lambda ms: (epoch + datetime.timedelta(days=int(ms) // 86_400_000)).isoformat()  # noqa: E731
    symbols, types = np.asarray(panel.column("symbol")), np.asarray(panel.column("type"))
    expiries, times = np.asarray(panel.column("expiry")), np.asarray(panel.time)
    predictions = []
    for i in range(len(times)):
        key = (cats["symbol"][symbols[i]], day(times[i]), day(expiries[i]), cats["type"][types[i]])
        if key[1] < "2018-01-01":
            continue
        row = by_key[key]
        predictions.append({"row": i, "quote_date": key[1], "expiry": key[2], "symbol": key[0], "type": key[3],
                            "db": row["db"], "expiry_week": 1, "in_cells_2018": row["in_cells_2018"],
                            "itm": row["itm"], "prediction": 0.25})
    pred_root, pred_pin = _predictions_store(tmp_path, _predictions_table(predictions, "in_cells_2018"), 2018,
                                             len(predictions), panel_dir)
    doc.update(name="joint-scenarios-w2018", year={"start": "2018-01-01", "before": "2019-01-01"})
    doc["folds"]["first"] = "2017-07-01"
    doc["ranks"].update(start="2016-01-01", min_history=100)
    doc["candidates"].update(grid=[{"family": {"id": "gaussian"}, "df_grid": [30]},
                                   {"family": {"id": "fixed", "df": 5}, "df_grid": [5]}], shrinkage=[0, 0.1])
    doc["exceedance"]["draws"] = 50
    doc["scenarios"]["count"] = 400
    doc["layout"]["columns"]["flagged"] = "in_cells_2018"
    doc["snapshots"]["outcome_bound"] = "2019-01-01"
    doc["depth"].update(history_start="2016-01-01", min_depth_rows=3)
    doc["scores"]["n_boot"] = 1199
    doc["closes"].update(root=closes_root, snapshot=closes_pin, excluded_series=_excluded_list(tmp_path))
    doc["predictions"].update(root=pred_root, snapshot=pred_pin,
                              relpath="w2018/runs/*/artifacts/forecast/predictions.parquet")
    doc["predictions"]["carry"]["relpath"] = "w2018/runs/*/carry.json"
    doc["dataset"].update(root=data_root, snapshot=data_pin)
    return doc, len(predictions)


@pytest.fixture(scope="module")
def synthetic_year(tmp_path_factory):
    return _synthetic_year(tmp_path_factory.mktemp("year"))


def test_the_command_line_pilot_needs_a_fold(tmp_path):
    with pytest.raises(SystemExit) as stop:
        joint_runs._main(["pilot", str(CONFIGS / "joint-scenarios-w2020.json"), "--outputs", str(tmp_path / "o")])
    assert stop.value.code == 2 and not (tmp_path / "o").exists()


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_the_pilot_times_one_fold_and_stops(synthetic_year, tmp_path):
    doc, _ = synthetic_year
    config = tmp_path / "w2018.json"
    config.write_text(json.dumps(doc))
    root = tmp_path / "pilot"
    assert joint_runs._main(["pilot", str(config), "--outputs", str(root), "--fold", "2017Q4",
                             "--julia", _julia()]) == 0
    out = json.loads((root / "pilot.json").read_text())
    assert out["fold"]["fold"] == "2017Q4" and out["folds_in_year"] == 2 and out["cells"] == 3
    assert set(out["fold"]["values"]) == {c["id"] for c in JointRunPlan(doc).candidates()}
    assert {"predictions", "closes", "record", "copula_terms", "total"} <= set(out["seconds"])
    assert not (root / "final").exists()
    # the fold's bulk is gone once its values are read; its manifests stay (owner, 2026-12-08)
    fold = root / "folds" / "2017Q4"
    assert not (fold / "record").exists() and not (fold / "terms-config.json").exists()
    assert not (fold / "terms" / "copula_terms.arrow").exists()
    assert (fold / "terms" / "copula_terms.json").exists() and (fold / "terms" / "fits.json").exists()
    assert out["fold"]["scratch_bytes_removed"] > 0
    with pytest.raises(ValueError, match="no fold"):
        JointYear(JointRunPlan(doc), tmp_path / "other").pilot("2018Q1")
    # a run or a second pilot on a used root refuses before any fold, not after the first ones
    for verb in (["run"], ["pilot", "--fold", "2017Q3"]):
        with pytest.raises(ValueError, match="not empty"):
            joint_runs._main([verb[0], str(config), "--outputs", str(root), "--julia", _julia(), *verb[1:]])
    assert sorted(p.name for p in (root / "folds").iterdir()) == ["2017Q4"] and not (root / "final").exists()


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_a_whole_synthetic_year_runs_from_its_json(synthetic_year, tmp_path):
    doc, count = synthetic_year
    report = JointYear(JointRunPlan(doc), tmp_path / "year", executable=_julia()).run()
    assert report["predictions"] == count and report["cells"] == 3
    assert [f["fold"] for f in report["folds"]] == ["2017Q3", "2017Q4"]
    assert len(set(report["arms"].values())) == 3
    assert report["arms"]["t"].startswith("fixed5") and report["arms"]["independence"] == "independence-s0"
    assert all(f["read_bound"] == "2018-01-01" for f in report["fits"].values())
    assert report["snapshots"] > 0 and report["roster"] == 3
    assert report["history_excluded_series"] == []  # no synthetic member is an excluded series
    assert set(report["pairs"]) == {"t", "gaussian", "independence"}
    assert report["summary"]["all"]["all"]["snapshots"] == report["snapshots"]
    assert len(report["horizon_table"]["rows"]) == 15 and report["horizon_table"]["last"] < "2018-01-01"
    assert json.loads((tmp_path / "year" / "report.json").read_text())["identity"] == JointRunPlan(doc).identity()
    # each arm scores its own draws: the three arms' summaries differ
    means = report["summary"]["all"]["all"]["mean"]
    assert len({json.dumps(means[arm], sort_keys=True) for arm in report["arms"]}) == 3
    # every arm's pairs are grouped by the t arm's fitted dispersion, read back from its own file
    from dskit.pipeline.libs.copula import CopulaDrawsFile
    edges = {}
    for arm, candidate in report["arms"].items():
        root = tmp_path / "year" / "final" / arm
        fitted = CopulaDrawsFile(root / "copula_dispersion.arrow", root / "copula_dispersion.json",
                                 read_bound="2018-01-01", candidate=candidate,
                                 record_sha256=report["final"]["record"]["sha256"])
        edges[arm] = PairCoItm({"groups": doc["pairs"]["groups"]}, fitted.coordinates, fitted.matrix).edges
    assert edges["t"] != edges["independence"]
    assert all(report["pairs"][arm]["edges"] == list(edges["t"]) for arm in report["arms"])
    with pytest.raises(ValueError, match="exists"):
        JointYear(JointRunPlan(doc), tmp_path / "year", executable=_julia()).run()


def _dense_rows(ranges, sessions, expiries):
    """One crossed put per (session, Friday expiry) whose days to expiry fall in a range: every session quoted."""
    rows = []
    for session in sessions:
        for expiry in expiries:
            dte = (datetime.date.fromisoformat(expiry) - datetime.date.fromisoformat(session)).days
            label = next((k for k, (lo, hi) in ranges.items() if lo < dte <= hi), None)
            if label is not None:
                rows.append({"symbol": "A", "quote_date": session, "expiry": expiry, "type": "put", "db": label,
                             "actual_calendar_dte": dte, "zb": 0.75, "z": -0.6, "spot": 100.0, "strike": 97.0,
                             "ST": 95.0, "itm": 1})
    return rows


def test_the_snapshot_calendar_holds_the_last_sessions_before_the_year(tmp_path):
    """Dense dataset rows over a year boundary: no in-year session stands in for a first session in December."""
    plan = _history_plan(tmp_path)
    built = plan.consumers()
    ranges = plan.doc["snapshots"]["ranges"]
    history = _weekdays("2019-10-01", "2019-12-31")
    fridays = [d for d in _weekdays("2019-10-01", "2020-04-30") if datetime.date.fromisoformat(d).weekday() == 4]
    rows = _dense_rows(ranges, history + _weekdays("2020-01-01", "2020-01-31"), fridays)  # year rows: never read
    path = tmp_path / "part-0.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    out = JointYear(plan, tmp_path / "out").history(built["depth"], {"A": path})
    sessions, dropped = out[:2]
    assert sessions == history and dropped == 0
    assert built["depth"].rows_read == sum(r["expiry"] < "2020-01-01" for r in rows) > 0
    assert out[2:] == ([],)
    year = _weekdays("2020-01-01", "2020-03-31")
    expiries = ["2020-01-10", "2020-01-17", "2020-03-06"]
    assert built["picker"].pick(sessions + year, expiries) == built["picker"].pick(history + year, expiries)
    assert not any(p["session"] == "2020-01-01" for p in built["picker"].pick(sessions + year, expiries))


def test_a_prediction_flag_that_is_not_0_or_1_refuses_rather_than_vanishing(tmp_path):
    doc = _doc(2020)
    column = doc["layout"]["columns"]["flagged"]
    year = JointYear(JointRunPlan(doc), tmp_path)
    for kind in (pa.int8(), pa.int64(), pa.bool_()):
        flags = pa.array([False, True, True] if kind == pa.bool_() else [0, 1, 1], kind)
        assert [r["x"] for r in year._flagged_rows(pa.table({column: flags, "x": [1, 2, 3]}))] == [2, 3]
    with pytest.raises(ValueError, match="must be 0 or 1"):
        year._flagged_rows(pa.table({column: pa.array([0.5, 1.0, 1.0]), "x": [1, 2, 3]}))
    for bad in ([0, 1, None], [0, 2, 1]):
        with pytest.raises(ValueError, match="must be 0 or 1"):
            year._flagged_rows(pa.table({column: bad, "x": [1, 2, 3]}))


# JointYear.score on a hand-built snapshot: each arm's draws, the realized slots, the fitted rho -----------

def _scored_option(stock, terminal, kind="put", strike=97.0):
    """A flagged 2020 option of the one snapshot (2020-01-03, expiry 2020-01-17, range 8-14)."""
    pay = max(strike - terminal, 0.0) if kind == "put" else max(terminal - strike, 0.0)
    return {"symbol": stock, "quote_date": "2020-01-03", "expiry": "2020-01-17", "type": kind, "db": "8-14",
            "actual_calendar_dte": 14, "zb": 0.75, "z": -0.6 if kind == "put" else 0.6, "spot": 100.0,
            "strike": strike, "ST": terminal, "itm": int(pay > 0), "prediction": 0.25, "bid": 0.3, "growth": 1.0,
            "seller_loss": int(pay - 0.3 > 0), "in_cells_2020": 1}


def test_score_gives_each_arm_its_own_draws_and_the_realized_values_their_slots(tmp_path):
    """t draws always cross, independence never, the Gaussian only for A; A alone finished in the money.

    Every history put sits at the scored put's overshoot, so a crossed put lands at 95 and pays 2:
    t: count 3, loss 3 (2 - 0.3); Gaussian: count 1, loss 1.1; independence: count 0, loss -0.9;
    realized: count 1, loss 1.1. One snapshot, so each mean CRPS is |simulated - realized|.
    """
    doc = copy.deepcopy(_doc(2020))
    doc["depth"]["min_depth_rows"] = 2
    plan = JointRunPlan(doc)
    built = plan.consumers()
    history = [{**_scored_option("A", 95.0), "quote_date": d, "expiry": "2019-12-20"}
               for d in ("2019-12-06", "2019-12-09")]
    built["depth"].build(history)
    joined = [_scored_option("A", 95.0), _scored_option("B", 99.0), _scored_option("C", 99.0),
              _scored_option("Z", 95.0),                                    # not in the roster
              _scored_option("C", 99.0, kind="call", strike=103.0)]        # a call cell with no history
    n, tiny = 8, 1e-9
    low, high = [tiny] * n, [1 - tiny] * n
    draws = {"t": {s: low for s in "ABC"}, "gaussian": {"A": low, "B": high, "C": high},
             "independence": {s: high for s in "ABC"}}
    rho = [[1.0, 0.9, 0.1], [0.9, 1.0, 0.5], [0.1, 0.5, 1.0]]
    final = {"roster": ["A", "B", "C"], "draws": draws, "rho": (["A", "B", "C"], rho)}
    calendar = _weekdays("2019-11-01", "2020-01-17")
    out = JointYear(plan, tmp_path / "o").score(built, joined, calendar, final)
    assert out["snapshots"] == 1 and out["empty"] == 0
    assert out["excluded_options"] == {"thin_cell": 1, "roster_absent": 1, "zero_scale": 0}
    row = built["scores"].rows[0]
    assert row["realized"] == {"count": 1.0, "loss": pytest.approx(1.1)}
    expected = {"t": (3, 3 * 1.7), "gaussian": (1, 1.7 - 0.6), "independence": (0, -0.9)}
    for arm, (count, loss) in expected.items():
        assert row["scores"][arm]["count"]["crps"] == pytest.approx(abs(count - 1))
        assert row["scores"][arm]["loss"]["crps"] == pytest.approx(abs(loss - 1.1))
        assert out["summary"]["all"]["all"]["mean"][arm]["count"]["crps"] == pytest.approx(abs(count - 1))
    assert all(out["landing"][arm] == {"disagree": 0, "both_sides": 0} for arm in expected)
    edges = PairCoItm({"groups": doc["pairs"]["groups"]}, ["A", "B", "C"], rho).edges
    assert all(out["pairs"][arm]["edges"] == list(edges) for arm in expected)
    simulated = {arm: sum(g["simulated"] for g in out["pairs"][arm]["groups"].values()) for arm in expected}
    assert simulated == {"t": 3.0, "gaussian": 0.0, "independence": 0.0}
    assert all(sum(g["realized"] for g in out["pairs"][arm]["groups"].values()) == 0 for arm in expected)


# the predictions gates: the manifest count, the pin, one matching run; the real column types -------------

def _prediction_rows():
    """Four 2020 predictions, three flagged, and one quoted in 2019 that the year's bounds leave unread."""
    rows = [{"row": i, "quote_date": d, "expiry": "2020-03-20", "symbol": s, "type": "put", "db": "36-60",
             "in_cells_2020": f, "prediction": 0.25}
            for i, (d, s, f) in enumerate([("2020-02-03", "A", 1), ("2020-02-03", "B", 0),
                                           ("2020-02-04", "A", 1), ("2020-02-05", "C", 1)])]
    return rows + [{**rows[0], "row": 9, "quote_date": "2019-12-30"}]


def _predictions_year(tmp_path, types="real", n=4, runs=("r1",), pinned=True):
    doc = copy.deepcopy(_doc(2020))
    root, pin = _predictions_store(tmp_path, _predictions_table(_prediction_rows(), "in_cells_2020", types), 2020,
                                   n, "panel-dir", runs)
    doc["predictions"].update(root=root, snapshot=pin if pinned else None)
    return JointYear(JointRunPlan(doc), tmp_path / "out")


@pytest.mark.parametrize("types", ["plain", "real", "bool"])
def test_predictions_read_the_real_column_types(tmp_path, types):
    flagged, count, panel, sessions = _predictions_year(tmp_path, types).predictions()
    assert count == 4 and panel == "panel-dir" and sessions == ["2020-02-03", "2020-02-04", "2020-02-05"]
    assert [r["row"] for r in flagged] == [0, 2, 3]


def test_a_relocated_panel_is_read_under_panel_root(tmp_path):
    year = _predictions_year(tmp_path)
    year.plan.doc["predictions"]["carry"]["panel_root"] = str(tmp_path / "moved")
    assert year.predictions()[2] == str(tmp_path / "moved" / "panel-dir")


def test_a_panel_whose_identity_is_not_its_folder_name_refuses(tmp_path):
    from dskit.pipeline.libs.table_panel import TablePanelBuild
    from dskit.pipeline.node import NodeContext

    data = tmp_path / "data" / "symbol=A"
    data.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist([{"symbol": "A", "quote_date": "2018-01-02", "expiry": "2018-02-16",
                                          "z": 0.5, "itm": 1}]), data / "part-0.parquet")
    root, pin = _acquire(tmp_path, "itm-dataset", tmp_path / "data")
    source = {"root": root, "source": "itm-dataset", "stream": "files", "snapshot": pin,
              "include": ["symbol=*/part-0.parquet"], "columns": {n: n for n in ("symbol", "quote_date", "expiry",
                                                                                 "z", "itm")},
              "read_bounds": {"quote_date": {"end_before": "2019-01-01"}}}
    built = TablePanelBuild("panel", {"sources": [source], "features": ["z"], "label": "itm", "time": "quote_date",
                                      "keys": ["symbol", "expiry"], "dates": ["quote_date", "expiry"],
                                      "root": str(tmp_path / "panels")})
    directory = Path(built.run(NodeContext(name="t", asof="2026-01-10", run_dir=str(tmp_path / "r")),
                                       {})["panel"])
    moved = tmp_path / "moved" / directory.name
    shutil.copytree(directory, moved)
    assert len(JointYear.open_panel(moved).time) == 1
    renamed = tmp_path / "moved" / ("0" * 64)
    shutil.copytree(directory, renamed)
    with pytest.raises(ValueError, match="carries identity"):
        JointYear.open_panel(renamed)


@pytest.mark.parametrize("change, message", [
    ({"n": 5}, "holds 4 rows, but the run declares 5"),
    ({"pinned": False}, "acquire first"),
    ({"runs": ("r1", "r2")}, "must match exactly one"),
])
def test_a_predictions_input_the_run_cannot_trust_refuses(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        _predictions_year(tmp_path, **change).predictions()


# the closes store, the history nulls and a flagged excluded series --------------------------------------

def test_a_closes_store_holding_an_excluded_series_refuses(tmp_path):
    book = _closes(["A", "APRN"], _weekdays("2017-01-02", "2017-01-31"))
    root, pin = _acquire(tmp_path, "daily-closes", _closes_files(tmp_path / "c", book)["A"].parent)
    with pytest.raises(ValueError, match=r"holds excluded series \['APRN'\]"):
        _daily(tmp_path, root=root, snapshot=pin).members()
    clean = tmp_path / "clean"
    root, pin = _acquire(clean, "daily-closes", _closes_files(clean / "c", {"A": book["A"]})["A"].parent)
    assert set(_daily(tmp_path, root=root, snapshot=pin).members()) == {"A"}


def test_history_rows_with_a_null_are_left_out_and_counted(tmp_path):
    plan = _history_plan(tmp_path)
    built = plan.consumers()
    fridays = [d for d in _weekdays("2019-10-01", "2019-12-31") if datetime.date.fromisoformat(d).weekday() == 4]
    rows = _dense_rows(plan.doc["snapshots"]["ranges"], _weekdays("2019-10-01", "2019-12-31"), fridays)
    rows = [r for r in rows if r["expiry"] < "2020-01-01"]
    for r in rows[:3]:
        r["z"] = None
    path = tmp_path / "part-0.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    dropped = JointYear(plan, tmp_path / "out").history(built["depth"], {"A": path})[1]
    assert dropped == 3 and built["depth"].rows_read == len(rows) - 3


# the depth history leaves out the excluded series (owner rule of 2026-12-08; ADR-0331 amendment 4) -------

def _history_plan(tmp_path):
    """The 2020 plan with a synthetic pinned exclusion list (the registration's 17 names, APRN among them)."""
    doc = copy.deepcopy(_doc(2020))
    doc["closes"]["excluded_series"] = _excluded_list(tmp_path)
    return JointRunPlan(doc)


def _history_members(tmp_path, stocks):
    """Write one dataset member per ``{stock: terminal}``: dense 2019Q4 crossed puts, plus 2020 rows never read."""
    plan = JointRunPlan(_doc(2020))
    sessions = _weekdays("2019-10-01", "2020-01-31")
    fridays = [d for d in _weekdays("2019-10-01", "2020-04-30") if datetime.date.fromisoformat(d).weekday() == 4]
    members = {}
    for stock, terminal in stocks.items():
        rows = [{**r, "symbol": stock, "ST": terminal}
                for r in _dense_rows(plan.doc["snapshots"]["ranges"], sessions, fridays)]
        path = tmp_path / f"symbol={stock}" / "part-0.parquet"
        path.parent.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
        members[stock] = path
    return members


def _poisoned(tmp_path, stock):
    """A member file no reader can open: reading it at all fails."""
    path = tmp_path / f"symbol={stock}" / "part-0.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a parquet file")
    return path


def _recomputed(plan, members):
    """Rebuild the depth history directly from ``members``' rows: (sessions, the table), no JointYear."""
    depth = plan.consumers()["depth"]
    sessions, rows = set(), []
    for path in members.values():
        for row in pq.read_table(path).to_pylist():
            if depth.start <= row["quote_date"] < depth.before:
                sessions.add(row["quote_date"])
                if row["expiry"] < depth.before:
                    rows.append({c: row[c] for c in depth.columns()})
    return sorted(sessions), depth.build(rows)


def _same_table(a, b):
    """Two depth tables are equal: the same cells, counts and every cell's sorted overshoots."""
    assert a.report() == b.report() and a.report()["rows_read"] > 0
    assert {c: v.tolist() for c, v in a._values.items()} == {c: v.tolist() for c, v in b._values.items()}


def test_the_depth_history_never_reads_an_excluded_member_and_names_it(tmp_path):
    """APRN's member cannot be opened, so any read of it fails; the history is A's alone and names APRN."""
    plan = _history_plan(tmp_path)
    assert "APRN" in plan.closes().excluded()
    members = _history_members(tmp_path, {"A": 95.0})
    members["APRN"] = _poisoned(tmp_path, "APRN")
    depth = plan.consumers()["depth"]
    out = JointYear(plan, tmp_path / "out").history(depth, members)
    expected_sessions, expected = _recomputed(plan, {"A": members["A"]})
    assert out[:2] == (expected_sessions, 0)
    _same_table(depth, expected)
    assert out[2:] == (["APRN"],)


def test_the_history_equals_a_recomputation_over_the_kept_members(tmp_path):
    """APRN and CHK.1 are readable and would move the overshoots if read; the table is A and B's alone."""
    plan = _history_plan(tmp_path)
    members = _history_members(tmp_path, {"A": 95.0, "B": 93.0, "APRN": 80.0, "CHK.1": 70.0})
    depth = plan.consumers()["depth"]
    out = JointYear(plan, tmp_path / "out").history(depth, members)
    expected_sessions, expected = _recomputed(plan, {k: members[k] for k in ("A", "B")})
    assert out[:2] == (expected_sessions, 0)
    _same_table(depth, expected)
    assert out[2:] == (["APRN", "CHK.1"],)


def test_with_no_excluded_member_the_history_is_unchanged_and_names_none(tmp_path):
    """17 series are declared, none is a member: every member is read and none is named (only skipped ones are)."""
    plan = _history_plan(tmp_path)
    assert len(plan.closes().excluded()) == 17
    members = _history_members(tmp_path, {"A": 95.0, "B": 93.0})
    depth = plan.consumers()["depth"]
    out = JointYear(plan, tmp_path / "out").history(depth, members)
    expected_sessions, expected = _recomputed(plan, members)
    assert out[:2] == (expected_sessions, 0)
    _same_table(depth, expected)
    assert out[2:] == ([],)


def test_a_flagged_excluded_series_leaves_the_cells_and_is_named(tmp_path):
    doc = copy.deepcopy(_doc(2020))
    doc["closes"]["excluded_series"] = _excluded_list(tmp_path)
    year = JointYear(JointRunPlan(doc), tmp_path / "out")
    cells, excluded = year.cells([{"symbol": s} for s in ("B", "APRN", "A", "B")])
    assert cells == ["A", "B"] and excluded == ["APRN"]


def test_the_years_name_the_nearest_correlation_repair_for_every_candidate():
    # owner 2026-12-08 (ADR-0331 amendment 3): the uniform shrink needed 0.83 in the 2022Q4 pilot
    plan = JointRunPlan(_doc(2023))
    assert {c["repair"]["id"] for c in plan.candidates()} == {"nearest_correlation"}
    doc = _doc(2023)
    del doc["candidates"]["repair"]
    assert all("repair" not in c for c in JointRunPlan(doc).candidates())


# the trailing rank window (ADR-0331 amendment 5) ----------------------------------------------------------

#: The identities of the four 11 December documents, as their 11 December run reports recorded them.
DECEMBER_11_IDENTITIES = {
    2020: "0519bbce512a14549c2ebb0eefdfa3c3923f726f04660233acc12569686a019a",
    2021: "fd1bcc90235adcaa34dbcb57adff05cb33705d9314449ccf99883fde5f5cc609",
    2022: "4ee331e951e52ea47b584b26e4ad65592e9d89ba5ed7231212902db2347d2712",
    2023: "a55a46bb75b494db4a9554183ae896c114a3645900fe9ea8da1bc84ab3fed233",
}


def _trailing(doc, days):
    """Return a copy of ``doc`` with ``ranks.trailing_days`` set to ``days``."""
    doc = copy.deepcopy(doc)
    doc["ranks"]["trailing_days"] = days
    return doc


def _days_before(day, days):
    return (datetime.date.fromisoformat(day) - datetime.timedelta(days=days)).isoformat()


class _Stop(Exception):
    """Raised in place of a Julia launch: the record is written, nothing is fitted."""


def _no_launch(monkeypatch):
    def stop(self, path):
        raise _Stop(str(path))
    monkeypatch.setattr(JointYear, "_launch", stop)


def _record_index(directory):
    from dskit.pipeline.libs.copula import RECORD_INDEX
    return json.loads((directory / "record" / RECORD_INDEX).read_text())


@pytest.mark.parametrize("u", YEARS)
def test_without_trailing_days_the_identity_is_the_11_december_one(u):
    assert JointRunPlan(_doc(u)).identity() == DECEMBER_11_IDENTITIES[u]


@pytest.mark.parametrize("u", YEARS)
def test_without_trailing_days_every_record_s_params_are_unchanged(u):
    doc = _doc(u)
    plan = JointRunPlan(doc)
    ranks = {k: v for k, v in doc["ranks"].items() if k != "notes"}
    cutoffs = [(f.start, f.end_before) for f in plan.folds()] + [(plan.year[0], plan.year[0])]
    for train_before, score_before in cutoffs:
        assert plan.record_params(["A", "B"], train_before, score_before, HEX, HEX) == {
            **ranks, "cells": ["A", "B"], "train_before": train_before, "score_before": score_before,
            "config_hash": HEX, "declaration_hash": HEX}
        assert plan.record_start(train_before) == ranks["start"]


def test_the_record_starts_at_the_later_of_ranks_start_and_the_trailing_window():
    plan = JointRunPlan(_trailing(_doc(2023), 730))
    folds = {f.name: f for f in plan.folds()}

    def start(train_before):
        params = plan.record_params(["A", "B"], train_before, train_before, HEX, HEX)
        RankRecord(params)
        assert "trailing_days" not in params and plan.record_start(train_before) == params["start"]
        return params["start"]

    assert start(folds["2018Q1"].start) == "2017-01-01"   # the window reaches 2016-01-01: before ranks.start
    assert start(folds["2019Q1"].start) == "2017-01-01"   # exactly ranks.start
    assert start(folds["2019Q2"].start) == "2017-04-01"   # the window binds
    assert start(folds["2022Q3"].start) == "2020-07-01"
    assert start(plan.year[0]) == "2021-01-01"             # the final fit's record


def test_trailing_days_changes_the_identity_and_nothing_but_the_records():
    doc = _doc(2021)
    plain, trailing = JointRunPlan(doc), JointRunPlan(_trailing(doc, 730))
    assert trailing.identity() != plain.identity()
    assert trailing.identity() != JointRunPlan(_trailing(doc, 731)).identity()
    assert trailing.consumer_params() == plain.consumer_params()   # snapshots, depth, join, pairs, scores
    assert trailing.closes().params == plain.closes().params      # closes still read from ranks.start
    assert trailing.closes().start == doc["ranks"]["start"]
    assert trailing.candidates() == plain.candidates()            # min_overlap stays min_history
    assert trailing.horizons().horizons == plain.horizons().horizons
    assert [f.name for f in trailing.folds()] == [f.name for f in plain.folds()]


@pytest.mark.parametrize("value", [0, -730, 730.0, 1.5, True, False, "730", None, [730]])
def test_a_trailing_days_that_is_not_a_whole_positive_number_of_days_refuses(value):
    with pytest.raises(ValueError, match="ranks.trailing_days"):
        JointRunPlan(_trailing(_doc(2020), value))


def test_an_unknown_ranks_key_still_refuses():
    doc = copy.deepcopy(_doc(2020))
    doc["ranks"]["trailing"] = 730
    plan = JointRunPlan(doc)
    with pytest.raises(ValueError, match="trailing"):
        RankRecord(plan.record_params(["A", "B"], "2019-01-01", "2019-04-01", HEX, HEX))


def test_record_values_keep_only_the_record_s_window():
    plan = JointRunPlan(_trailing(_doc(2020), 400))
    book = _closes(["A", "B"], _weekdays("2017-01-02", "2019-06-28"))
    first = _days_before("2019-04-01", 400)
    kept = plan.record_values(book, "2019-04-01")
    assert kept == {n: [(d, c) for d, c in s if d >= first] for n, s in book.items()}
    assert book["A"][0][0] < first                                # the input is not touched
    unbounded = JointRunPlan(_doc(2020))
    assert unbounded.record_values(book, "2019-04-01") == book


def test_a_stock_short_of_min_history_inside_the_window_is_absent_as_a_late_listed_one_is(tmp_path):
    """Inside the window a stock with too few training returns, or none, leaves the roster as it does today."""
    days = _weekdays("2017-01-02", "2019-06-28")
    book = _closes(["A", "B", "C", "D"], days)
    book["C"] = [p for p in book["C"] if p[0] >= "2019-01-15"]   # listed late: few returns in either record
    book["D"] = [p for p in book["D"] if p[0] < "2018-01-02"]    # delisted before the window opens
    window = ("2019-04-01", "2019-07-01")
    results = {}
    for label, doc in (("full", _doc(2020)), ("trailing", _trailing(_doc(2020), 400))):
        plan = JointRunPlan(doc)
        params = plan.record_params(list(book), *window, HEX, HEX)
        results[label] = RankRecord(params).write(tmp_path / label, plan.record_values(book, window[0]))
    full, trailing = results["full"], results["trailing"]
    assert trailing["absent"]["C"] == full["absent"]["C"]
    assert trailing["absent"]["C"].endswith("below min_history 125")
    assert trailing["absent"]["D"] == "no values" and "D" in full["roster"]
    assert trailing["roster"] == ["A", "B"]


def _year_inputs(tmp_path, doc):
    book = _closes(["A", "B", "C"], _weekdays("2016-06-01", "2019-12-31"))
    members = _closes_files(tmp_path / "c", book)
    closes = DailyCloses({**{k: v for k, v in doc["closes"].items() if k != "notes"},
                          "start": doc["ranks"]["start"], "excluded_series": _excluded_list(tmp_path)})
    return closes, members


def test_a_fold_s_record_holds_nothing_before_the_trailing_start(tmp_path, monkeypatch):
    _no_launch(monkeypatch)
    plan = JointRunPlan(_trailing(_doc(2020), 400))
    closes, members = _year_inputs(tmp_path, plan.doc)
    windows = {w.name: (k, w) for k, w in enumerate(plan.folds(), 1)}
    k, window = windows["2019Q2"]
    year = JointYear(plan, tmp_path / "out")
    with pytest.raises(_Stop):
        year.fold(k, window, ["A", "B", "C"], closes, members)
    index = _record_index(tmp_path / "out" / "folds" / "2019Q2")
    first = _days_before(window.start, 400)
    assert index["date_range"]["min"] == _weekdays(first, window.start)[0]
    assert all(e["date"] >= first for e in index["sessions"])


def test_the_final_record_holds_nothing_before_the_trailing_start(tmp_path, monkeypatch):
    _no_launch(monkeypatch)
    plan = JointRunPlan(_trailing(_doc(2020), 400))
    closes, members = _year_inputs(tmp_path, plan.doc)
    year = JointYear(plan, tmp_path / "out")
    with pytest.raises(_Stop):
        year.final(["A", "B", "C"], closes, members, {"t": plan.candidates()[5]})
    index = _record_index(tmp_path / "out" / "final")
    first = _days_before(plan.year[0], 400)
    assert index["date_range"]["min"] == _weekdays(first, plan.year[0])[0]
    # without the window the same inputs start the record at ranks.start
    plain = JointRunPlan(_doc(2020))
    with pytest.raises(_Stop):
        JointYear(plain, tmp_path / "plain").final(["A", "B", "C"], closes, members, {"t": plain.candidates()[5]})
    assert _record_index(tmp_path / "plain" / "final")["date_range"]["min"] == "2017-01-02"


@pytest.mark.skipif(_julia() is None, reason="julia is not installed")
def test_a_trailing_pilot_fits_through_the_real_julia_task(synthetic_year, tmp_path):
    doc, _ = synthetic_year
    doc = _trailing(doc, 400)                       # 2017Q4 trains from 2016-08-27, after ranks.start 2016-01-01
    out = JointYear(JointRunPlan(doc), tmp_path / "pilot", executable=_julia()).pilot("2017Q4")
    assert set(out["fold"]["values"]) == {c["id"] for c in JointRunPlan(doc).candidates()}
    assert out["fold"]["roster"] == 3 and out["fold"]["absent"] == {}
    # fewer sessions before the fold's first held-out one than the record from ranks.start holds
    plain = JointYear(JointRunPlan(synthetic_year[0]), tmp_path / "plain", executable=_julia()).pilot("2017Q4")
    assert out["fold"]["fit_cutoff"] < plain["fold"]["fit_cutoff"]


@pytest.mark.parametrize("value", [10 ** 6, 10 ** 9])
def test_a_trailing_window_whose_start_cannot_be_computed_refuses_at_the_plan(value):
    with pytest.raises(ValueError, match="ranks.trailing_days"):
        JointRunPlan(_trailing(_doc(2020), value))


def test_a_trailing_window_shorter_than_min_history_refuses_at_the_plan():
    doc = _doc(2020)
    least = doc["ranks"]["min_history"]
    with pytest.raises(ValueError, match="min_history"):
        JointRunPlan(_trailing(doc, least - 1))
    JointRunPlan(_trailing(doc, least))


def test_a_cell_whose_values_all_precede_the_window_stays_as_an_empty_list():
    plan = JointRunPlan(_trailing(_doc(2020), 400))
    book = _closes(["A", "D"], _weekdays("2017-01-02", "2019-06-28"))
    book["D"] = [p for p in book["D"] if p[0] < "2018-01-02"]
    kept = plan.record_values(book, "2019-04-01")
    assert set(kept) == {"A", "D"} and kept["D"] == []


def test_a_stock_with_nothing_inside_the_window_is_reported_absent_with_no_values(tmp_path):
    """A stock delisted before the window and one with nothing to read are both absent for "no values"."""
    plan = JointRunPlan(_trailing(_doc(2020), 400))
    book = _closes(["A", "B", "C", "D", "E"], _weekdays("2016-06-01", "2019-12-31"))
    book["D"] = [p for p in book["D"] if p[0] < "2018-01-02"]   # read, then cut: all before 2018-02-25
    book["E"] = [p for p in book["E"] if p[0] < "2017-01-01"]   # nothing read: all before ranks.start
    members = _closes_files(tmp_path / "c", book)
    closes = DailyCloses({**{k: v for k, v in plan.doc["closes"].items() if k != "notes"},
                          "start": plan.doc["ranks"]["start"], "excluded_series": _excluded_list(tmp_path)})
    year = JointYear(plan, tmp_path / "out")
    result, _, missing, values = year._record(tmp_path / "out" / "r", list(book), "2019-04-01", "2019-07-01",
                                              closes, members)
    assert missing == [] and values["D"] == [] and values["E"] == []
    assert result["absent"] == {"D": "no values", "E": "no values"}
    assert result["roster"] == ["A", "B", "C"]


def test_without_trailing_days_a_document_lacking_ranks_start_constructs_as_before():
    """The window check runs only when ranks.trailing_days is set: no new failure mode for other documents."""
    doc = copy.deepcopy(_doc(2020))
    del doc["ranks"]["start"]
    plan = JointRunPlan(doc)
    assert plan.year == ("2020-01-01", "2021-01-01")
