"""The scenario wealth nodes (ADR-0333): E and K under a CVaR cap, through the fake worker.

Every expectation is an acceptance case of ADR-0333, restated by hand (w0 = b[w] = 1000,
alpha = 0.75, four equally likely scenarios). The fake worker solves by brute force, so
the answers are real. The cross-worker class runs the same cases against the real Julia
worker and is skipped by name when Julia or the package is absent.
"""

from __future__ import annotations

import math

import pytest

from dskit.pipeline.libs import jump, pyomo
from dskit.pipeline.libs.jump import DEFAULT_SOLVER, JuliaWorker, WorkerRefusal
from dskit.pipeline.libs.jump_scenario import (
    NODE_KINDS,
    JumpScenarioEnvelope,
    JumpScenarioMean,
    JumpScenarioWealth,
    ScenarioBook,
)
from dskit.pipeline.node import NodeContext
from tests.pipeline_libs.test_jump import (
    FAKE_START_TIMEOUT,
    JULIA,
    JULIA_PACKAGE_DIR,
    JULIA_START_TIMEOUT,
    _no_julia_reason,
    _scratch_dirs,
    fake_command,
)

W0 = 1000.0
ALPHA = 0.75

#: Tolerances in the template's own words: the cap and the parity are engineering checks.
CHECKS = {"cap_tolerance": 1e-9, "parity_tolerance": 1e-6}
#: Case 2's envelope over [0.1, 1.9] x w0 (geometric knots, a core band, a knot at w0).
WIDE = {"wealth_lo": 0.1, "wealth_hi": 1.9, "n_tangents": 32, "core": 1.5,
        "envelope_tolerance": 0.01}


@pytest.fixture(autouse=True)
def _no_worker_outlives_a_test():
    before = _scratch_dirs()
    yield
    jump._POOL.close_all()
    assert _scratch_dirs() <= before


def _ctx(tmp_path):
    return NodeContext(name="t", asof="2019-07-01", run_dir=str(tmp_path / "run"))


def _book(profit, base=None, upper=None, ids=None):
    n = len(profit[0])
    return ScenarioBook(contracts=ids or [f"c{i + 1}" for i in range(len(profit))],
                        profit=profit, base_wealth=base or [W0] * n,
                        upper=upper or [10] * len(profit))


class _Fed:
    """The book comes from the inputs: the node under test is the pack's own lifecycle."""

    worker_command = fake_command()
    start_timeout = FAKE_START_TIMEOUT

    def scenario_book(self, ctx, inputs):
        return inputs["book"]


class FedMean(_Fed, JumpScenarioMean):
    pass


class FedEnvelope(_Fed, JumpScenarioEnvelope):
    pass


def _mean(beta, **extra):
    return FedMean("e", {"alpha": ALPHA, "beta": beta, **CHECKS, **extra})


def _envelope(beta, **extra):
    return FedEnvelope("k", {"alpha": ALPHA, "beta": beta, **CHECKS, **WIDE, **extra})


def _units(out):
    return {row["contract"]: row["units"] for row in out["positions"]}


def _kelly(x):
    return (3 * math.log(1 + x / 10) + math.log(1 - x / 10)) / 4


# -- units ----------------------------------------------------------------------------


def test_weighted_cvar_is_public_and_the_private_name_is_its_alias():
    assert pyomo._weighted_cvar is pyomo.weighted_cvar
    assert "weighted_cvar" in pyomo.__all__


def test_the_pack_registers_no_kind_the_book_is_the_childs():
    assert NODE_KINDS == ()
    for cls in (JumpScenarioWealth, JumpScenarioMean, JumpScenarioEnvelope):
        with pytest.raises(TypeError):
            cls("x", {"alpha": ALPHA, "beta": 0.1, **CHECKS, **WIDE})


@pytest.mark.parametrize("params, needle", [
    ({"alpha": None}, "alpha"), ({"alpha": 0.0}, "alpha"), ({"alpha": 1.0}, "alpha"),
    ({"alpha": True}, "alpha"), ({"beta": None}, "beta"), ({"beta": -0.1}, "beta"),
    ({"cap_tolerance": -1.0}, "cap_tolerance"), ({"parity_tolerance": None}, "parity_tolerance"),
    ({"w0": 1000.0}, "w0"),
])
def test_mean_params_refuse_by_name(params, needle):
    problems = FedMean.validate_params({"alpha": ALPHA, "beta": 0.1, **CHECKS, **params})
    assert problems and any(needle in p for p in problems)


@pytest.mark.parametrize("params, needle", [
    ({"wealth_lo": None}, "wealth_lo"), ({"wealth_lo": 0.0}, "wealth_lo"),  # y <= 0
    ({"wealth_lo": -0.5}, "wealth_lo"), ({"wealth_lo": 1.0}, "wealth_lo"),
    ({"wealth_hi": 0.9}, "wealth_hi"), ({"n_tangents": 1}, "n_tangents"),
    ({"n_tangents": 2.0}, "n_tangents"), ({"core": 1.0}, "core"),
    ({"envelope_tolerance": None}, "envelope_tolerance"),
])
def test_envelope_params_refuse_by_name(params, needle):
    problems = FedEnvelope.validate_params({"alpha": ALPHA, "beta": 0.1, **CHECKS, **WIDE, **params})
    assert problems and any(needle in p for p in problems)


def test_the_wide_envelope_is_valid():
    assert FedEnvelope.validate_params({"alpha": ALPHA, "beta": 0.1, **CHECKS, **WIDE}) == []
    assert FedMean.validate_params({"alpha": ALPHA, "beta": 0.1, **CHECKS}) == []


@pytest.mark.parametrize("kwargs, needle", [
    ({"profit": [[1.0, 2.0], [1.0]]}, "profit"),                    # ragged
    ({"profit": [[1.0, math.nan]]}, "profit"),                      # not finite
    ({"base_wealth": [W0]}, "base_wealth"),                         # scenario dims disagree
    ({"base_wealth": [0.0, 0.0]}, "w0"),
    ({"upper": [-1]}, "upper"), ({"upper": [1.5]}, "upper"), ({"upper": [True]}, "upper"),
    ({"contracts": ["a", "a"], "profit": [[1.0, 2.0], [1.0, 2.0]], "upper": [1, 1]}, "contracts"),
    ({"contracts": ["a", "b"]}, "contracts"),                       # contract dims disagree
    ({"profit": [[]], "base_wealth": []}, "scenario"),
])
def test_a_malformed_book_refuses_by_name(kwargs, needle):
    base = {"contracts": ["a"], "profit": [[1.0, 2.0]], "base_wealth": [W0, W0], "upper": [1]}
    with pytest.raises(ValueError, match=needle):
        ScenarioBook(**{**base, **kwargs})


# -- the acceptance cases, through the fake worker ----------------------------------------


def test_case_1_the_cvar_cap_binds(tmp_path):
    node = _mean(0.08)
    out = node.run(_ctx(tmp_path), {"book": _book([[20.0, 20.0, 20.0, -40.0]])})
    m = out["metrics"]
    assert _units(out) == {"c1": 2}
    assert m["objective"] == pytest.approx(10.0, abs=1e-9)
    assert m["expected_profit"] == pytest.approx(10.0, abs=1e-9)
    # Finding 3: the recomputed CVaR value is compared, never the solver's eta or excess.
    assert m["cvar"] == pytest.approx(80.0, abs=1e-9) and m["cvar_cap"] == pytest.approx(80.0)
    assert m["cap_slack"] == pytest.approx(0.0, abs=1e-9)
    assert m["eta"] == pytest.approx(-40.0)  # the evaluator's 0.75 quantile of (-40, -40, -40, 80)
    assert node.solve_record.termination == "OPTIMAL"
    out = _mean(1.0).run(_ctx(tmp_path), {"book": _book([[20.0, 20.0, 20.0, -40.0]])})
    assert _units(out) == {"c1": 10} and out["metrics"]["objective"] == pytest.approx(50.0)


def test_case_2_k_and_e_differ(tmp_path):
    book = _book([[100.0, 100.0, 100.0, -100.0]], upper=[9])
    e = _mean(1.0).run(_ctx(tmp_path), {"book": book})
    assert _units(e) == {"c1": 9} and e["metrics"]["objective"] == pytest.approx(450.0)
    k = _envelope(1.0).run(_ctx(tmp_path), {"book": book})
    assert _units(k) == {"c1": 5}
    assert k["metrics"]["objective"] == pytest.approx(_kelly(5), abs=1e-12)  # exact ln, recomputed
    assert k["metrics"]["mean_log_wealth"] == pytest.approx(0.130812, abs=1e-6)
    assert _kelly(5) > max(_kelly(4), _kelly(6))
    assert 0 <= k["metrics"]["envelope_gap"] <= WIDE["envelope_tolerance"]
    assert k["metrics"]["min_wealth_ratio"] == pytest.approx(0.5)
    assert k["metrics"]["max_wealth_ratio"] == pytest.approx(1.5)


def test_case_3_beta_acts_as_the_kelly_fraction(tmp_path):
    book = _book([[100.0, 100.0, 100.0, -100.0]], upper=[9])
    k = _envelope(0.3).run(_ctx(tmp_path), {"book": book})
    assert _units(k) == {"c1": 3} and k["metrics"]["cvar"] == pytest.approx(300.0)


def test_case_4_a_sure_gain_fills_to_the_displayed_size(tmp_path):
    book = _book([[5.0, 1.0, 2.0, 3.0]], upper=[7])
    for node in (_mean(1.0), _envelope(1.0)):
        assert _units(node.run(_ctx(tmp_path), {"book": book})) == {"c1": 7}


def test_case_5_both_sides_of_one_quote_at_most_one_is_taken(tmp_path):
    value = [150.0, 150.0, 150.0, 0.0]
    book = _book([[v - 91.0 for v in value], [79.0 - v for v in value]], upper=[5, 5],
                 ids=["q:buy", "q:sell"])
    for node in (_mean(1.0), _envelope(1.0)):
        units = _units(node.run(_ctx(tmp_path), {"book": book}))
        assert set(units) == {"q:buy"}


def test_a_held_book_over_the_cap_is_the_named_hold_refusal_before_any_worker(tmp_path):
    # w0 = 900; x = 0 already has CVaR 300 > beta w0 = 90: hold, never a silent no-trade.
    book = _book([[10.0, 10.0, 10.0, -10.0]], base=[1000.0, 1000.0, 1000.0, 600.0])
    for node in (_mean(0.1), _envelope(0.1)):
        node.worker_command = ["/nonexistent/worker"]  # a start would refuse as `start`
        with pytest.raises(WorkerRefusal, match="hold, cap breached by held book") as refused:
            node.run(_ctx(tmp_path), {"book": book})
        assert refused.value.kind == "hold" and node.solve_record is None


def test_no_contracts_holds_cash_without_a_worker(tmp_path):
    node = _mean(0.1)
    node.worker_command = ["/nonexistent/worker"]
    book = ScenarioBook(contracts=[], profit=[], base_wealth=[W0] * 4, upper=[])
    out = node.run(_ctx(tmp_path), {"book": book})
    assert out["positions"] == [] and out["metrics"]["objective"] == 0.0
    assert node.solve_record is None


def test_k_below_the_knot_range_is_refused_not_reported(tmp_path):
    # Finding 4: knots over [0.5, 1.5] x w0 leave the envelope flat-to-rising past them, so K
    # fills to 15 where W / w0 = 0.1; the recompute refuses instead of reporting it.
    node = _envelope(1.0, wealth_lo=0.5, wealth_hi=1.5)
    with pytest.raises(WorkerRefusal, match="outside the envelope's range") as refused:
        node.run(_ctx(tmp_path), {"book": _book([[100.0, 100.0, 100.0, -60.0]], upper=[15])})
    assert refused.value.kind == "envelope_range"


def test_k_with_a_scenario_at_or_below_zero_wealth_is_refused(tmp_path):
    # Owner answer 2(a): knots hugging w0 make the envelope near linear, so K takes all ten
    # units and the down scenario ends at W = -1000.
    node = _envelope(3.0, wealth_lo=0.9, wealth_hi=1.1, core=1.05)
    with pytest.raises(WorkerRefusal, match="W <= 0") as refused:
        node.run(_ctx(tmp_path), {"book": _book([[100.0, 100.0, 100.0, -200.0]])})
    assert refused.value.kind == "ruin"


def test_k_refuses_a_gap_above_its_tolerance(tmp_path):
    node = _envelope(1.0, n_tangents=2, core=1.01, envelope_tolerance=1e-12)
    with pytest.raises(WorkerRefusal, match="envelope") as refused:
        node.run(_ctx(tmp_path), {"book": _book([[100.0, 100.0, 100.0, -100.0]], upper=[9])})
    assert refused.value.kind == "envelope_gap"


def test_a_solution_that_breaks_the_cap_is_refused(tmp_path, monkeypatch):
    node = _mean(0.08)
    real = jump.LiveModel.solve

    def lying(self, limits=None):
        solution, record = real(self, limits)
        return {"units": [10]}, record

    monkeypatch.setattr(jump.LiveModel, "solve", lying)
    with pytest.raises(WorkerRefusal) as refused:
        node.run(_ctx(tmp_path), {"book": _book([[20.0, 20.0, 20.0, -40.0]])})
    assert refused.value.kind in ("cap", "parity")


@pytest.mark.parametrize("solution", [None, {}, {"units": None}, {"units": [2, 0]},
                                      {"units": [2.5]}, {"units": [11]}, {"units": [-1]},
                                      {"units": [True]}, {"units": [2], "eta": 0.0}])
def test_a_solution_of_the_wrong_shape_is_refused(tmp_path, monkeypatch, solution):
    node = _mean(0.08)
    real = jump.LiveModel.solve

    def wrong(self, limits=None):
        return solution, real(self, limits)[1]

    monkeypatch.setattr(jump.LiveModel, "solve", wrong)
    with pytest.raises(WorkerRefusal) as refused:
        node.run(_ctx(tmp_path), {"book": _book([[20.0, 20.0, 20.0, -40.0]])})
    assert refused.value.kind == "solution"


def test_the_payload_is_the_book_and_the_tangents(tmp_path):
    node = _envelope(1.0)
    book = _book([[100.0, 100.0, 100.0, -100.0]], upper=[9])
    node._book = book
    data = node.payload({}, node.params)
    assert set(data) == {"contracts", "profit", "base_wealth", "upper", "tangent_intercept",
                         "tangent_slope"}
    env = pyomo.TangentEnvelope(W0, 1.0, 0.1 * W0, 1.9 * W0, 32, 1.5)
    assert data["tangent_slope"] == pytest.approx(list(env.slope))
    assert data["tangent_intercept"] == pytest.approx(list(env.intercept))
    assert data["upper"] == [9] and data["profit"] == [[100.0, 100.0, 100.0, -100.0]]


# -- the same cases on both workers --------------------------------------------------------

WORKERS = (
    pytest.param("fake", id="fake"),
    pytest.param("julia", id="julia", marks=[
        pytest.mark.skipif(JULIA is None, reason=_no_julia_reason("the scenario programs' parity")),
        pytest.mark.skipif(not (JULIA_PACKAGE_DIR / "Project.toml").is_file(),
                           reason=f"the Julia package {JULIA_PACKAGE_DIR} is not built")]),
)

PARITY_OPTIONS = {"mip_rel_gap": 0, "threads": 1, "random_seed": 0}
PARITY_TIMEOUT = 120.0


@pytest.fixture()
def worker(request):
    command = fake_command() if request.param == "fake" else JuliaWorker.default_command()
    made = JuliaWorker(command)
    made.start_wait = FAKE_START_TIMEOUT if request.param == "fake" else JULIA_START_TIMEOUT
    yield made
    made.close()


def _solve(worker, program, data, beta):
    with worker.open(program, data, {"alpha": ALPHA, "beta": beta}, DEFAULT_SOLVER,
                     PARITY_OPTIONS, timeout=PARITY_TIMEOUT,
                     start_timeout=worker.start_wait) as model:
        return model.solve({"time_limit": 30.0})


def _wire(profit, base=None, upper=None, knots=None):
    book = _book(profit, base, upper)
    data = {"contracts": list(book.contracts), "profit": [list(r) for r in book.profit],
            "base_wealth": list(book.base_wealth), "upper": list(book.upper)}
    if knots is not None:
        w0 = sum(data["base_wealth"]) / len(data["base_wealth"])
        data["tangent_intercept"] = [math.log(y) - 1 for y in knots]
        data["tangent_slope"] = [1 / (y * w0) for y in knots]
    return data


CASE2_KNOTS = [k / 10 for k in range(1, 20)]


@pytest.mark.parametrize("worker", WORKERS, indirect=True)
class TestScenarioParity:
    """What ADR-0333 fixes, asserted identically of the fake and of the Julia worker.

    The cap row's slack is compared only where it binds: eta and the excess are not unique
    at an optimum, so a solver may report less slack than the fake's exact CVaR.
    """

    def test_describe(self, worker):
        for program, extra in (("scenario_mean_wealth", set()),
                               ("scenario_envelope_wealth", {"tangent_intercept", "tangent_slope"})):
            d = worker.describe(program, start_timeout=worker.start_wait)
            assert d["variables"] == {"units": {"index": ["contract"], "domain": "integer"}}
            assert set(d["schema"]["fields"]) == {"contracts", "profit", "base_wealth", "upper"} | extra
            assert d["components"] == [] and d["update"] is False

    def test_case_1(self, worker):
        solution, record = _solve(worker, "scenario_mean_wealth",
                                  _wire([[20.0, 20.0, 20.0, -40.0]]), 0.08)
        assert solution == {"units": [2]}
        assert record.objective == pytest.approx(10.0, abs=1e-6)
        assert (record.variables, record.constraints) == (1 + 2 * 4 + 1, 2 * 4 + 1)
        row = record.binding[0]
        assert (row["name"], row["rows"], row["binding"]) == ("cvar", 1, 1)
        assert row["min_slack"] == pytest.approx(0.0, abs=1e-9)

    def test_case_2_and_3(self, worker):
        data = _wire([[100.0, 100.0, 100.0, -100.0]], upper=[9], knots=CASE2_KNOTS)
        e = {k: v for k, v in data.items() if not k.startswith("tangent")}
        assert _solve(worker, "scenario_mean_wealth", e, 1.0)[0] == {"units": [9]}
        solution, record = _solve(worker, "scenario_envelope_wealth", data, 1.0)
        assert solution == {"units": [5]}
        assert record.objective == pytest.approx(_kelly(5), abs=1e-6)
        assert [(r["name"], r["rows"]) for r in record.binding] == [("cvar", 1), ("envelope", 4 * 19)]
        assert (record.variables, record.constraints) == (1 + 3 * 4 + 1, 2 * 4 + 1 + 4 * 19)
        assert _solve(worker, "scenario_envelope_wealth", data, 0.3)[0] == {"units": [3]}

    def test_case_5(self, worker):
        value = [150.0, 150.0, 150.0, 0.0]
        data = _wire([[v - 91.0 for v in value], [79.0 - v for v in value]], upper=[5, 5])
        assert _solve(worker, "scenario_mean_wealth", data, 1.0)[0] == {"units": [5, 0]}

    def test_a_held_book_over_the_cap_is_infeasible(self, worker):
        data = _wire([[10.0, 10.0, 10.0, -10.0]], base=[1000.0, 1000.0, 1000.0, 600.0])
        solution, record = _solve(worker, "scenario_mean_wealth", data, 0.1)
        assert solution == {"units": None} and record.termination == "INFEASIBLE"
        assert record.objective is None and record.binding[0]["min_slack"] is None

    def test_refusals(self, worker):
        data = _wire([[20.0, 20.0, 20.0, -40.0]])
        for params in ({"alpha": 1.0, "beta": 0.1}, {"alpha": ALPHA, "beta": -1.0},
                       {"alpha": ALPHA}, {"alpha": ALPHA, "beta": 0.1, "w0": W0}):
            with pytest.raises(WorkerRefusal, match=r"\(bad_request\)"):
                worker.open("scenario_mean_wealth", data, params, DEFAULT_SOLVER, PARITY_OPTIONS,
                            timeout=PARITY_TIMEOUT, start_timeout=worker.start_wait)
        for bad in ({**data, "upper": [-1]}, {**data, "base_wealth": [0.0] * 4}):
            with pytest.raises(WorkerRefusal, match=r"\(bad_data\)"):
                worker.open("scenario_mean_wealth", bad, {"alpha": ALPHA, "beta": 0.1},
                            DEFAULT_SOLVER, PARITY_OPTIONS, timeout=PARITY_TIMEOUT,
                            start_timeout=worker.start_wait)
        bad = _wire([[20.0, 20.0, 20.0, -40.0]], knots=CASE2_KNOTS)
        bad["tangent_slope"] = [0.0] + bad["tangent_slope"][1:]
        with pytest.raises(WorkerRefusal, match=r"\(bad_data\)"):
            worker.open("scenario_envelope_wealth", bad, {"alpha": ALPHA, "beta": 0.1},
                        DEFAULT_SOLVER, PARITY_OPTIONS, timeout=PARITY_TIMEOUT,
                        start_timeout=worker.start_wait)
