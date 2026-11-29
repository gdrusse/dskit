"""The pyomo pack's suite: units, real-solver integration, conformance, example.

Layout mirrors the pack's obligations (pipeline/EXTENDING.md, Author's Guide):

* **Units** — validators and plumbing, all runnable WITHOUT pyomo: the
  empty-gate short-circuit and the undeclared-outputs refusal are proven
  with ``pyomo`` blocked from ``sys.modules``, not merely assumed.
* **Integration** — the real knapsack solved by the real ``appsi_highs``
  (pyomo + highspy are installed here; the solve path is never mocked).
* **Conformance** — the toolkit suite pointed at the pack's registry,
  capital probe fully populated (budget/outlay/gate_port, runnable).
* **The shipped example** — ``examples/pipeline/pyomo-solve.json`` must
  LOAD, HASH stably, PLAN via the real planner, and RUN end to end.

:class:`OpportunityDeck` is the example's toy upstream (referenced from
the shipped document by import path) — deterministic evidence + a
candidate deck rigged so the gate and the optimizer are both load-bearing:
NOISE has the deck's largest value but no edge evidence (the gate must
drop it), and greedy-by-value among the survivors picks ALPHA (value 9)
while the optimum is BRAVO+GAMMA (value 12).
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

from dskit.pipeline.base import ConfigError
from dskit.pipeline.conformance import NodeProbe, conformance_suite
from dskit.pipeline.document import PipelineDocument, load_document
from dskit.pipeline.driver import run_document
from dskit.pipeline.libs.pyomo import (
    DEFAULT_SOLVER,
    NODE_KINDS,
    BudgetedSelect,
    PyomoSolve,
    register,
)
from dskit.pipeline.node import (
    DEFAULT_NODE_KINDS,
    Node,
    NodeContext,
    NodeKindRegistry,
    node_class_errors,
)
from dskit.pipeline.planner import plan

EXAMPLES = pathlib.Path(__file__).parents[2] / "examples" / "pipeline"
EXAMPLE = EXAMPLES / "pyomo-solve.json"

#: The deck: NOISE is the value trap the gate must refuse; among the
#: survivors, ALPHA alone (value 9) is the greedy pick while BRAVO+GAMMA
#: (value 12) is the optimum under budget 10 — so a solve that merely
#: sorts by value fails the assertions below.
CANDIDATES = (
    {"id": "ALPHA", "cost": 6.0, "value": 9.0},
    {"id": "BRAVO", "cost": 5.0, "value": 6.0},
    {"id": "GAMMA", "cost": 5.0, "value": 6.0},
    {"id": "NOISE", "cost": 1.0, "value": 50.0},
)

BUDGET = 10.0
PARAMS = {"budget": BUDGET, "solver": DEFAULT_SOLVER, "solver_options": {}}
SURVIVORS = ["ALPHA", "BRAVO", "GAMMA"]

_N_CLUSTERS = 8


def _deck_scores(seed):
    """Per-instrument cluster evidence for the owned stat_test: three
    instruments with uniformly positive paired improvements (decisive
    edge under the add-one bootstrap), one mean-zero decoy."""
    scores = {}
    for inst in ("ALPHA", "BRAVO", "GAMMA"):
        scores[inst] = {
            f"c{i}": 0.02 + 0.001 * ((seed + i) % 5) for i in range(_N_CLUSTERS)
        }
    scores["NOISE"] = {
        f"c{i}": 0.01 if i % 2 == 0 else -0.01 for i in range(_N_CLUSTERS)
    }
    return scores


class OpportunityDeck(Node):
    """The example's toy source (role ``data``): evidence + candidates.

    Referenced from ``examples/pipeline/pyomo-solve.json`` by import
    path. A fixture, not a pack member — it is deliberately NOT in the
    pack's ``NODE_KINDS`` and owes the conformance bar nothing.
    """

    role = "data"
    outputs = ("scores", "candidates")

    @classmethod
    def validate_params(cls, params):
        problems = []
        unknown = sorted(set(params) - {"seed"})
        if unknown:
            problems.append(f"unknown param(s) {unknown} — allowed: ['seed']")
        seed = params.get("seed", 0)
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            problems.append(f"seed must be an int >= 0, got {seed!r}")
        return problems

    def fingerprint(self):
        return {"kind": "opportunity-deck", "seed": self.params.get("seed", 0)}

    def run(self, ctx, inputs):
        return {
            "scores": _deck_scores(self.params.get("seed", 0)),
            "candidates": [dict(row) for row in CANDIDATES],
        }


def _ctx(tmp_path):
    return NodeContext(name="t", asof="2026-01-01", run_dir=str(tmp_path / "run"))


def _node(**params):
    merged = {**PARAMS, **params}
    return BudgetedSelect("select", merged)


def _inputs(survivors=None):
    return {
        "candidates": [dict(row) for row in CANDIDATES],
        "survivors": list(SURVIVORS) if survivors is None else survivors,
    }


# ---------------------------------------------------------------------------
# Units — validators and plumbing, no pyomo required
# ---------------------------------------------------------------------------


class TestParams:
    def test_the_reference_params_validate_clean(self):
        assert BudgetedSelect.validate_params(dict(PARAMS)) == []

    def test_unknown_knobs_are_refused_by_name(self):
        problems = BudgetedSelect.validate_params({**PARAMS, "bankrol": 5.0})
        assert any("bankrol" in p for p in problems)

    def test_budget_is_required_at_plan(self):
        params = {k: v for k, v in PARAMS.items() if k != "budget"}
        problems = BudgetedSelect.validate_params(params)
        assert any("budget" in p for p in problems)

    @pytest.mark.parametrize(
        "budget", [0, -1.0, True, False, float("nan"), float("inf"), "1,000", [], None]
    )
    def test_bad_budgets_are_refused(self, budget):
        problems = BudgetedSelect.validate_params({**PARAMS, "budget": budget})
        assert any("budget" in p for p in problems)

    @pytest.mark.parametrize("solver", [123, "", "no spaces allowed", ["x"], None])
    def test_solver_shape_is_checked_at_plan(self, solver):
        problems = BudgetedSelect.validate_params({**PARAMS, "solver": solver})
        assert any("solver" in p for p in problems)

    def test_a_plausible_solver_name_passes_plan(self):
        # The NAME resolves only at run, against the installed pyomo —
        # plan checks the shape, which is all it honestly can.
        assert BudgetedSelect.validate_params({**PARAMS, "solver": "gurobi"}) == []

    @pytest.mark.parametrize(
        "options",
        [
            "not-a-dict",
            [("a", 1)],
            {"": 1},
            {1: 2},
            {"depth": [1]},
            {"depth": float("nan")},
        ],
    )
    def test_bad_solver_options_are_refused(self, options):
        problems = BudgetedSelect.validate_params({**PARAMS, "solver_options": options})
        assert any("solver_options" in p for p in problems)

    def test_scalar_solver_options_pass(self):
        options = {"time_limit": 30.0, "presolve": "on", "threads": 1, "flag": True}
        params = {**PARAMS, "solver_options": options}
        assert BudgetedSelect.validate_params(params) == []


class TestInputs:
    def test_the_reference_inputs_validate_clean(self):
        assert _node().validate_inputs(_inputs()) == []

    def test_one_shot_candidates_are_refused_by_name_not_walked(self):
        seen = []

        def one_shot():
            for row in CANDIDATES:
                seen.append(row)
                yield row

        problems = _node().validate_inputs(
            {"candidates": one_shot(), "survivors": list(SURVIVORS)}
        )
        assert problems and not seen

    def test_one_shot_survivors_are_refused_by_name_not_walked(self):
        problems = _node().validate_inputs(
            {"candidates": [dict(r) for r in CANDIDATES], "survivors": iter(SURVIVORS)}
        )
        assert any("survivors" in p for p in problems)

    def test_duplicate_ids_are_refused(self):
        rows = [dict(CANDIDATES[0]), dict(CANDIDATES[0])]
        problems = _node().validate_inputs({"candidates": rows, "survivors": []})
        assert any("duplicate" in p for p in problems)

    @pytest.mark.parametrize(
        "row",
        [
            "not-a-mapping",
            {"id": "", "cost": 1.0, "value": 1.0},
            {"id": "A", "cost": -1.0, "value": 1.0},
            {"id": "A", "cost": float("nan"), "value": 1.0},
            {"id": "A", "cost": True, "value": 1.0},
            {"id": "A", "cost": 1.0, "value": float("inf")},
            {"id": "A", "cost": 1.0},
        ],
    )
    def test_broken_candidate_rows_are_refused(self, row):
        problems = _node().validate_inputs({"candidates": [row], "survivors": []})
        assert problems

    def test_non_string_survivors_are_refused(self):
        problems = _node().validate_inputs(
            {"candidates": [dict(r) for r in CANDIDATES], "survivors": [1]}
        )
        assert any("survivors" in p for p in problems)


class TestPlumbingWithoutPyomo:
    """The paths that must never pay the pyomo import."""

    @pytest.fixture()
    def no_pyomo(self, monkeypatch):
        # Blocking the root package makes `from pyomo.environ import ...`
        # raise ImportError immediately, whether or not pyomo was ever
        # imported before this test.
        monkeypatch.setitem(sys.modules, "pyomo", None)

    def test_empty_gate_deploys_zero_without_waking_the_solver(
        self, tmp_path, no_pyomo
    ):
        out = _node().run(_ctx(tmp_path), _inputs(survivors=[]))
        assert out == {
            "positions": [],
            "outlay": 0.0,
            "metrics": {
                "objective": 0.0,
                "n_selected": 0,
                "n_eligible": 0,
                "n_candidates": len(CANDIDATES),
            },
        }

    def test_undeclared_outputs_are_refused_before_any_solve(self, tmp_path, no_pyomo):
        class NoContract(PyomoSolve):
            # outputs stays None — the rule this subclass breaks.
            def build_model(self, inputs, params):  # pragma: no cover
                raise AssertionError("must never be reached")

            def extract(self, model, results):  # pragma: no cover
                raise AssertionError("must never be reached")

        node = NoContract("bare", {})
        with pytest.raises(TypeError, match="outputs"):
            node.run(_ctx(tmp_path), {})


class TestDeterministicSolveDefaults:
    """S1 #4: under the default ``appsi_highs``, BudgetedSelect pins
    ``{mip_rel_gap: 0, threads: 1, random_seed: 0}`` — a knapsack
    routinely has TIES, and gap tolerance, thread races and RNG jitter
    can each flip WHICH optimal vertex comes back, so an unpinned solve
    hands a gate-consumed selection that flaps machine to machine. The
    document's own options override per key; a non-default solver gets
    nothing injected (its option names differ). Pure plumbing — no
    pyomo import."""

    PINNED = {"mip_rel_gap": 0, "threads": 1, "random_seed": 0}

    def test_defaults_present_when_unset(self, no_pyomo):
        assert BudgetedSelect("s", {"budget": 10.0})._solver_options() == self.PINNED
        # the shipped-params shape (explicit default solver, empty options)
        assert _node()._solver_options() == self.PINNED

    def test_user_overrides_win_per_key(self, no_pyomo):
        options = _node(
            solver_options={"threads": 4, "time_limit": 30.0}
        )._solver_options()
        assert options == {
            "mip_rel_gap": 0,
            "threads": 4,  # the document's word beats the pin
            "random_seed": 0,
            "time_limit": 30.0,
        }

    def test_no_injection_for_a_non_default_solver(self, no_pyomo):
        # cbc/gurobi/... spell these options differently — injecting HiGHS
        # names would be rejected or, worse, silently ignored.
        assert _node(solver="cbc")._solver_options() == {}
        assert _node(solver="cbc", solver_options={"sec": 5})._solver_options() == {
            "sec": 5
        }

    def test_the_generic_base_injects_nothing(self, no_pyomo):
        # The pin is BudgetedSelect's, not the doorway's: a plain subclass
        # keeps the document's options verbatim, whatever the solver.
        node = ToyAssignment("assign", {"solver_options": {"anything": 1}})
        assert node._solver_options() == {"anything": 1}
        assert ToyAssignment("assign", {})._solver_options() == {}

    @pytest.fixture()
    def no_pyomo(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "pyomo", None)


class TestPackShape:
    def test_the_abstract_base_can_never_register(self):
        problems = node_class_errors(PyomoSolve, "kind 'pyomo-solve'")
        assert any("abstract" in p for p in problems)
        assert any("build_model" in p and "extract" in p for p in problems)
        with pytest.raises(ValueError, match="abstract"):
            NodeKindRegistry().register("pyomo-solve", PyomoSolve)

    def test_node_kinds_carries_only_the_concrete_subclass(self):
        assert NODE_KINDS == (("pyomo-budgeted-select", BudgetedSelect),)

    def test_importing_the_pack_registers_nothing(self):
        # Pack convention: registration is the USER's explicit call, never
        # an import side effect — and no test in this file ever registers
        # into the default registry.
        assert "pyomo-budgeted-select" not in DEFAULT_NODE_KINDS

    def test_register_is_explicit_and_idempotent(self):
        private = NodeKindRegistry()
        register(private)
        assert "pyomo-budgeted-select" in private
        register(private)  # second call skips, never shadows
        cls, owned = private.get("pyomo-budgeted-select")
        assert cls is BudgetedSelect and owned is False

    def test_a_non_capital_subclass_escapes_the_capital_gate(self):
        # The role is a class attribute: a subclass doing non-capital
        # optimization declares its own, and the planner's
        # capital⇐stat_test rule applies only where role stays capital.
        private = NodeKindRegistry()
        private.register("toy-assign", ToyAssignment)
        doc = PipelineDocument.from_obj(
            {"name": "roles", "pipeline": {"assign": {"uses": "toy-assign"}}}
        )
        resolved = plan(doc, registry=private)  # un-gated, and legal
        assert resolved.role_of("assign") == "transform"


class ToyAssignment(PyomoSolve):
    """A concrete non-capital subclass — exists to prove the role
    override in :class:`TestPackShape` (plan-time only; never run)."""

    role = "transform"
    outputs = ("assignment",)

    def build_model(self, inputs, params):  # pragma: no cover - plan-only
        raise NotImplementedError

    def extract(self, model, results):  # pragma: no cover - plan-only
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Integration — the real solver (pyomo + highspy installed; never mocked)
# ---------------------------------------------------------------------------


class TestRealSolve:
    def test_the_knapsack_is_solved_optimally_not_greedily(self, tmp_path):
        out = _node().run(_ctx(tmp_path), _inputs())
        assert out["positions"] == ["BRAVO", "GAMMA"]  # greedy takes ALPHA
        assert out["outlay"] == pytest.approx(10.0)
        assert out["metrics"]["objective"] == pytest.approx(12.0)
        assert out["metrics"] == {
            "objective": pytest.approx(12.0),
            "n_selected": 2,
            "n_eligible": 3,
            "n_candidates": 4,
        }

    def test_only_surviving_ids_enter_the_model(self, tmp_path):
        # NOISE carries the deck's largest value and is NOT a survivor —
        # a solve that sees it would always take it.
        out = _node().run(_ctx(tmp_path), _inputs())
        assert "NOISE" not in out["positions"]
        assert out["metrics"]["n_eligible"] == 3

    @pytest.mark.parametrize(
        ("budget", "expected", "outlay"),
        [
            (5.9, ["BRAVO"], 5.0),  # only one 5-cost pick fits
            (6.0, ["ALPHA"], 6.0),  # value 9 beats a single value-6 pick
            (16.0, ["ALPHA", "BRAVO", "GAMMA"], 16.0),  # room for all
        ],
    )
    def test_the_budget_binds(self, tmp_path, budget, expected, outlay):
        out = _node(budget=budget).run(_ctx(tmp_path), _inputs())
        assert out["positions"] == expected
        assert out["outlay"] == pytest.approx(outlay)
        assert out["outlay"] <= budget

    def test_solver_options_pass_through(self, tmp_path):
        node = _node(solver_options={"time_limit": 30.0})
        out = node.run(_ctx(tmp_path), _inputs())
        assert out["positions"] == ["BRAVO", "GAMMA"]

    def test_the_determinism_pins_reach_the_real_solver(self, tmp_path):
        # S1 #4 end to end: the injected pins must be option names the
        # real appsi_highs accepts — a rejected name would raise here —
        # and the pinned solve still lands on the true optimum.
        out = BudgetedSelect("select", {"budget": BUDGET}).run(
            _ctx(tmp_path), _inputs()
        )
        assert out["positions"] == ["BRAVO", "GAMMA"]
        assert out["metrics"]["objective"] == pytest.approx(12.0)

    def test_an_unknown_solver_is_refused_by_name_at_run(self, tmp_path):
        node = _node(solver="definitely_not_a_solver")
        with pytest.raises(ValueError, match="definitely_not_a_solver"):
            node.run(_ctx(tmp_path), _inputs())

    def test_an_unavailable_solver_is_refused_by_name_at_run(self, tmp_path):
        from pyomo.environ import SolverFactory

        if SolverFactory("cbc").available(exception_flag=False):
            pytest.skip(
                "cbc is installed here; the unavailable branch needs "
                "a registered solver with no backend"
            )
        node = _node(solver="cbc")
        with pytest.raises(ValueError, match="not available"):
            node.run(_ctx(tmp_path), _inputs())

    def test_a_non_dict_extract_is_refused(self, tmp_path):
        class ListExtract(BudgetedSelect):
            def extract(self, model, results):
                return ["not", "a", "dict"]

        node = ListExtract("select", dict(PARAMS))
        with pytest.raises(TypeError, match="dict"):
            node.run(_ctx(tmp_path), _inputs())

    def test_the_budget_assertion_catches_an_unbound_model(self, tmp_path):
        # The F-220 #1 shape: a model whose budget constraint silently
        # stopped binding. The post-solve assertion must refuse by name.
        class UnboundedSelect(BudgetedSelect):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                model.budget.deactivate()
                return model

        node = UnboundedSelect("select", dict(PARAMS))  # budget 10 < cost 16
        with pytest.raises(AssertionError, match="budget violated"):
            node.run(_ctx(tmp_path), _inputs())

    def test_an_infeasible_program_fails_loudly(self, tmp_path):
        # appsi refuses to load a solution for an infeasible program and
        # raises from solve() itself — loud is the contract; what must
        # never happen is a quiet return dressed as a selection.
        class Infeasible(BudgetedSelect):
            def build_model(self, inputs, params):
                from pyomo.environ import Constraint

                model = super().build_model(inputs, params)
                ids = model._select["ids"]
                model.impossible = Constraint(
                    expr=sum(model.x[i] for i in ids) >= len(ids) + 1
                )
                return model

        node = Infeasible("select", dict(PARAMS))
        with pytest.raises(RuntimeError):
            node.run(_ctx(tmp_path), _inputs())

    def test_extract_refuses_a_non_optimal_termination(self):
        # The guard for solvers that RETURN a non-optimal status instead
        # of raising (time limits, gap limits): extract must refuse by
        # name before reading a single variable.
        from types import SimpleNamespace

        results = SimpleNamespace(
            solver=SimpleNamespace(termination_condition="maxTimeLimit")
        )
        with pytest.raises(RuntimeError, match="not 'optimal'"):
            _node().extract(None, results)


# ---------------------------------------------------------------------------
# Conformance — the toolkit bar, capital probe fully populated
# ---------------------------------------------------------------------------


def probes(tmp_path):
    return {
        "pyomo-budgeted-select": NodeProbe(
            params=dict(PARAMS),
            required=("budget",),
            inputs=_inputs(),
            stream_ports=("candidates", "survivors"),
            runnable=True,
            budget=BUDGET,
            outlay=lambda outputs: float(outputs["outlay"]),
            gate_port="survivors",
        ),
    }


TestPyomoConformance = conformance_suite(
    registry=NODE_KINDS,
    module="dskit.pipeline.libs.pyomo",
    probes=probes,
    expected_roles={"pyomo-budgeted-select": "capital"},
    name="TestPyomoConformance",
)


# ---------------------------------------------------------------------------
# The shipped example — LOAD, HASH, PLAN, RUN
# ---------------------------------------------------------------------------

EXPECTED_ORDER = ("evidence", "edge_test", "select")


class TestShippedExample:
    def test_it_loads_and_hashes_stably(self):
        doc = load_document(str(EXAMPLE))
        assert doc.name == "pyomo-select-demo"
        assert tuple(doc.pipeline) == EXPECTED_ORDER
        assert doc.hash == load_document(str(EXAMPLE)).hash

    def test_it_plans_via_the_real_planner(self):
        resolved = plan(load_document(str(EXAMPLE)))
        assert tuple(resolved.order) == EXPECTED_ORDER
        assert resolved.role_of("evidence") == "data"
        assert resolved.role_of("edge_test") == "stat_test"
        assert resolved.role_of("select") == "capital"
        # Doctrine: the gate is the toolkit-OWNED kind; the pack is not.
        assert resolved.resolved["edge_test"].owned is True
        assert resolved.resolved["select"].owned is False

    def test_capital_is_gated_by_the_owned_stat_test(self):
        doc = load_document(str(EXAMPLE))
        assert doc.pipeline["select"].inputs["survivors"] == "$edge_test.survivors"

    def test_removing_the_survivors_wire_refuses_to_plan(self):
        obj = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        del obj["pipeline"]["select"]["inputs"]["survivors"]
        with pytest.raises(ConfigError, match="un-gated capital"):
            plan(PipelineDocument.from_obj(obj))

    def test_it_runs_end_to_end(self, tmp_path):
        obj = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        obj["outputs"]["run_root"] = str(tmp_path / "runs")
        result = run_document(PipelineDocument.from_obj(obj), asof="2026-01-01")

        assert result.error == ""
        assert result.state == "ran"
        assert result.exit_code == 0
        assert set(result.node_states) == set(EXPECTED_ORDER)
        assert set(result.node_states.values()) == {"ok"}

        edge = result.outputs["edge_test"]
        assert edge["verdict"] == "GO"
        assert edge["survivors"] == ["ALPHA", "BRAVO", "GAMMA"]
        assert edge["pvalues"]["NOISE"] > 0.05  # the decoy never survives

        select = result.outputs["select"]
        assert select["positions"] == ["BRAVO", "GAMMA"]
        assert "NOISE" not in select["positions"]
        assert select["outlay"] == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# ScenarioUtilitySolve (ADR-0111) — a two-name concrete subclass for tests
# ---------------------------------------------------------------------------

from dskit.pipeline.libs.pyomo import ScenarioUtilitySolve  # noqa: E402

SU_PARAMS = {
    "risk_aversion_gamma": 2.0,
    "n_tangents": 12,
    "n_scenarios_max": 64,
    "cvar_alpha": 0.9,
    "cvar_limit": None,
    "cardinality": 2,
    "min_ticket": 50.0,
}


class TwoNameSolve(ScenarioUtilitySolve):
    """A minimal concrete subclass: two names, deterministic scenario returns,
    no domain constraint of its own. Params carry the whole account and
    instrument shape as a JSON-legal fixture so tests can vary it cheaply."""

    outputs = ("target", "trades", "cash_after", "metrics")
    _PARAMS = ScenarioUtilitySolve._PARAMS

    def instruments(self, inputs):
        return inputs["names"], inputs["rows"], inputs["account"]

    def payoffs(self, inputs):
        return inputs["weights"], inputs["r"]

    def domain_constraints(self, model, inputs, params):
        pass


class RobustTwoNameSolve(TwoNameSolve):
    """The same fixture with an opt-in budgeted mean-error set."""

    def mean_uncertainty(self, inputs):
        return inputs.get("mean_uncertainty")


def _su_fixture(**overrides):
    names = ["AAA", "BBB"]
    rows = {
        "AAA": {"price": 100.0, "held": 0, "x_max": 6000.0, "cost_buy": 0.05, "cost_sell": 0.05},
        "BBB": {"price": 50.0, "held": 0, "x_max": 6000.0, "cost_buy": 0.02, "cost_sell": 0.02},
    }
    weights = [0.5, 0.5]
    r = {"AAA": [0.05, -0.03], "BBB": [0.01, 0.00]}
    account = {
        "cash": 10000.0,
        "buying_power": 10000.0,
        "wealth_lo": 5000.0,
        "wealth_hi": 15000.0,
        "sale_credit": 1.0,
        "cash_reserve": 0.0,
        "gross_limit": 9000.0,
    }
    fixture = {"names": names, "rows": rows, "weights": weights, "r": r, "account": account}
    fixture.update(overrides)
    return fixture


def _su_node(**params):
    return TwoNameSolve("size", {**SU_PARAMS, **params})


class TestScenarioUtilityParams:
    def test_the_reference_params_validate_clean(self):
        assert TwoNameSolve.validate_params(SU_PARAMS) == []

    def test_unknown_knobs_are_refused_by_name(self):
        problems = TwoNameSolve.validate_params({**SU_PARAMS, "bogus": 1})
        assert any("bogus" in p for p in problems)

    @pytest.mark.parametrize(
        "name", ["risk_aversion_gamma", "cvar_alpha", "cvar_limit", "cardinality", "min_ticket"]
    )
    def test_owner_only_knobs_have_no_default(self, name):
        params = {k: v for k, v in SU_PARAMS.items() if k != name}
        problems = TwoNameSolve.validate_params(params)
        assert any(name in p and "required" in p for p in problems)

    def test_null_cardinality_is_explicitly_unconstrained(self):
        assert TwoNameSolve.validate_params({**SU_PARAMS, "cardinality": None}) == []

    @pytest.mark.parametrize("bad", [0, -1, 1.5, True, "5"])
    def test_a_non_null_cardinality_must_be_a_positive_int(self, bad):
        problems = TwoNameSolve.validate_params({**SU_PARAMS, "cardinality": bad})
        assert any("cardinality" in p for p in problems)

    def test_gamma_below_one_is_refused(self):
        problems = TwoNameSolve.validate_params({**SU_PARAMS, "risk_aversion_gamma": 0.5})
        assert any("risk_aversion_gamma" in p for p in problems)

    def test_n_scenarios_max_over_the_hard_ceiling_is_refused(self):
        problems = TwoNameSolve.validate_params({**SU_PARAMS, "n_scenarios_max": 300})
        assert any("n_scenarios_max" in p for p in problems)

    def test_cvar_alpha_out_of_range_is_refused(self):
        problems = TwoNameSolve.validate_params({**SU_PARAMS, "cvar_alpha": 1.0})
        assert any("cvar_alpha" in p for p in problems)


class TestScenarioUtilityPlumbingWithoutPyomo:
    def test_the_abstract_base_can_never_register(self):
        assert node_class_errors("scenario-utility-solve", ScenarioUtilitySolve)

    def test_empty_gate_deploys_zero_without_waking_the_solver(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "pyomo", None)
        node = _su_node()
        out = node.run(_ctx(tmp_path), _su_fixture(names=[], rows={}, account={"cash": 42.0}))
        assert out == {
            "target": {},
            "trades": {},
            "cash_after": 42.0,
            "metrics": {
                "objective": 0.0,
                "expected_utility": 0.0,
                "n_held": 0,
                "n_traded": 0,
                "gross_exposure": 0.0,
                "cash_after": 42.0,
                "cvar": 0.0,
                "cvar_eta": 0.0,
                "wealth_min": 42.0,
                "wealth_max": 42.0,
                "tranches": {},
            },
        }


class TestScenarioUtilityRealSolve:
    def test_it_solves_within_declared_caps(self, tmp_path):
        node = _su_node()
        out = node.run(_ctx(tmp_path), _su_fixture())
        assert len(out["target"]) <= SU_PARAMS["cardinality"]
        assert out["metrics"]["gross_exposure"] <= 9000.0 + 1e-6
        for name in out["target"]:
            notional = out["target"][name] * (100.0 if name == "AAA" else 50.0)
            assert notional >= SU_PARAMS["min_ticket"] - 1e-6

    def test_exit_cost_per_share_is_load_bearing(self, tmp_path):
        # A round-3 skeptic review proved by mutation that this suite never
        # set exit_cost_per_share, so a regression in the wealth formula's
        # use of it (dskit/pipeline/libs/pyomo.py's _wealth_rule AND the
        # extract() recompute both subtract it — nothing pins them to
        # agree) would pass every existing test silently. Prove it changes
        # the reported numbers at the BASE level, not just in the child.
        fixture_free = _su_fixture()
        fixture_costly = _su_fixture()
        for row in fixture_costly["rows"].values():
            row["exit_cost_per_share"] = 5.0
        out_free = _su_node(cvar_limit=None).run(_ctx(tmp_path), fixture_free)
        out_costly = _su_node(cvar_limit=None).run(_ctx(tmp_path), fixture_costly)
        assert out_free["target"], "fixture must actually hold something for this to test anything"
        assert out_costly["metrics"]["wealth_max"] < out_free["metrics"]["wealth_max"]
        assert out_costly["metrics"]["expected_utility"] < out_free["metrics"]["expected_utility"]

    def test_held_inventory_alone_still_solves(self, tmp_path):
        fixture = _su_fixture()
        fixture["rows"]["AAA"]["held"] = 10
        fixture["rows"]["AAA"]["x_max"] = 0.0  # forced exit, no eligible new candidates
        fixture["rows"]["BBB"]["x_max"] = 0.0
        node = _su_node()
        out = node.run(_ctx(tmp_path), fixture)
        assert out["target"] == {}
        assert out["trades"]["AAA"] == {"buy": 0, "sell": 10}

    def test_negative_covariance_survives_via_cvar_not_a_return_filter(self, tmp_path):
        # BBB has zero/near-zero mean return but is anti-correlated with AAA's
        # loss scenario — a per-name expected-return filter would drop it;
        # the doorway must still be ABLE to hold it (never filters by name).
        fixture = _su_fixture()
        fixture["r"] = {"AAA": [0.06, -0.06], "BBB": [-0.02, 0.03]}
        node = _su_node(cvar_limit=200.0)
        out = node.run(_ctx(tmp_path), fixture)
        assert out["metrics"]["cvar"] <= 200.0 + 1e-6

    def test_unchanged_inventory_incurs_zero_cost(self, tmp_path):
        fixture = _su_fixture()
        fixture["rows"]["AAA"]["held"] = 0
        fixture["rows"]["AAA"]["x_max"] = 0.0
        fixture["rows"]["BBB"]["x_max"] = 0.0
        node = _su_node()
        out = node.run(_ctx(tmp_path), fixture)
        assert out["trades"] == {}
        assert out["cash_after"] == pytest.approx(fixture["account"]["cash"])

    def test_gross_exposure_never_exceeds_the_declared_limit(self, tmp_path):
        fixture = _su_fixture()
        fixture["account"]["gross_limit"] = 3000.0
        node = _su_node()
        out = node.run(_ctx(tmp_path), fixture)
        assert out["metrics"]["gross_exposure"] <= 3000.0 + 1e-6

    def test_cardinality_never_exceeds_the_declared_cap(self, tmp_path):
        fixture = _su_fixture()
        node = _su_node(cardinality=1)
        out = node.run(_ctx(tmp_path), fixture)
        assert len(out["target"]) <= 1

    def test_null_cardinality_adds_no_cap_row(self, tmp_path):
        # null must mean "no row at all", so it solves exactly like a cap
        # that can never bind (one slot per candidate name).
        fixture = _su_fixture()
        free = _su_node(cardinality=None).run(_ctx(tmp_path), fixture)
        loose = _su_node(cardinality=len(fixture["names"])).run(_ctx(tmp_path), fixture)
        assert free["target"] == loose["target"]
        assert free["trades"] == loose["trades"]
        built = []

        class Spy(TwoNameSolve):
            def build_model(self, inputs, params):
                built.append(super().build_model(inputs, params))
                return built[-1]

        Spy("size", {**SU_PARAMS, "cardinality": None}).run(_ctx(tmp_path), fixture)
        assert built and not hasattr(built[0], "cardinality")

    def test_identical_inputs_give_identical_shares_twice(self, tmp_path):
        fixture = _su_fixture()
        node_a, node_b = _su_node(), _su_node()
        out_a = node_a.run(_ctx(tmp_path), fixture)
        out_b = node_b.run(_ctx(tmp_path), fixture)
        assert out_a["target"] == out_b["target"]
        assert out_a["trades"] == out_b["trades"]

    def test_a_sub_min_ticket_legacy_position_can_be_left_untouched(self, tmp_path):
        # Regression for a round-4 skeptic-review BLOCKER: a held position
        # smaller than min_ticket used to force elig_lo (x_i >= min_ticket
        # whenever held-at-all) to demand EITHER a full exit or a top-up —
        # and with thin buying power and a subclass's own no-trade band
        # (which floors exit size too), NEITHER could be satisfied, so the
        # solver's own doorway made the WHOLE joint solve infeasible over a
        # position nobody asked to touch. min_ticket must bind only a tick
        # that actually buys.
        fixture = _su_fixture()
        fixture["rows"]["AAA"]["held"] = 1  # $100 notional, far under min_ticket=$50
        fixture["account"]["cash"] = 0.0
        fixture["account"]["buying_power"] = 0.0  # cannot top up OR buy anything else
        fixture["account"]["wealth_lo"] = 1.0  # must bracket the tiny achievable wealth —
        fixture["account"]["wealth_hi"] = 300.0  # a fixture-consistency detail, not part of the fix
        node = _su_node(min_ticket=5000.0)  # far above AAA's $100 legacy notional
        out = node.run(_ctx(tmp_path), fixture)
        assert out["target"].get("AAA") == 1  # left exactly as held, untouched
        assert "AAA" not in out["trades"]

    def test_buying_and_selling_the_same_name_in_one_tick_is_impossible(self, tmp_path):
        # Regression for a round-4 skeptic-review MAJOR: without a
        # direction binary, the solver could "wash trade" (buy X, sell X)
        # to satisfy a subclass's no-trade-band floor on GROSS trade size
        # while the NET position barely moved — defeating the very
        # guarantee the band exists to provide. Proven generically here at
        # the base level: min(buy, sell) must be exactly 0 for every name,
        # under an objective explicitly REWARDING large gross churn (which
        # would otherwise incentivize exactly this).
        class RewardChurn(TwoNameSolve):
            def domain_constraints(self, model, inputs, params):
                model.objective.expr += 1e-6 * sum(model.b[i] + model.s[i] for i in model._scn["names"])

        fixture = _su_fixture()
        fixture["rows"]["AAA"]["held"] = 20
        node = RewardChurn("size", SU_PARAMS)
        out = node.run(_ctx(tmp_path), fixture)
        for name, trade in out["trades"].items():
            assert trade["buy"] == 0 or trade["sell"] == 0, (name, trade)

    def test_a_domain_constraint_row_is_wired_in(self, tmp_path):
        class ForbidAAA(TwoNameSolve):
            def domain_constraints(self, model, inputs, params):
                from pyomo.environ import Constraint

                model.no_aaa = Constraint(expr=model.x["AAA"] <= 0)

        node = ForbidAAA("size", SU_PARAMS)
        out = node.run(_ctx(tmp_path), _su_fixture())
        assert "AAA" not in out["target"]

    def test_an_infeasible_program_fails_loudly(self, tmp_path):
        fixture = _su_fixture()
        # cash_reserve above cash with nothing held to sell: infeasible.
        # appsi_highs raises directly on "no feasible solution" rather than
        # handing back a gracefully-typed termination condition — still a
        # loud refusal, just not routed through extract()'s own check.
        fixture["account"]["cash_reserve"] = 999999.0
        node = _su_node()
        with pytest.raises(RuntimeError, match="[Ff]easible solution"):
            node.run(_ctx(tmp_path), fixture)

    def test_mismatched_payoff_names_are_refused(self, tmp_path):
        fixture = _su_fixture()
        fixture["r"] = {"AAA": [0.05, -0.03], "ZZZ": [0.01, 0.0]}
        node = _su_node()
        with pytest.raises(ValueError, match="do not match"):
            node.run(_ctx(tmp_path), fixture)

    def test_weights_not_summing_to_one_are_refused(self, tmp_path):
        fixture = _su_fixture()
        fixture["weights"] = [0.5, 0.4]
        node = _su_node()
        with pytest.raises(ValueError, match="sum to 1"):
            node.run(_ctx(tmp_path), fixture)

    def test_too_many_scenarios_is_refused_at_run(self, tmp_path):
        fixture = _su_fixture()
        fixture["weights"] = [1.0 / 3] * 3
        fixture["r"] = {"AAA": [0.01, 0.02, -0.01], "BBB": [0.0, 0.01, -0.01]}
        node = _su_node(n_scenarios_max=2)
        with pytest.raises(ValueError, match="n_scenarios_max"):
            node.run(_ctx(tmp_path), fixture)

    def test_non_finite_scenario_returns_are_refused(self, tmp_path):
        # Regression for a round-8 skeptic-review finding: payoffs()'s
        # weights were checked for finiteness but the return matrix r was
        # only shape-checked — NaN/Inf in r reached the real solver and
        # produced a raw, unhelpful solver-plumbing failure instead of a
        # named refusal.
        fixture = _su_fixture()
        fixture["r"]["AAA"] = [float("nan"), -0.03]
        node = _su_node()
        with pytest.raises(ValueError, match="finite"):
            node.run(_ctx(tmp_path), fixture)

    def test_a_nan_account_cash_reserve_is_refused(self, tmp_path):
        # Regression for a round-8 skeptic-review finding: the base
        # validated 5 of 7 documented account keys (cash/buying_power/
        # wealth_lo/wealth_hi/sale_credit) but not cash_reserve or
        # gross_limit — a bad value in either reached raw pyomo/solver
        # internals for any FUTURE subclass that doesn't happen to
        # duplicate the check itself (as EquityKellyMIO now does).
        fixture = _su_fixture()
        fixture["account"]["cash_reserve"] = float("nan")
        node = _su_node()
        with pytest.raises(ValueError, match="cash_reserve"):
            node.run(_ctx(tmp_path), fixture)

    def test_a_non_finite_account_gross_limit_is_refused(self, tmp_path):
        fixture = _su_fixture()
        fixture["account"]["gross_limit"] = float("inf")
        node = _su_node()
        with pytest.raises(ValueError, match="gross_limit"):
            node.run(_ctx(tmp_path), fixture)

    def test_zero_net_worth_is_refused_by_name_not_corrupted_into_nan(self, tmp_path):
        # Regression for a round-9 skeptic-review finding: w0_mark (cash +
        # mark value of held positions) feeds tangent_utility as the
        # reference wealth, whose own docstring requires w0 > 0. Nothing
        # enforced that precondition, so a completely ordinary account
        # state — cash=0, nothing held (e.g. an unfunded account, or one
        # funded entirely through buying_power/margin rather than cash) —
        # divided by zero inside tangent_utility, corrupted the model with
        # NaN tangent coefficients, and crashed with an opaque solver
        # "infeasible" internals message instead of a named refusal.
        fixture = _su_fixture()
        fixture["account"]["cash"] = 0.0
        fixture["rows"]["AAA"]["held"] = 0
        fixture["rows"]["BBB"]["held"] = 0
        node = _su_node()
        with pytest.raises(ValueError, match="net worth"):
            node.run(_ctx(tmp_path), fixture)

    def test_negative_net_worth_is_refused_by_name(self, tmp_path):
        fixture = _su_fixture()
        fixture["account"]["cash"] = -50.0  # a margin debit
        fixture["rows"]["AAA"]["held"] = 0
        fixture["rows"]["BBB"]["held"] = 0
        node = _su_node()
        with pytest.raises(ValueError, match="net worth"):
            node.run(_ctx(tmp_path), fixture)

    def test_a_zero_wealth_lo_is_refused_by_name_not_corrupted_into_inf(self, tmp_path):
        # Regression for a round-10 skeptic-review finding: wealth_lo
        # feeds tangent_utility's own wealth axis (the tangent knots run
        # from wealth_lo to wealth_hi), which is undefined at wealth <= 0
        # exactly like w0_mark (round 9). Nothing enforced wealth_lo > 0
        # specifically, so a caller computing its own envelope without
        # EquityKellyMIO's floor (max(1.0, ...)) could feed 0 or negative
        # and corrupt the tangent rows with inf/nan coefficients, reaching
        # an opaque solver "infeasible" instead of a named refusal.
        fixture = _su_fixture()
        fixture["account"]["wealth_lo"] = 0.0
        node = _su_node()
        with pytest.raises(ValueError, match="wealth_lo"):
            node.run(_ctx(tmp_path), fixture)

    def test_a_negative_wealth_lo_is_refused_by_name(self, tmp_path):
        fixture = _su_fixture()
        fixture["account"]["wealth_lo"] = -500.0
        node = _su_node()
        with pytest.raises(ValueError, match="wealth_lo"):
            node.run(_ctx(tmp_path), fixture)


# ---------------------------------------------------------------------------
# SolveRecord (ADR-0183 phase 2 item 1) — what every PyomoSolve solve records
# ---------------------------------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from dskit.pipeline.libs.pyomo import BINDING_TOLERANCE, SolveRecord  # noqa: E402


class ToyLP(PyomoSolve):
    """A two-variable LP carrying an imported ``dual`` Suffix."""

    role = "transform"
    outputs = ("x",)

    def build_model(self, inputs, params):
        from pyomo.environ import (
            ConcreteModel,
            Constraint,
            NonNegativeReals,
            Objective,
            Suffix,
            Var,
            maximize,
        )

        model = ConcreteModel()
        model.x = Var([1, 2], domain=NonNegativeReals)
        model.value = Objective(expr=3 * model.x[1] + 2 * model.x[2], sense=maximize)
        model.total = Constraint(expr=model.x[1] + model.x[2] <= 4)
        model.cap = Constraint([1, 2], rule=lambda m, i: m.x[i] <= 3)
        model.dual = Suffix(direction=Suffix.IMPORT)
        return model

    def extract(self, model, results):
        return {"x": {i: float(model.x[i].value) for i in (1, 2)}}


def _binding(record):
    return {row["name"]: row for row in record.binding}


class TestSolveRecord:
    def test_no_record_before_a_solve(self):
        assert _node().solve_record is None
        assert PyomoSolve.solve_record is None

    def test_the_knapsack_solve_is_recorded(self, tmp_path):
        node = _node()
        node.run(_ctx(tmp_path), _inputs())
        record = node.solve_record
        assert isinstance(record, SolveRecord)
        assert record.solver == DEFAULT_SOLVER
        assert record.status == "ok"
        assert record.termination == "optimal"
        assert record.objective == pytest.approx(12.0)
        assert record.bound == pytest.approx(12.0)
        assert record.gap == pytest.approx(0.0)
        assert record.seconds >= 0.0
        assert record.variables == 3  # one binary per surviving candidate
        assert record.constraints == 1
        budget = _binding(record)["budget"]
        # BRAVO + GAMMA spend exactly the budget: the one row binds, no slack.
        assert budget["rows"] == 1 and budget["binding"] == 1
        assert budget["min_slack"] == pytest.approx(0.0, abs=BINDING_TOLERANCE)
        assert "dual" not in budget  # a MIP carries no dual Suffix

    def test_a_slack_row_is_counted_but_not_binding(self, tmp_path):
        node = _node(budget=17.0)
        node.run(_ctx(tmp_path), _inputs())
        budget = _binding(node.solve_record)["budget"]
        assert budget["rows"] == 1 and budget["binding"] == 0
        assert budget["min_slack"] == pytest.approx(1.0)

    def test_an_lp_with_a_dual_suffix_records_duals_per_component(self, tmp_path):
        node = ToyLP("lp", {})
        node.run(_ctx(tmp_path), {})
        rows = _binding(node.solve_record)
        assert set(rows) == {"total", "cap"}
        assert rows["total"] == {"name": "total", "rows": 1, "binding": 1,
                                 "min_slack": pytest.approx(0.0), "dual": pytest.approx(2.0)}
        # x1 = 3 binds cap[1]; x2 = 1 leaves cap[2] two units of slack.
        assert rows["cap"]["rows"] == 2 and rows["cap"]["binding"] == 1
        assert rows["cap"]["min_slack"] == pytest.approx(0.0)
        assert rows["cap"]["dual"] == pytest.approx(1.0)  # the largest-magnitude row dual
        assert node.solve_record.constraints == 3 and node.solve_record.variables == 2

    def test_the_gap_is_relative_and_none_without_a_bound(self):
        from pyomo.environ import ConcreteModel, Objective, Var, maximize

        model = ConcreteModel()
        model.x = Var(initialize=10.0)
        model.value = Objective(expr=model.x, sense=maximize)

        def results(lower, upper, termination="maxTimeLimit"):
            return SimpleNamespace(
                problem=[SimpleNamespace(lower_bound=lower, upper_bound=upper)],
                solver=SimpleNamespace(status="aborted", termination_condition=termination),
            )

        record = SolveRecord.from_solve(model, results(10.0, 12.0), "highs", 0.5)
        assert record.objective == 10.0 and record.bound == 12.0
        assert record.gap == pytest.approx(0.2)
        assert record.status == "aborted" and record.termination == "maxTimeLimit"
        open_bound = SolveRecord.from_solve(model, results(10.0, float("inf")), "highs", 0.5)
        assert open_bound.bound is None and open_bound.gap is None
        model.x.set_value(None)
        unsolved = SolveRecord.from_solve(model, results(None, None, "infeasible"), "highs", 0.1)
        assert unsolved.objective is None and unsolved.gap is None

    def test_to_obj_is_every_field_and_json_ready(self, tmp_path):
        node = _node()
        node.run(_ctx(tmp_path), _inputs())
        obj = node.solve_record.to_obj()
        assert tuple(obj) == SolveRecord.field_names()
        assert json.loads(json.dumps(obj)) == obj
        assert isinstance(obj["binding"], list)

    def test_the_empty_gate_short_circuit_records_nothing(self, tmp_path):
        node = _node()
        node.run(_ctx(tmp_path), _inputs())
        assert node.solve_record is not None
        node.run(_ctx(tmp_path), _inputs(survivors=[]))
        assert node.solve_record is None

    def test_the_scenario_utility_short_circuit_records_nothing(self, tmp_path):
        node = _su_node()
        node.run(_ctx(tmp_path), _su_fixture())
        assert node.solve_record is not None and node.solve_record.termination == "optimal"
        node.run(_ctx(tmp_path), _su_fixture(names=[], rows={}, account={"cash": 1.0}))
        assert node.solve_record is None


class TestScenarioUtilityTranches:
    """ADR-0188 formulation B: a name's payoff may be a matrix of exit-horizon
    tranches (one scenario row per horizon); the doorway allocates the target
    shares across tranches with continuous ``e`` variables. A flat payoff is
    the one-tranche case and must build exactly today's model."""

    def test_flat_payoffs_build_no_tranche_variables(self, tmp_path):
        built = []

        class Spy(TwoNameSolve):
            def build_model(self, inputs, params):
                built.append(super().build_model(inputs, params))
                return built[-1]

        Spy("size", SU_PARAMS).run(_ctx(tmp_path), _su_fixture())
        assert built and not hasattr(built[0], "e")
        assert not hasattr(built[0], "tranche_allocation")

    def test_a_one_tranche_matrix_solves_exactly_like_a_flat_payoff(self, tmp_path):
        flat = _su_fixture()
        matrix = _su_fixture()
        matrix["r"] = {name: [list(values)] for name, values in flat["r"].items()}
        out_flat = _su_node().run(_ctx(tmp_path), flat)
        out_matrix = _su_node().run(_ctx(tmp_path), matrix)
        assert out_matrix["target"] == out_flat["target"]
        assert out_matrix["trades"] == out_flat["trades"]
        assert out_matrix["metrics"]["expected_utility"] == pytest.approx(
            out_flat["metrics"]["expected_utility"]
        )

    def test_tranches_send_every_target_share_to_the_horizon_that_pays(self, tmp_path):
        fixture = _su_fixture()
        # AAA: exiting at horizon 1 loses in both scenarios, exiting at
        # horizon 2 gains in both; BBB stays flat, one tranche.
        fixture["r"] = {"AAA": [[-0.02, -0.03], [0.05, 0.04]], "BBB": [0.0, 0.0]}
        node = _su_node(cvar_limit=None, cardinality=None, min_ticket=0.0)
        out = node.run(_ctx(tmp_path), fixture)
        assert out["target"].get("AAA", 0) > 0
        tranches = out["metrics"]["tranches"]["AAA"]
        assert len(tranches) == 2
        assert tranches[0] == pytest.approx(0.0, abs=1e-6)
        assert tranches[1] == pytest.approx(out["target"]["AAA"], abs=1e-6)
        assert "BBB" not in out["metrics"]["tranches"]

    def test_tranche_allocation_sums_to_the_target_in_every_name(self, tmp_path):
        fixture = _su_fixture()
        fixture["r"] = {"AAA": [[0.01, 0.02], [0.02, 0.01]], "BBB": [[0.00, 0.01], [0.01, 0.00]]}
        node = _su_node(cvar_limit=None, cardinality=None, min_ticket=0.0)
        out = node.run(_ctx(tmp_path), fixture)
        for name, target in out["target"].items():
            assert sum(out["metrics"]["tranches"][name]) == pytest.approx(target, abs=1e-6)

    def test_mismatched_tranche_lengths_are_refused_by_name(self, tmp_path):
        fixture = _su_fixture()
        fixture["r"] = {"AAA": [[0.01, 0.02], [0.02]], "BBB": [0.0, 0.0]}
        with pytest.raises(ValueError, match="AAA"):
            _su_node().run(_ctx(tmp_path), fixture)

    @pytest.mark.parametrize(
        "bad",
        [
            [[[0.01, 0.02]], [[0.02, 0.01]]],  # three dimensions
            [[0.01, 0.02, 0.03], [0.02, 0.01, 0.0]],  # a real matrix with the wrong scenario count
            [[0.01, 0.02], [float("nan"), 0.01]],  # non-finite inside a K > 1 matrix
            [[0.01, 0.02], [float("inf"), 0.01]],
        ],
    )
    def test_a_malformed_tranche_matrix_is_refused_by_name(self, tmp_path, bad):
        # Skeptic round 1 (tests lens, M1): the shape rules past the ragged case.
        fixture = _su_fixture()
        fixture["r"] = {"AAA": bad, "BBB": [0.0, 0.0]}
        with pytest.raises(ValueError, match="AAA"):
            _su_node().run(_ctx(tmp_path), fixture)

    def test_a_binding_cardinality_counts_names_not_tranches(self, tmp_path):
        # Skeptic round 1 (tests lens, M2): model.y is per name, so a
        # cardinality of one with two two-tranche names holds at most ONE
        # name, whose split still sums to its integer target.
        fixture = _su_fixture()
        fixture["r"] = {"AAA": [[0.01, 0.02], [0.02, 0.01]], "BBB": [[0.01, 0.02], [0.02, 0.01]]}
        out = _su_node(cvar_limit=None, cardinality=1, min_ticket=0.0).run(_ctx(tmp_path), fixture)
        held = {name: shares for name, shares in out["target"].items() if shares}
        assert len(held) == 1
        for name, target in held.items():
            assert len(out["metrics"]["tranches"][name]) == 2
            assert sum(out["metrics"]["tranches"][name]) == pytest.approx(target, abs=1e-6)
        assert out["metrics"]["n_held"] == 1

    def test_carried_wealth_is_wealth_but_never_cash(self, tmp_path):
        base = _su_fixture()
        carried = _su_fixture()
        carried["account"]["carried_wealth"] = 2500.0
        carried["account"]["wealth_lo"] = 7500.0
        carried["account"]["wealth_hi"] = 17500.0
        out_base = _su_node(cvar_limit=None).run(_ctx(tmp_path), base)
        out_carried = _su_node(cvar_limit=None).run(_ctx(tmp_path), carried)
        assert out_carried["trades"] == out_base["trades"]
        assert out_carried["cash_after"] == pytest.approx(out_base["cash_after"])
        assert out_carried["metrics"]["wealth_min"] == pytest.approx(
            out_base["metrics"]["wealth_min"] + 2500.0
        )
        assert out_carried["metrics"]["wealth_max"] == pytest.approx(
            out_base["metrics"]["wealth_max"] + 2500.0
        )

    def test_carried_wealth_cannot_fund_a_buy(self, tmp_path):
        fixture = _su_fixture()
        fixture["account"]["cash"] = 120.0
        fixture["account"]["buying_power"] = 120.0
        fixture["account"]["carried_wealth"] = 50000.0
        fixture["account"]["wealth_lo"] = 25000.0
        fixture["account"]["wealth_hi"] = 75000.0
        out = _su_node(cvar_limit=None, cardinality=None, min_ticket=0.0).run(_ctx(tmp_path), fixture)
        notional = sum(
            shares * (100.0 if name == "AAA" else 50.0) for name, shares in out["target"].items()
        )
        assert notional <= 120.0 + 1e-6

    def test_the_empty_gate_still_carries_the_outside_wealth(self, tmp_path):
        # Skeptic round 1: the empty-gate return path must report the same
        # wealth and the same metrics keys as a solved tick.
        fixture = _su_fixture()
        fixture["names"] = []
        fixture["rows"] = {}
        fixture["account"]["carried_wealth"] = 2500.0
        out = _su_node().run(_ctx(tmp_path), fixture)
        assert out["target"] == {} and out["trades"] == {}
        assert out["cash_after"] == pytest.approx(fixture["account"]["cash"])
        assert out["metrics"]["wealth_min"] == pytest.approx(fixture["account"]["cash"] + 2500.0)
        assert out["metrics"]["wealth_max"] == pytest.approx(fixture["account"]["cash"] + 2500.0)
        assert out["metrics"]["tranches"] == {}

    @pytest.mark.parametrize("bad", [float("nan"), -1.0, "10", True])
    def test_a_bad_carried_wealth_is_refused_on_the_empty_gate_too(self, tmp_path, bad):
        fixture = _su_fixture()
        fixture["names"] = []
        fixture["rows"] = {}
        fixture["account"]["carried_wealth"] = bad
        with pytest.raises(ValueError, match="carried_wealth"):
            _su_node().run(_ctx(tmp_path), fixture)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, "10", True])
    def test_a_bad_carried_wealth_is_refused_by_name(self, tmp_path, bad):
        fixture = _su_fixture()
        fixture["account"]["carried_wealth"] = bad
        with pytest.raises(ValueError, match="carried_wealth"):
            _su_node().run(_ctx(tmp_path), fixture)


class TestScenarioUtilityMeanRobustness:
    """Bertsimas-Sim mean uncertainty is opt-in, shared by every scenario,
    and budgeted by name rather than by fractional exit tranche."""

    @staticmethod
    def _node():
        return RobustTwoNameSolve(
            "robust", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0}
        )

    @staticmethod
    def _fixture(budget=1.5):
        fixture = _su_fixture()
        fixture["r"] = {
            "AAA": [[0.08, 0.08], [0.10, 0.10]],
            "BBB": [0.06, 0.06],
        }
        fixture["mean_uncertainty"] = {
            "budget": budget,
            "deviation_below": {"AAA": [0.01, 0.03], "BBB": [0.02]},
            # Deliberately asymmetric: long-only target shares make only
            # the downward half adverse, but the exact set still carries both.
            "deviation_above": {"AAA": [0.07, 0.09], "BBB": [0.08]},
        }
        return fixture

    def test_the_default_hook_keeps_the_nominal_output_contract_exact(self, tmp_path):
        out = _su_node(cvar_limit=None).run(_ctx(tmp_path), _su_fixture())
        assert "robust_protection" not in out["metrics"]
        assert "nominal_wealth_min" not in out["metrics"]
        assert "wealth_lo" not in out["metrics"]

    @pytest.mark.parametrize("budget", [1.0, 1.5, 2.0])
    def test_exact_protection_matches_budgeted_mean_set_by_name(self, tmp_path, budget):
        from dskit.pipeline.uncertainty_set import BudgetedMeanSet

        fixture = self._fixture(budget)
        out = self._node().run(_ctx(tmp_path), fixture)
        target = out["target"]
        tranches = out["metrics"]["tranches"]
        impacts = {
            "AAA": 100.0
            * sum(
                width * shares
                for width, shares in zip(
                    fixture["mean_uncertainty"]["deviation_below"]["AAA"],
                    tranches["AAA"],
                )
            ),
            "BBB": 50.0
            * fixture["mean_uncertainty"]["deviation_below"]["BBB"][0]
            * target.get("BBB", 0),
        }
        exact = BudgetedMeanSet(
            nominal={name: 0.0 for name in impacts},
            deviation_below={name: 1.0 for name in impacts},
            deviation_above={name: 1.0 for name in impacts},
            budget=min(budget, len(impacts)),
        ).protection(impacts)
        assert out["metrics"]["robust_protection"] == pytest.approx(exact)
        assert out["metrics"]["nominal_wealth_min"] - out["metrics"]["wealth_min"] == pytest.approx(exact)
        assert out["metrics"]["nominal_wealth_max"] - out["metrics"]["wealth_max"] == pytest.approx(exact)

    def test_fractional_tranche_splitting_cannot_dilute_one_names_component(self, tmp_path):
        class SplitRobust(RobustTwoNameSolve):
            def domain_constraints(self, model, inputs, params):
                from pyomo.environ import Constraint

                model.equal_split = Constraint(expr=2.0 * model.e["AAA", 0] == model.q["AAA"])

        fixture = self._fixture(1.0)
        fixture["names"] = ["AAA"]
        fixture["rows"] = {"AAA": fixture["rows"]["AAA"]}
        fixture["r"] = {"AAA": [[0.08, 0.08], [0.08, 0.08]]}
        fixture["mean_uncertainty"] = {
            "budget": 1.0,
            "deviation_below": {"AAA": [0.02, 0.02]},
            "deviation_above": {"AAA": [0.03, 0.03]},
        }
        out = SplitRobust(
            "robust", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0}
        ).run(_ctx(tmp_path), fixture)
        shares = out["target"]["AAA"]
        assert 0.0 < out["metrics"]["tranches"]["AAA"][0] < shares
        assert out["metrics"]["robust_protection"] == pytest.approx(
            100.0 * 0.02 * shares
        )

    def test_cvar_reads_robust_not_nominal_wealth(self, tmp_path):
        fixture = self._fixture(1.0)
        out = self._node().run(_ctx(tmp_path), fixture)
        w0 = fixture["account"]["cash"]
        protection = out["metrics"]["robust_protection"]
        # Both scenario columns are identical, so CVaR is exactly the one
        # robust loss: nominal loss plus the shared protection scalar.
        nominal_loss = w0 - out["metrics"]["nominal_wealth_min"]
        assert out["metrics"]["cvar"] == pytest.approx(nominal_loss + protection)
        assert out["metrics"]["wealth_lo"] == fixture["account"]["wealth_lo"]

    @pytest.mark.parametrize(
        "uncertainty, match",
        [
            ({"budget": 1.0, "deviation_below": {"AAA": [0.1]}, "deviation_above": {}}, "names"),
            (
                {
                    "budget": 1.0,
                    "deviation_below": {"AAA": [0.1]},
                    "deviation_above": {"AAA": [0.1]},
                },
                "tranches",
            ),
            (
                {
                    "budget": 1.0,
                    "deviation_below": {"ZZZ": [0.1]},
                    "deviation_above": {"ZZZ": [0.1]},
                },
                "instruments",
            ),
        ],
    )
    def test_malformed_mean_uncertainty_refuses_by_name(self, tmp_path, uncertainty, match):
        fixture = self._fixture()
        fixture["mean_uncertainty"] = uncertainty
        with pytest.raises(ValueError, match=match):
            self._node().run(_ctx(tmp_path), fixture)


class ReusableRobustTwoNameSolve(RobustTwoNameSolve):
    """The explicit persistent-model opt-in used by the lifecycle tests."""

    _PERSISTENT_MODEL_REUSE = True


class TestScenarioUtilityPersistentReuse:
    """ADR-0188: same-shape ticks reuse one APPsi model and solver safely."""

    @staticmethod
    def _node(cls=ReusableRobustTwoNameSolve):
        return cls("reuse", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})

    @staticmethod
    def _first():
        return TestScenarioUtilityMeanRobustness._fixture(1.0)

    @classmethod
    def _second(cls):
        fixture = json.loads(json.dumps(cls._first()))
        fixture["weights"] = [0.7, 0.3]
        fixture["rows"]["AAA"].update(
            price=103.0, held=3, x_max=7200.0, cost_buy=0.08,
            cost_sell=0.09, exit_cost_per_share=0.04,
        )
        fixture["rows"]["BBB"].update(
            price=47.0, held=2, x_max=5400.0, cost_buy=0.03,
            cost_sell=0.035, exit_cost_per_share=0.02,
        )
        fixture["r"] = {
            "AAA": [[0.031, 0.025], [0.044, 0.038]],
            "BBB": [0.019, 0.012],
        }
        fixture["account"].update(
            cash=9300.0, buying_power=8800.0, wealth_lo=4800.0,
            wealth_hi=17000.0, cash_reserve=125.0, gross_limit=9100.0,
            carried_wealth=350.0,
        )
        fixture["mean_uncertainty"] = {
            "budget": 1.7,
            "deviation_below": {"AAA": [0.012, 0.027], "BBB": [0.016]},
            "deviation_above": {"AAA": [0.021, 0.035], "BBB": [0.024]},
        }
        return fixture

    def test_same_shape_reuses_model_solver_and_refreshes_all_base_families(self, tmp_path):
        built, solvers, solve_calls = [], [], []

        class Spy(ReusableRobustTwoNameSolve):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

            def _resolve_solver(self):
                solver = super()._resolve_solver()
                solvers.append(solver)
                solve = solver.solve

                def recorded(model, **kwargs):
                    solve_calls.append((id(model), dict(kwargs)))
                    return solve(model, **kwargs)

                solver.solve = recorded
                return solver

        node = self._node(Spy)
        node.run(_ctx(tmp_path), self._first())
        warm = node.run(_ctx(tmp_path), self._second())
        cold = RobustTwoNameSolve("cold", node.params).run(_ctx(tmp_path), self._second())

        assert len(built) == len(solvers) == 1
        assert [model_id for model_id, _ in solve_calls] == [id(built[0]), id(built[0])]
        assert solve_calls[0][1].get("warmstart", False) is False
        assert solve_calls[1][1]["warmstart"] is True
        assert built[0]._scn["rows"]["AAA"]["price"] == 103.0
        assert list(built[0]._scn["weights"]) == [0.7, 0.3]
        assert built[0]._scn["cash0"] == 9300.0
        assert built[0]._scn["mean_uncertainty"]["budget"] == pytest.approx(1.7)
        assert built[0].input_price["AAA"].value == pytest.approx(103.0)
        assert built[0].input_held["AAA"].value == 3
        assert built[0].input_x_max["BBB"].value == pytest.approx(5400.0)
        assert built[0].input_cost_buy["AAA"].value == pytest.approx(0.08)
        assert built[0].input_cost_sell["BBB"].value == pytest.approx(0.035)
        assert built[0].input_exit_cost["AAA"].value == pytest.approx(0.04)
        assert built[0].input_cash.value == pytest.approx(9300.0)
        assert built[0].input_buying_power.value == pytest.approx(8800.0)
        assert built[0].input_cash_reserve.value == pytest.approx(125.0)
        assert built[0].input_carried_wealth.value == pytest.approx(350.0)
        assert built[0].input_scenario_weight[0].value == pytest.approx(0.7)
        assert built[0].input_robust_budget.value == pytest.approx(1.7)
        assert built[0].input_mean_deviation["AAA", 1].value == pytest.approx(0.027)
        # a mean-error block keeps the lower edge at the envelope; the upper edge is this
        # minute's reachable range (windows are TestTangentWindowPersistentPath's subject)
        assert built[0].W[0].lb == pytest.approx(4800.0)
        assert built[0].W[0].ub == pytest.approx(built[0]._window.upper[0])
        assert built[0].W[0].ub < 17000.0
        assert built[0].s["AAA"].ub == 3
        assert warm["target"] == cold["target"]
        assert warm["trades"] == cold["trades"]
        for key in (
            "cash_after", "gross_exposure", "cvar", "expected_utility",
            "robust_protection", "wealth_min", "wealth_max",
        ):
            assert warm["metrics"][key] == pytest.approx(cold["metrics"][key])

    def test_a_shape_change_builds_an_isolated_entry_then_reuses_the_old_shape(self, tmp_path):
        built = []

        class Spy(ReusableRobustTwoNameSolve):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

        node = self._node(Spy)
        first = self._first()
        node.run(_ctx(tmp_path), first)
        changed = json.loads(json.dumps(first))
        changed["weights"] = [0.4, 0.3, 0.3]
        changed["r"] = {
            "AAA": [[0.08, 0.08, 0.07], [0.10, 0.10, 0.09]],
            "BBB": [0.06, 0.06, 0.05],
        }
        node.run(_ctx(tmp_path), changed)
        node.run(_ctx(tmp_path), first)
        assert len(built) == 2
        assert len({id(model) for model in built}) == 2

    def test_shape_cache_is_lru_bounded(self, tmp_path):
        built = []

        class Spy(ReusableRobustTwoNameSolve):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

        node = self._node(Spy)

        def shaped(n_scenarios):
            fixture = json.loads(json.dumps(self._first()))
            fixture["weights"] = [1.0 / n_scenarios] * n_scenarios
            fixture["r"] = {
                "AAA": [[0.08] * n_scenarios, [0.10] * n_scenarios],
                "BBB": [0.06] * n_scenarios,
            }
            return fixture

        for n_scenarios in range(2, 7):
            node.run(_ctx(tmp_path), shaped(n_scenarios))
        assert len(node._persistent_cache) == node._PERSISTENT_CACHE_SIZE == 4
        node.run(_ctx(tmp_path), shaped(2))
        assert len(built) == 6  # the least-recently-used two-scenario shape was evicted

    def test_solver_without_persistent_warm_support_stays_cold(self, tmp_path):
        built, solve_calls = [], []

        class NoReuse(ReusableRobustTwoNameSolve):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

            @staticmethod
            def _solver_supports_reuse(solver):
                del solver
                return False

            def _resolve_solver(self):
                solver = super()._resolve_solver()
                solve = solver.solve

                def recorded(model, **kwargs):
                    solve_calls.append(dict(kwargs))
                    return solve(model, **kwargs)

                solver.solve = recorded
                return solver

        node = self._node(NoReuse)
        node.run(_ctx(tmp_path), self._first())
        node.run(_ctx(tmp_path), self._second())
        assert len(built) == 2
        assert solve_calls == [{}, {}]
        assert not node._persistent_cache

    def test_any_cached_hit_failure_evicts_and_retries_the_same_input_cold(self, tmp_path):
        built, resolved, warm_attempts = [], [], []

        class WarmFails(ReusableRobustTwoNameSolve):
            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

            def _resolve_solver(self):
                solver = super()._resolve_solver()
                resolved.append(solver)
                solve = solver.solve

                def fail_warm(model, **kwargs):
                    if kwargs.get("warmstart"):
                        warm_attempts.append(id(model))
                        raise RuntimeError("synthetic invalid warm incumbent")
                    return solve(model, **kwargs)

                solver.solve = fail_warm
                return solver

        node = self._node(WarmFails)
        node.run(_ctx(tmp_path), self._first())
        got = node.run(_ctx(tmp_path), self._second())
        cold = RobustTwoNameSolve("cold", node.params).run(_ctx(tmp_path), self._second())
        assert got["target"] == cold["target"] and got["trades"] == cold["trades"]
        assert len(warm_attempts) == 1
        assert len(built) == len(resolved) == 2
        assert built[0] is not built[1]

    def test_a_cached_extraction_failure_also_retries_cold(self, tmp_path):
        built = []

        class StaleExtract(ReusableRobustTwoNameSolve):
            calls = 0

            def build_model(self, inputs, params):
                model = super().build_model(inputs, params)
                built.append(model)
                return model

            def extract(self, model, results):
                self.calls += 1
                if self.calls == 2:
                    raise AssertionError("synthetic stale persistent coefficients")
                return super().extract(model, results)

        node = self._node(StaleExtract)
        node.run(_ctx(tmp_path), self._first())
        got = node.run(_ctx(tmp_path), self._second())
        assert got["target"]
        assert node.calls == 3 and len(built) == 2

    def test_a_forced_tie_is_primary_optimal_and_repeatable_not_cold_vertex_pinned(self, tmp_path):
        first = _su_fixture()
        first["r"] = {"AAA": [0.06, 0.06], "BBB": [0.01, 0.01]}
        tied = _su_fixture()
        tied["rows"]["AAA"]["price"] = tied["rows"]["BBB"]["price"] = 100.0
        tied["rows"]["AAA"]["x_max"] = tied["rows"]["BBB"]["x_max"] = 5000.0
        tied["r"] = {"AAA": [0.04, 0.04], "BBB": [0.04, 0.04]}
        tied["account"]["gross_limit"] = 5000.0

        def sequence():
            node = ReusableRobustTwoNameSolve(
                "tie", {**SU_PARAMS, "cardinality": 1, "min_ticket": 0.0}
            )
            node.run(_ctx(tmp_path), first)
            return node.run(_ctx(tmp_path), tied)

        one, two = sequence(), sequence()
        cold = _su_node(cardinality=1, min_ticket=0.0).run(_ctx(tmp_path), tied)
        assert one["target"] == two["target"] and one["trades"] == two["trades"]
        assert one["metrics"]["objective"] == pytest.approx(cold["metrics"]["objective"])
        assert one["metrics"]["gross_exposure"] <= 5000.0 + 1e-6


#: appsi_highs' own words when a solve ends with no loadable solution (pyomo
#: 6.10, ``contrib/appsi/solvers/highs.py``): an infeasible program, or a time
#: limit reached before any incumbent.
_APPSI_NO_SOLUTION = (
    "A feasible solution was not found, so no solution can be loaded. If using the "
    "appsi.solvers.Highs interface, you can set opt.config.load_solution=False. If using "
    "the environ.SolverFactory interface, you can set opt.solve(model, load_solutions = "
    "False). Then you can check results.termination_condition and "
    "results.best_feasible_objective before loading a solution."
)


class HaltedSolve(TwoNameSolve):
    """TwoNameSolve whose real, resolved solver ends every solve with no loadable
    solution: appsi's own RuntimeError, raised deterministically rather than
    depending on how far HiGHS gets before a time limit."""

    def _resolve_solver(self):
        solver = super()._resolve_solver()

        def halted(model, **kwargs):
            del model, kwargs
            raise RuntimeError(_APPSI_NO_SOLUTION)

        solver.solve = halted
        return solver


def _su_large_fixture(seed=7, n_names=12, n_tranches=3, n_omega=32):
    """A seeded instance HiGHS cannot finish at a zero time limit.

    12 names (three already held), three exit tranches each, 32 scenarios
    sharing one common factor; with ``cardinality`` 4 the optimum is
    combinatorial and takes a real branch-and-bound search.
    """
    import numpy as np

    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    prices = rng.uniform(20.0, 400.0, n_names)
    held = [int(rng.integers(0, 15)) if i < 3 else 0 for i in range(n_names)]
    rows = {
        name: {
            "price": float(prices[i]),
            "held": held[i],
            "x_max": 6000.0,
            "cost_buy": float(prices[i] * 3e-4),
            "cost_sell": float(prices[i] * 3e-4),
            "exit_cost_per_share": float(prices[i] * 3e-4),
        }
        for i, name in enumerate(names)
    }
    common = rng.normal(0.0, 0.01, n_omega)
    r = {}
    for name in names:
        drift = rng.normal(0.002, 0.002, n_tranches).cumsum()
        r[name] = [
            [
                float(drift[k] + 0.6 * common[o] * np.sqrt(k + 1) + rng.normal(0.0, 0.01))
                for o in range(n_omega)
            ]
            for k in range(n_tranches)
        ]
    cash = 30_000.0
    w0 = cash + sum(rows[name]["price"] * rows[name]["held"] for name in names)
    account = {
        "cash": cash,
        "buying_power": cash,
        "wealth_lo": 0.5 * w0,
        "wealth_hi": 1.5 * w0,
        "sale_credit": 1.0,
        "cash_reserve": 0.0,
        "gross_limit": 25_000.0,
    }
    weights = [1.0 / n_omega] * n_omega
    return {"names": names, "rows": rows, "weights": weights, "r": r, "account": account}


class TestScenarioUtilityTimeLimit:
    """Plan §4.4's breaker: a declared solver time limit is a HALT, never a
    degraded fill. Under appsi_highs the limit is HiGHS's own ``time_limit``
    option, declared through ``solver_options`` and applied verbatim (the
    determinism pins merge under it). A halt that found an incumbent
    returns ``maxTimeLimit``, which ``extract`` refuses by name; a halt
    before any incumbent makes appsi raise from ``solve`` itself, which the
    doorway re-raises naming the node. Either way nothing is sized.

    The named re-raise is pinned DETERMINISTICALLY (``HaltedSolve``: the
    resolved solver raises appsi's own error), because a zero time limit on
    a small program may still return optimal. One real-HiGHS integration
    check runs a zero limit on an instance too large to finish."""

    def test_the_time_limit_reaches_highs_through_solver_options(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "pyomo", None)
        options = _su_node(solver_options={"time_limit": 8.0})._solver_options()
        assert options == {"mip_rel_gap": 0, "threads": 1, "random_seed": 0, "time_limit": 8.0}

    def test_a_generous_time_limit_solves_exactly_like_none(self, tmp_path):
        free = _su_node().run(_ctx(tmp_path), _su_fixture())
        limited = _su_node(solver_options={"time_limit": 30.0}).run(_ctx(tmp_path), _su_fixture())
        assert limited["target"] == free["target"]
        assert limited["trades"] == free["trades"]

    def test_a_halt_before_any_incumbent_refuses_by_name(self, tmp_path):
        node = HaltedSolve("size", SU_PARAMS)
        with pytest.raises(
            RuntimeError, match=r"^size: the solver returned no loadable solution"
        ) as caught:
            node.run(_ctx(tmp_path), _su_fixture())
        assert isinstance(caught.value.__cause__, RuntimeError)
        assert str(caught.value.__cause__) == _APPSI_NO_SOLUTION
        assert node.solve_record is None  # the solve raised: no record, no target

    def test_the_refusal_keeps_the_solvers_own_words(self, tmp_path):
        with pytest.raises(RuntimeError) as caught:
            HaltedSolve("size", SU_PARAMS).run(_ctx(tmp_path), _su_fixture())
        assert _APPSI_NO_SOLUTION in str(caught.value)

    def test_a_real_zero_time_limit_halt_refuses_by_name(self, tmp_path):
        """The INTEGRATION check: real HiGHS, a real time limit of zero.

        The instance solves to a non-trivial optimum without a limit, so a
        refusal under the limit is the halt, never an infeasible program.
        Whether HiGHS halts before an incumbent (appsi raises, re-raised by
        name) or after one (``maxTimeLimit``, refused by ``extract``), the
        refusal names the node and nothing is sized.
        """
        params = {**SU_PARAMS, "cardinality": 4, "min_ticket": 0.0}
        free = TwoNameSolve("size", params).run(_ctx(tmp_path), _su_large_fixture())
        assert free["trades"]
        node = TwoNameSolve("size", {**params, "solver_options": {"time_limit": 0.0}})
        with pytest.raises(
            RuntimeError,
            match=(
                r"^size: (the solver returned no loadable solution"
                r"|solver finished with termination condition 'maxTimeLimit')"
            ),
        ):
            node.run(_ctx(tmp_path), _su_large_fixture())

    def test_a_halt_with_an_incumbent_is_refused_by_extract(self):
        from types import SimpleNamespace

        results = SimpleNamespace(solver=SimpleNamespace(termination_condition="maxTimeLimit"))
        with pytest.raises(RuntimeError, match=r"^size: .*'maxTimeLimit', not 'optimal'"):
            _su_node().extract(None, results)


# ---------------------------------------------------------------------------
# SolveRecord row slacks read off HiGHS's own arrays — the SAME record, faster
# ---------------------------------------------------------------------------


class SlackToyLP(PyomoSolve):
    """An LP with one component per bound shape and an imported ``dual`` Suffix.

    Lower-only, upper-only, equality and ranged rows, a literal constant in
    a body, and a MUTABLE-Param constant in a body on each side — the
    shapes appsi moves into row bounds — so the HiGHS-array slack is held to
    the Pyomo evaluation on every one. Optimum: x1 = 2.5, x2 = 1.5.
    """

    role = "transform"
    outputs = ("x",)

    def build_model(self, inputs, params):
        from pyomo.environ import (
            ConcreteModel,
            Constraint,
            NonNegativeReals,
            Objective,
            Param,
            Suffix,
            Var,
            maximize,
        )

        model = ConcreteModel()
        model.x = Var([1, 2], domain=NonNegativeReals)
        model.p = Param(initialize=2.0, mutable=True)
        model.value = Objective(expr=3 * model.x[1] + 2 * model.x[2], sense=maximize)
        model.lower_only = Constraint(expr=model.x[1] >= 0.5)
        model.upper_only = Constraint(expr=model.x[1] + model.x[2] <= 4)
        model.equality = Constraint(expr=model.x[1] - model.x[2] == 1)
        model.ranged = Constraint(expr=(0.0, model.x[2], 10.0))
        model.literal_constant = Constraint(expr=2 * model.x[1] + model.x[2] + 5 <= 20)
        model.mutable_lower = Constraint(expr=model.x[2] + model.p >= 0.25)
        model.mutable_upper = Constraint(expr=model.x[2] + model.p <= 9)
        model.per_index = Constraint([1, 2], rule=lambda m, i: m.x[i] <= 3 + m.p)
        model.dual = Suffix(direction=Suffix.IMPORT)
        return model

    def _solver_options(self):
        # HiGHS sizes a PROCESS-GLOBAL thread scheduler at the first solve that
        # uses one and refuses a later solve pinning another count (the
        # determinism pins say threads=1), so every solve in this suite pins 1.
        return {"threads": 1, **super()._solver_options()}

    def extract(self, model, results):
        return {"x": {i: float(model.x[i].value) for i in (1, 2)}}


class _Capture:
    """Mixin: keep the ``(solver, model, results)`` of the last solve, so one
    finished solve can be recorded BOTH ways."""

    captured = None

    def _solve(self, solver, model, **kwargs):
        results = super()._solve(solver, model, **kwargs)
        self.captured = (solver, model, results)
        return results


class CapturedToy(_Capture, SlackToyLP):
    pass


class CapturedSelect(_Capture, BudgetedSelect):
    pass


class CapturedTwoName(_Capture, TwoNameSolve):
    pass


class CapturedReusable(_Capture, ReusableRobustTwoNameSolve):
    pass


# ---------------------------------------------------------------------------
# The compiled parameter update: appsi's update_params minus pyomo's evaluator
# ---------------------------------------------------------------------------


def _lp_arrays(solver):
    """Every array of the LP HiGHS holds (matrix, costs, both bound pairs, offset), copied."""
    import numpy as np

    lp = solver._solver_model.getLp()
    arrays = {
        f"a_matrix_.{name}": np.asarray(getattr(lp.a_matrix_, name))
        for name in ("start_", "index_", "value_")
    }
    for name in ("col_cost_", "col_lower_", "col_upper_", "row_lower_", "row_upper_"):
        arrays[name] = np.asarray(getattr(lp, name))
    arrays["offset_"] = np.asarray([lp.offset_])
    return {name: array.copy() for name, array in arrays.items()}


def _assert_same_lp(a, b, where):
    """Bit equality: ``array_equal`` AND identical bytes (so -0.0 vs 0.0 and NaN cannot pass)."""
    import numpy as np

    assert a.keys() == b.keys()
    for name in a:
        assert np.array_equal(a[name], b[name]), (where, name)
        assert a[name].dtype == b[name].dtype and a[name].tobytes() == b[name].tobytes(), (where, name)


class _LpSpy:
    """Mixin: record the LP HiGHS holds after appsi's update and before it optimizes."""

    lps = None

    def _resolve_solver(self):
        solver = super()._resolve_solver()
        if self.lps is None:
            self.lps = []
        optimize = solver._solve  # appsi's private step that follows update()

        def spy(timer):
            self.lps.append(_lp_arrays(solver))
            return optimize(timer)

        solver._solve = spy
        return solver


class CompiledReusable(_LpSpy, _Capture, ReusableRobustTwoNameSolve):
    """The persistent opt-in with the compiled update on (the default)."""


class StockReusable(CompiledReusable):
    """The reference arm: appsi's own ``update_params``."""

    _PERSISTENT_COMPILED_UPDATE = False


class SqrtRowReusable(CompiledReusable):
    """A domain row whose coefficient holds a node the compiler does not handle."""

    def domain_constraints(self, model, inputs, params):
        from pyomo.environ import Constraint, Param, sqrt

        model.input_cap = Param(mutable=True, initialize=float(inputs.get("cap", 4.0)))
        model.capped = Constraint(expr=sqrt(model.input_cap) * model.x["AAA"] <= 1.0e9)

    def _persistent_domain_signature(self, inputs, prepared, params):
        del inputs, prepared, params
        return ("sqrt_row",)

    def _refresh_domain_constraints(self, model, inputs, params):
        del params
        model.input_cap.set_value(float(inputs.get("cap", 4.0)))


class SqrtRowStock(SqrtRowReusable):
    _PERSISTENT_COMPILED_UPDATE = False


class SwappedRowReusable(CompiledReusable):
    """A domain row that a persistent hit REPLACES: appsi finds it inside its own update."""

    refreshes = 0

    def domain_constraints(self, model, inputs, params):
        from pyomo.environ import Constraint, Param

        model.input_cap = Param(mutable=True, initialize=4.0)
        model.capped = Constraint(expr=model.input_cap * model.x["AAA"] <= 1.0e9)

    def _persistent_domain_signature(self, inputs, prepared, params):
        del inputs, prepared, params
        return ("swapped_row",)

    def _refresh_domain_constraints(self, model, inputs, params):
        del inputs, params
        self.refreshes += 1
        model.input_cap.set_value(4.0 + self.refreshes)
        if self.refreshes == 2:
            model.capped.set_value(2.0 * model.input_cap * model.x["AAA"] <= 1.0e9)


class SwappedRowStock(SwappedRowReusable):
    _PERSISTENT_COMPILED_UPDATE = False


def _persistent_minutes(n=6):
    """Seeded same-shape minutes: prices, holdings (some zero), returns, carried wealth,
    the robust block and a zero deviation all move; AAA has two tranches, BBB one."""
    import numpy as np

    rng = np.random.default_rng(20260929)
    base = TestScenarioUtilityPersistentReuse._second()
    held = [(3, 2), (0, 4), (5, 0), (0, 0), (2, 3), (4, 1)]
    carried = [350.0, 0.0, 125.0, 900.0, 0.0, 60.0]
    minutes = []
    for k in range(n):
        fixture = json.loads(json.dumps(base))
        for name, prices in (("AAA", (90.0, 115.0)), ("BBB", (40.0, 60.0))):
            fixture["rows"][name].update(
                price=float(rng.uniform(*prices)),
                held=held[k % len(held)][0 if name == "AAA" else 1],
                cost_buy=float(rng.uniform(0.02, 0.09)),
                cost_sell=float(rng.uniform(0.02, 0.09)),
                exit_cost_per_share=float(rng.uniform(0.01, 0.05)),
            )
        w = float(rng.uniform(0.3, 0.7))
        fixture["weights"] = [w, 1.0 - w]
        fixture["r"] = {
            "AAA": rng.normal(0.02, 0.02, (2, 2)).tolist(),
            "BBB": rng.normal(0.015, 0.02, 2).tolist(),
        }
        cash = float(rng.uniform(8000.0, 10000.0))
        fixture["account"].update(
            cash=cash, buying_power=cash, carried_wealth=carried[k % len(carried)],
            cash_reserve=float(rng.uniform(0.0, 200.0)),
        )

        def deviation():
            return float(rng.uniform(0.0, 0.03))

        fixture["mean_uncertainty"] = {
            "budget": float(rng.uniform(0.5, 2.0)),
            "deviation_below": {"AAA": [deviation(), deviation()], "BBB": [deviation()]},
            "deviation_above": {"AAA": [deviation(), deviation()], "BBB": [deviation()]},
        }
        if k == 3:
            fixture["mean_uncertainty"]["deviation_below"]["AAA"][0] = 0.0
        if k == 2:  # a falling AAA that is held: the book sells
            fixture["r"]["AAA"] = [[-0.04, -0.03], [-0.05, -0.04]]
        fixture["cap"] = float(rng.uniform(2.0, 9.0))
        minutes.append(fixture)
    return minutes


def _run_minutes(cls, tmp_path, minutes=None, node=None):
    """One cold solve then one cache hit per minute; returns ``(node, outputs, records)``.

    A ``node`` the caller already ran cold skips the cold solve here.
    """
    fixtures = list(minutes or _persistent_minutes())
    if node is None:
        node = cls("arm", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})
        fixtures.insert(0, TestScenarioUtilityPersistentReuse._first())
    outputs, records = [], []
    for fixture in fixtures:
        outputs.append(node.run(_ctx(tmp_path), fixture))
        records.append(node.solve_record.to_obj())
        records[-1].pop("seconds")
    return node, outputs, records


def _only_entry(node):
    (entry,) = node._persistent_cache.values()
    return entry


class TestCompiledParamUpdate:
    """The persistent path's per-minute ``update_params`` is compiled once and replayed.

    appsi evaluates ~22k mutable expressions per minute through pyomo's
    visitor (~4.5 us each, ~100 ms of a joint solve's ~100 ms update). The
    compiled update makes the SAME highspy calls in the SAME order with
    values from the SAME arithmetic, so the HiGHS model is bit-identical;
    anything it cannot prove identical it hands back to appsi.
    """

    @pytest.mark.parametrize(
        "cls_fast, cls_stock",
        [(CompiledReusable, StockReusable), (SqrtRowReusable, SqrtRowStock)],
        ids=["base_rows", "an_unhandled_node_in_a_domain_row"],
    )
    def test_the_highs_model_is_bit_identical_to_appsis_own_update_every_minute(
        self, tmp_path, cls_fast, cls_stock
    ):
        fast, fast_out, fast_rec = _run_minutes(cls_fast, tmp_path)
        stock, stock_out, stock_rec = _run_minutes(cls_stock, tmp_path)
        updater = _only_entry(fast).get("updater")
        assert updater is not None, "the compiled update never engaged"
        assert updater.n_compiled > 100 and not updater.retired
        assert _only_entry(fast)["solver"].update_config.update_params is False
        assert _only_entry(stock).get("updater") is None
        assert _only_entry(stock)["solver"].update_config.update_params is True
        assert len(fast.lps) == len(stock.lps) == 7
        for minute, (a, b) in enumerate(zip(fast.lps, stock.lps)):
            _assert_same_lp(a, b, minute)
        # not vacuous: every minute moved the matrix values, bounds and costs
        for name in ("a_matrix_.value_", "row_upper_", "col_upper_", "col_cost_"):
            assert len({lp[name].tobytes() for lp in fast.lps}) == len(fast.lps), name
        assert fast_out == stock_out
        assert fast_rec == stock_rec
        assert all(rec["termination"] == "optimal" for rec in fast_rec)
        assert any(o["trades"]["AAA"]["sell"] > 0 for o in fast_out)  # sells and buys both occur

    def test_every_appsi_helper_kind_matches_appsi_on_a_plain_model(self):
        import numpy as np
        from pyomo.environ import (
            ConcreteModel, Constraint, Objective, Param, SolverFactory, Var, maximize,
        )

        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        def build():
            m = ConcreteModel()
            m.lo = Param(mutable=True, initialize=0.5)
            m.hi = Param(mutable=True, initialize=4.0)
            m.a = Param([0, 1], mutable=True, initialize=1.0)
            m.off = Param(mutable=True, initialize=1.0)
            m.rhs = Param(mutable=True, initialize=6.0)
            m.x = Var([0, 1], bounds=lambda m, i: (m.lo, m.hi))
            m.row = Constraint(expr=m.a[0] * m.x[0] + m.a[1] * m.x[1] <= m.rhs)
            m.flip = Constraint(expr=m.x[0] - 2 * m.a[0] * m.x[1] >= -m.rhs)
            m.obj = Objective(expr=m.a[1] * m.x[0] - m.x[1] + m.off, sense=maximize)
            return m

        fast_model, stock_model = build(), build()
        fast, stock = SolverFactory("appsi_highs"), SolverFactory("appsi_highs")
        fast.set_instance(fast_model)
        stock.set_instance(stock_model)
        updater = _CompiledParamUpdate.attach(fast)
        helpers = [h for group in _CompiledParamUpdate._registries(fast) for h in group]
        assert {type(h).__name__ for h in helpers} == {
            "_MutableLinearCoefficient", "_MutableConstraintBounds", "_MutableVarBounds",
            "_MutableObjectiveCoefficient", "_MutableObjectiveOffset",
        }
        assert updater.n_compiled == len(helpers) and updater.n_fallback == 0
        rng = np.random.default_rng(3)
        for step in range(6):
            draw = {
                "lo": float(rng.uniform(0.0, 1.0)), "hi": float(rng.uniform(2.0, 5.0)),
                "off": float(rng.normal()), "rhs": float(rng.uniform(1.0, 9.0)),
                "a": [0.0 if step == 3 else float(rng.normal()), float(rng.normal())],
            }
            for m in (fast_model, stock_model):
                m.lo.set_value(draw["lo"])
                m.hi.set_value(draw["hi"])
                m.off.set_value(draw["off"])
                m.rhs.set_value(draw["rhs"])
                for i, value in enumerate(draw["a"]):
                    m.a[i].set_value(value)
            assert updater.apply() is True
            fast.update()
            stock.update()
            _assert_same_lp(_lp_arrays(fast), _lp_arrays(stock), step)

    def test_an_unhandled_node_falls_back_per_helper_and_the_rest_stay_compiled(self, tmp_path):
        node, _, _ = _run_minutes(SqrtRowReusable, tmp_path)
        updater = _only_entry(node)["updater"]
        assert 1 <= updater.n_fallback < updater.n_compiled
        clean, _, _ = _run_minutes(CompiledReusable, tmp_path)
        assert _only_entry(clean)["updater"].n_fallback == 0

    def test_a_compiled_value_that_differs_from_pyomos_is_never_trusted(self, tmp_path, monkeypatch):
        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        monkeypatch.setattr(
            _CompiledParamUpdate, "program", staticmethod(lambda expr: (lambda: 1.0))
        )
        wrong, wrong_out, _ = _run_minutes(CompiledReusable, tmp_path)
        stock, stock_out, _ = _run_minutes(StockReusable, tmp_path)
        updater = _only_entry(wrong)["updater"]
        assert updater.n_fallback > 0.9 * (updater.n_fallback + updater.n_compiled)
        for minute, (a, b) in enumerate(zip(wrong.lps, stock.lps)):
            _assert_same_lp(a, b, minute)
        assert wrong_out == stock_out

    @pytest.mark.parametrize(
        "missing",
        [
            "_mutable_helpers", "_mutable_bounds", "_objective_helpers", "_solver_model", "_sol",
            "_last_results_object", "update_config",
        ],
    )
    def test_an_unknown_appsi_layout_keeps_appsis_own_update(self, missing):
        import types

        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        def stub():
            return types.SimpleNamespace(
                _mutable_helpers={}, _mutable_bounds={}, _objective_helpers=[],
                _solver_model=object(), _sol=object(), _last_results_object=None,
                update_config=types.SimpleNamespace(update_params=True),
            )

        whole = stub()
        assert _CompiledParamUpdate.attach(whole) is not None  # the stub is a valid layout
        assert whole.update_config.update_params is False
        broken = stub()
        delattr(broken, missing)
        assert _CompiledParamUpdate.attach(broken) is None
        if missing != "update_config":
            assert broken.update_config.update_params is True  # nothing was switched off

    @pytest.mark.parametrize(
        "attribute, wrong",
        [
            ("_mutable_helpers", []), ("_mutable_bounds", []), ("_objective_helpers", {}),
        ],
    )
    def test_a_registry_of_another_shape_keeps_appsis_own_update(self, attribute, wrong):
        import types

        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        solver = types.SimpleNamespace(
            _mutable_helpers={}, _mutable_bounds={}, _objective_helpers=[],
            _solver_model=object(), _sol=None, _last_results_object=None,
            update_config=types.SimpleNamespace(update_params=True),
        )
        setattr(solver, attribute, wrong)
        assert _CompiledParamUpdate.attach(solver) is None
        assert solver.update_config.update_params is True

    def test_a_real_solver_with_another_registry_layout_runs_appsis_own_update(self, tmp_path):
        class OtherDict(dict):
            pass

        node = CompiledReusable("arm", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})
        node.run(_ctx(tmp_path), TestScenarioUtilityPersistentReuse._first())
        solver = _only_entry(node)["solver"]
        solver._mutable_helpers = OtherDict(solver._mutable_helpers)
        _, out, rec = _run_minutes(CompiledReusable, tmp_path, node=node)
        assert _only_entry(node)["updater"] is None
        assert solver.update_config.update_params is True
        stock, stock_out, stock_rec = _run_minutes(StockReusable, tmp_path)
        assert out == stock_out[1:] and rec == stock_rec[1:]  # the hit minutes; [0] is the cold solve
        for minute, (a, b) in enumerate(zip(node.lps, stock.lps)):
            _assert_same_lp(a, b, minute)

    def test_a_registry_that_moved_since_compile_retires_to_appsis_own_update(self, tmp_path):
        fast, fast_out, fast_rec = _run_minutes(SwappedRowReusable, tmp_path)
        stock, stock_out, stock_rec = _run_minutes(SwappedRowStock, tmp_path)
        updater = _only_entry(fast)["updater"]
        assert updater.retired
        assert _only_entry(fast)["solver"].update_config.update_params is True
        assert fast.refreshes == stock.refreshes == 6
        for minute, (a, b) in enumerate(zip(fast.lps, stock.lps)):
            _assert_same_lp(a, b, minute)
        assert fast_out == stock_out and fast_rec == stock_rec

    def test_the_previous_solution_is_invalid_after_a_compiled_update(self, tmp_path):
        node, _, _ = _run_minutes(CompiledReusable, tmp_path)
        solver, model, _ = node.captured
        loader = solver._last_results_object.solution_loader  # appsi's own record of the last solve
        assert PyomoSolve._highs_row_slacks(solver, model) is not None  # valid right after a solve
        assert solver._sol is not None
        loader.get_primals()
        assert _only_entry(node)["updater"].apply() is True
        assert solver._sol is None
        assert PyomoSolve._highs_row_slacks(solver, model) is None  # no stale arrays
        with pytest.raises(RuntimeError, match="no longer valid"):
            loader.get_primals()

    def test_appsis_own_update_params_invalidates_the_same_way(self, tmp_path):
        node, _, _ = _run_minutes(StockReusable, tmp_path)
        solver, model, _ = node.captured
        loader = solver._last_results_object.solution_loader
        solver.update_params()
        assert solver._sol is None and PyomoSolve._highs_row_slacks(solver, model) is None
        with pytest.raises(RuntimeError, match="no longer valid"):
            loader.get_primals()


def _program_expressions():
    """``(label, builder)`` for each shape the doorway's mutable rows produce, plus the rest of the family."""
    from pyomo.core.expr.numeric_expr import NPV_MaxExpression, NPV_MinExpression

    return {
        "bare_param": lambda m: m.p[0],
        "bare_scalar_param": lambda m: m.s,
        "negated_param": lambda m: -m.p[0],
        "int_times_param": lambda m: 3 * m.p[0],
        "param_times_float": lambda m: m.p[0] * 0.1,
        "param_times_param": lambda m: m.p[0] * m.p[1],
        "int_param_times_int": lambda m: m.i * 7,
        "int_param_times_int_param": lambda m: m.i * m.i,
        "sum_of_params": lambda m: m.p[0] + m.p[1],
        "difference": lambda m: m.p[0] - m.p[1],
        "scaled_difference": lambda m: 3 * (m.p[0] - m.s),
        "negated_sum": lambda m: -(m.p[0] + m.p[1]),
        "nary_sum": lambda m: m.p[0] + m.p[1] + m.p[2] + m.s,
        "negated_scaled_sum": lambda m: -(2 * m.s + 3 * m.p[2]),
        "deep_sum_of_products": lambda m: m.s - ((m.p[0] * m.p[1] + m.p[1] * m.p[2]) + m.p[2] * m.p[0]),
        "division": lambda m: m.p[0] / m.p[1],
        "power": lambda m: m.p[0] ** 2,
        "max": lambda m: NPV_MaxExpression((m.p[0], 0.5)),
        "min": lambda m: NPV_MinExpression((m.p[0], m.p[1])),
        "constant_float": lambda m: 0.25,
        "constant_int": lambda m: 7,
    }


class TestExpressionProgram:
    """``_CompiledParamUpdate.program`` reproduces ``value(expr)`` bit for bit, type included."""

    @staticmethod
    def _model(rng):
        from pyomo.environ import ConcreteModel, Param

        m = ConcreteModel()
        m.p = Param([0, 1, 2], mutable=True, initialize=1.0)
        m.s = Param(mutable=True, initialize=1.0)
        m.i = Param(mutable=True, initialize=1)
        return m

    @staticmethod
    def _draw(rng):
        pool = [0.0, -0.0, 1e-310, 1e300, -1e-300, 0.1, 0.7, 3.0, -2.5, 1.0 / 3.0]
        if rng.random() < 0.4:
            return pool[int(rng.integers(len(pool)))]
        return float(rng.normal()) * 10.0 ** int(rng.integers(-6, 7))

    @pytest.mark.parametrize("label", sorted(_program_expressions()))
    def test_every_supported_shape_matches_pyomos_evaluator(self, label):
        import numpy as np
        import struct

        from pyomo.environ import value

        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        rng = np.random.default_rng(11)
        m = self._model(rng)
        expr = _program_expressions()[label](m)
        program = _CompiledParamUpdate.program(expr)
        assert program is not None, label
        for _ in range(60):
            for p in m.p.values():
                p.set_value(self._draw(rng))
            m.s.set_value(self._draw(rng))
            m.i.set_value(int(rng.integers(-50, 50)))
            try:
                want = value(expr)
            except (ArithmeticError, ValueError) as exc:  # e.g. 1/0, 1e300**2: the program raises too
                with pytest.raises(type(exc)):
                    program()
                continue
            got = program() if callable(program) else program
            assert type(got) is type(want), (label, got, want)
            assert struct.pack("<d", float(got)) == struct.pack("<d", float(want)), (label, got, want)

    @pytest.mark.parametrize("label", ["sqrt_of_param", "abs_of_param", "a_variable", "a_string"])
    def test_an_unhandled_node_or_leaf_compiles_to_none(self, label):
        from pyomo.environ import ConcreteModel, Param, Var, sqrt

        from dskit.pipeline.libs.pyomo import _CompiledParamUpdate

        m = ConcreteModel()
        m.p = Param(mutable=True, initialize=2.0)
        m.v = Var(initialize=1.0)
        expr = {
            "sqrt_of_param": lambda: sqrt(m.p) * 3,
            "abs_of_param": lambda: abs(-m.p),
            "a_variable": lambda: m.v,
            "a_string": lambda: "x",
        }[label]()
        assert _CompiledParamUpdate.program(expr) is None


def _toy_run(tmp_path):
    node = CapturedToy("lp", {})
    node.run(_ctx(tmp_path), {})
    return node


def _select_run(tmp_path):
    node = CapturedSelect("select", PARAMS)
    node.run(_ctx(tmp_path), _inputs())
    return node


def _two_name_run(tmp_path):
    node = CapturedTwoName("size", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})
    node.run(_ctx(tmp_path), _su_fixture(names=["AAA", "BBB"]))
    return node


def _persistent_runs(tmp_path):
    """Yield the node after its cold solve and again after its warm re-solve."""
    node = CapturedReusable("reuse", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})
    node.run(_ctx(tmp_path), TestScenarioUtilityPersistentReuse._first())
    yield node
    node.run(_ctx(tmp_path), TestScenarioUtilityPersistentReuse._second())
    yield node


def _every_solved_node(tmp_path):
    yield _toy_run(tmp_path)
    yield _select_run(tmp_path)
    yield _two_name_run(tmp_path)
    yield from _persistent_runs(tmp_path)


def _active_rows(model):
    from pyomo.environ import Constraint

    return list(model.component_data_objects(Constraint, active=True, descend_into=True))


def _assert_same_record(fast, slow):
    """Every field equal; every component row equal, ``min_slack`` within 1e-9."""
    assert fast.to_obj().keys() == slow.to_obj().keys() == set(SolveRecord.field_names())
    for name in SolveRecord.field_names():
        if name != "binding":
            assert getattr(fast, name) == getattr(slow, name), name
    assert len(fast.binding) == len(slow.binding) > 0
    for a, b in zip(fast.binding, slow.binding):
        assert a.keys() == b.keys(), a["name"]
        for key in a:
            if key == "min_slack" and a[key] is not None and b[key] is not None:
                assert a[key] == pytest.approx(b[key], abs=1e-9), a["name"]
            else:
                assert a[key] == b[key], (a["name"], key)


def _both_records(node):
    """The record from the HiGHS arrays and the record from Pyomo, one solve."""
    solver, model, results = node.captured
    slacks = PyomoSolve._highs_row_slacks(solver, model)
    assert slacks is not None
    name = node.params.get("solver", DEFAULT_SOLVER)
    slow = SolveRecord.from_solve(model, results, name, 0.25)
    fast = SolveRecord.from_solve(model, results, name, 0.25, row_slacks=slacks)
    return model, slacks, fast, slow


class TestSolveRecordRowSlacks:
    """Row slacks read off the appsi HiGHS arrays (activity and row bounds)
    instead of walking every constraint body through Pyomo's evaluator.

    The fast path is an OPTIMIZATION: the record it builds must equal the
    Pyomo record on every real solve; every other solver, and every row the
    arrays did not answer, keeps the exact Pyomo evaluation.
    """

    def test_the_highs_array_record_equals_the_pyomo_record(self, tmp_path):
        seen = 0
        for node in _every_solved_node(tmp_path):
            model, slacks, fast, slow = _both_records(node)
            _assert_same_record(fast, slow)
            active = _active_rows(model)
            assert len(active) == slow.constraints and set(active) <= set(slacks)
            seen += 1
        assert seen == 5

    def test_every_bound_shape_and_the_duals_are_covered(self, tmp_path):
        model, slacks, fast, slow = _both_records(_toy_run(tmp_path))
        rows = _binding(fast)
        assert set(rows) == {
            "lower_only", "upper_only", "equality", "ranged", "literal_constant",
            "mutable_lower", "mutable_upper", "per_index",
        }
        # x = (2.5, 1.5): the sum row and the equality bind; a lower-only row
        # (2.5 - 0.5), a ranged row (1.5 to its lower bound) and a row with a
        # constant in its body (20 - 11.5) keep their own slack.
        assert rows["upper_only"]["binding"] == 1 and rows["equality"]["binding"] == 1
        assert rows["lower_only"]["min_slack"] == pytest.approx(2.0)
        assert rows["ranged"]["min_slack"] == pytest.approx(1.5)
        assert rows["literal_constant"]["min_slack"] == pytest.approx(8.5)
        assert rows["mutable_lower"]["min_slack"] == pytest.approx(3.25)
        assert rows["mutable_upper"]["min_slack"] == pytest.approx(5.5)
        assert rows["per_index"]["rows"] == 2 and rows["per_index"]["min_slack"] == pytest.approx(2.5)
        # The dual path is untouched: present, and equal row for row (_assert_same_record).
        assert any("dual" in row for row in fast.binding)
        _assert_same_record(fast, slow)

    def test_the_run_never_evaluates_a_row_through_pyomo_under_appsi_highs(
        self, tmp_path, monkeypatch
    ):
        def refuse(data):
            raise AssertionError(f"pyomo evaluated {data.name} though HiGHS answered it")

        monkeypatch.setattr(SolveRecord, "_row_slack", staticmethod(refuse))
        seen = 0
        for node in _every_solved_node(tmp_path):
            record = node.solve_record
            assert record is not None and record.termination == "optimal"
            assert record.constraints > 0
            assert any(row["min_slack"] is not None for row in record.binding)
            seen += 1
        assert seen == 5

    def test_no_row_slacks_is_the_pyomo_record(self, tmp_path):
        solver, model, results = _toy_run(tmp_path).captured
        default = SolveRecord.from_solve(model, results, DEFAULT_SOLVER, 0.25)
        assert SolveRecord.from_solve(
            model, results, DEFAULT_SOLVER, 0.25, row_slacks=None
        ) == default
        assert SolveRecord.from_solve(
            model, results, DEFAULT_SOLVER, 0.25, row_slacks={}
        ) == default

    def test_a_row_missing_from_the_mapping_falls_back_to_pyomo_per_row(
        self, tmp_path, monkeypatch
    ):
        node = _toy_run(tmp_path)
        model, slacks, _, slow = _both_records(node)
        results = node.captured[2]
        partial = {row: slack for row, slack in slacks.items()
                   if row is not model.upper_only and row is not model.per_index[2]}
        asked, real = [], SolveRecord._row_slack

        def spy(data):
            asked.append(data)
            return real(data)

        monkeypatch.setattr(SolveRecord, "_row_slack", staticmethod(spy))
        record = SolveRecord.from_solve(model, results, DEFAULT_SOLVER, 0.25, row_slacks=partial)
        assert sorted(row.name for row in asked) == ["per_index[2]", "upper_only"]
        _assert_same_record(record, slow)

    def test_a_mapped_row_is_used_as_given_and_none_means_no_slack(self, tmp_path, monkeypatch):
        solver, model, results = _toy_run(tmp_path).captured
        monkeypatch.setattr(SolveRecord, "_row_slack", staticmethod(lambda data: 1 / 0))
        every = {row: 5.0 for row in _active_rows(model)}
        every[model.upper_only] = 7.5  # differs from the truth (0.0): the mapping must win
        every[model.equality] = None  # no finite slack: recorded as none, never re-evaluated
        record = SolveRecord.from_solve(model, results, DEFAULT_SOLVER, 0.25, row_slacks=every)
        rows = _binding(record)
        assert rows["upper_only"]["min_slack"] == 7.5 and rows["upper_only"]["binding"] == 0
        assert rows["equality"]["rows"] == 1 and rows["equality"]["min_slack"] is None
        assert rows["equality"]["binding"] == 0
        assert rows["lower_only"]["min_slack"] == 5.0

    @pytest.mark.parametrize(
        "solver",
        [
            None,
            SimpleNamespace(),
            # every private attribute the reader wants, on something that is NOT appsi HiGHS
            SimpleNamespace(_solver_model=object(), _pyomo_con_to_solver_con_map={}, _model=None),
        ],
        ids=["none", "bare-object", "lookalike"],
    )
    def test_a_solver_that_is_not_appsi_highs_reads_nothing(self, tmp_path, solver):
        _, model, _ = _toy_run(tmp_path).captured
        assert PyomoSolve._highs_row_slacks(solver, model) is None

    def test_an_appsi_solver_missing_a_private_attribute_reads_nothing(self, tmp_path):
        for attribute in ("_solver_model", "_pyomo_con_to_solver_con_map"):
            solver, model, _ = _toy_run(tmp_path).captured
            assert PyomoSolve._highs_row_slacks(solver, model) is not None
            delattr(solver, attribute)
            assert PyomoSolve._highs_row_slacks(solver, model) is None

    def test_a_row_map_that_disagrees_with_the_arrays_reads_nothing(self, tmp_path):
        solver, model, _ = _toy_run(tmp_path).captured
        solver._pyomo_con_to_solver_con_map[object()] = 10_000  # a row HiGHS never held
        assert PyomoSolve._highs_row_slacks(solver, model) is None

    def test_a_solver_that_solved_another_model_reads_nothing(self, tmp_path):
        solver, _, _ = _toy_run(tmp_path).captured
        _, other, _ = _select_run(tmp_path).captured
        assert PyomoSolve._highs_row_slacks(solver, other) is None

    def test_a_solve_with_no_solution_reads_nothing(self):
        from pyomo.environ import ConcreteModel, Constraint, Objective, SolverFactory, Var

        model = ConcreteModel()
        model.x = Var(bounds=(0.0, 5.0))
        model.value = Objective(expr=model.x)
        model.impossible = Constraint(expr=model.x >= 10.0)
        solver = SolverFactory(DEFAULT_SOLVER)
        solver.options["threads"] = 1  # see SlackToyLP._solver_options
        with pytest.raises(RuntimeError):
            solver.solve(model)
        assert PyomoSolve._highs_row_slacks(solver, model) is None

    def test_another_highs_interface_keeps_the_pyomo_evaluation(self, tmp_path):
        node = CapturedToy("lp", {"solver": "highs"})
        node.run(_ctx(tmp_path), {})
        solver, model, _ = node.captured
        assert PyomoSolve._highs_row_slacks(solver, model) is None
        rows = _binding(node.solve_record)
        assert rows["equality"]["binding"] == 1 and rows["upper_only"]["binding"] == 1
        assert rows["lower_only"]["min_slack"] == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# Tangent windows: only the tangents that can be the minimum inside a rigorous
# per-scenario wealth range stay live, and W[o] is bounded to that range
# ---------------------------------------------------------------------------

#: Solver options for the exactness tests ONLY: tight enough that two
#: different-but-equivalent programs must agree on the optimal objective.
_TIGHT_OPTIONS = {
    "mip_abs_gap": 1e-12,
    "mip_feasibility_tolerance": 1e-9,
    "primal_feasibility_tolerance": 1e-9,
    "dual_feasibility_tolerance": 1e-9,
}

#: 32 seeded random instances (the exactness property's population).
_WINDOW_SEEDS = tuple(range(20260929, 20260929 + 32))

_WINDOW_S = 24
_WINDOW_TANGENTS = 32


def _window_instance(seed):
    """A seeded joint decision shaped like the live one, small enough for a unit test.

    Five names with one, two or three exit tranches, about half held, a
    third with carried wealth, tight cash on every fourth seed, a
    ``gross_limit`` on two seeds in three and a per-name cap below it on
    some, margin (buying power above cash, a negative reserve, a partial
    sale credit) on a few, a budgeted mean-error block on the even seeds, and a wealth
    envelope drawn by ``EquityKellyMIO``'s rule (half-width = notional cap
    times the largest scenario return, padded 1.5x). Returns the fixture
    and the node params (tight solver options included).
    """
    import numpy as np

    rng = np.random.default_rng(seed)
    n, k_max = 5, 3
    names = [f"N{i}" for i in range(n)]
    tranches = [int(k) for k in rng.choice((1, 1, 2, 3), size=n)]
    price = np.round(np.exp(rng.uniform(np.log(20.0), np.log(400.0), n)), 2)
    held = [int(rng.integers(1, 12)) if rng.random() < 0.5 else 0 for _ in range(n)]
    tight = seed % 4 == 0
    cash = round(float(rng.uniform(60.0, 400.0 if tight else 6000.0)), 2)
    reserve = round(float(rng.uniform(0.0, 0.5)) * cash, 2)
    if seed % 11 == 0:  # margin: cash may go negative down to the reserve
        reserve = -round(0.2 * cash, 2)
    carried = round(float(rng.uniform(200.0, 3000.0)), 2) if seed % 3 == 0 else 0.0
    marks = float(sum(price[i] * held[i] for i in range(n)))
    gross = cash + marks
    per_name_cap = 0.4 if seed % 5 == 0 else 1.0
    factor = rng.standard_normal((_WINDOW_S, k_max))
    idio = rng.standard_normal((n, _WINDOW_S, k_max))
    loading = rng.uniform(0.3, 0.8, n)
    shocks = loading[:, None, None] * factor[None] + np.sqrt(1.0 - loading**2)[:, None, None] * idio
    paths = np.cumsum(shocks, axis=2)
    paths -= paths.mean(axis=1, keepdims=True)
    root = np.sqrt(np.arange(1, k_max + 1))
    rows, r = {}, {}
    for i, name in enumerate(names):
        k = tranches[i]
        drift = rng.uniform(-3.0, 15.0) * 1e-4
        sigma = rng.uniform(8.0, 40.0) * 1e-4
        matrix = drift * root[:k, None] + sigma * paths[i, :, :k].T
        r[name] = matrix[0].tolist() if k == 1 else matrix.tolist()
        buy = float(rng.uniform(0.5, 6.0) * 1e-4 * price[i])
        sell = buy + float(rng.uniform(1e-4, 3e-4))
        rows[name] = {
            "price": float(price[i]),
            "held": held[i],
            "x_max": max(per_name_cap * gross, float(price[i]) * held[i]),
            "cost_buy": buy,
            "cost_sell": sell,
            "exit_cost_per_share": sell,
        }
    w0 = cash + marks + carried
    extreme = max(0.05, max(float(np.abs(np.asarray(v)).max()) for v in r.values()))
    cap = min(sum(row["x_max"] for row in rows.values()), gross)
    span = max(cap * extreme, 0.05 * w0) * 1.5
    account = {
        "cash": cash,
        "buying_power": cash * (2.0 if seed % 7 == 0 else 1.0),
        "sale_credit": 0.5 if seed % 5 == 1 else 1.0,
        "cash_reserve": reserve,
        "gross_limit": None if seed % 3 == 1 else gross,
        "wealth_lo": max(0.01 * w0, w0 - span),
        "wealth_hi": w0 + span,
    }
    if carried > 0.0:
        account["carried_wealth"] = carried
    weights = rng.dirichlet(np.full(_WINDOW_S, 5.0)) if seed % 2 else np.full(_WINDOW_S, 1.0 / _WINDOW_S)
    fixture = {
        "names": names,
        "rows": rows,
        "weights": [float(w) for w in weights / weights.sum()],
        "r": r,
        "account": account,
    }
    if seed % 2 == 0:
        below = {}
        for i, name in enumerate(names):
            if rng.random() < 0.7 or not below and i == n - 1:
                below[name] = [float(v) for v in rng.uniform(2e-5, 6e-4, tranches[i])]
        fixture["mean_uncertainty"] = {
            "budget": float(rng.uniform(0.5, 2.5)),
            "deviation_below": below,
            "deviation_above": {name: list(values) for name, values in below.items()},
        }
    params = {
        **SU_PARAMS,
        "n_tangents": _WINDOW_TANGENTS,
        "n_scenarios_max": 64,
        "cvar_alpha": 0.95,
        "cvar_limit": None if seed % 3 == 0 else round(0.02 * w0, 2),
        "cardinality": None,
        "min_ticket": 0.0,
    }
    return fixture, params


class WindowedSolve(_Capture, RobustTwoNameSolve):
    """The doorway as a subclass that leaves wealth free of its domain rows opts in."""

    _WINDOW_PAST_PROTECTION = True


class FullEnvelopeSolve(WindowedSolve):
    """The reference arm: the full envelope and every tangent row, as before."""

    _TANGENT_WINDOW = False


def _live_tangent_rows(solver, model):
    """How many tangent rows HiGHS holds with a finite upper bound (the live ones)."""
    import numpy as np

    upper = np.asarray(solver._solver_model.getLp().row_upper_)
    rows = solver._pyomo_con_to_solver_con_map
    return sum(1 for con in model.tangent.values() if np.isfinite(upper[rows[con]]))


def _solve_pair(tmp_path, seed, robust=None):
    """Solve one seeded instance windowed and full, both at the tight tolerances."""
    fixture, params = _window_instance(seed)
    if robust is False:
        fixture.pop("mean_uncertainty", None)
    params = {**params, "solver_options": dict(_TIGHT_OPTIONS)}
    windowed = WindowedSolve("windowed", params)
    full = FullEnvelopeSolve("full", params)
    windowed.run(_ctx(tmp_path), json.loads(json.dumps(fixture)))
    full.run(_ctx(tmp_path), json.loads(json.dumps(fixture)))
    return fixture, windowed, full


class TestTangentWindowExactness:
    """The windowed program is the SAME program: equal optimum, nothing feasible cut.

    W[o] is a linear function of the decisions, so its range over the
    always-present rows is a polytope's shadow; a tangent that is never the
    minimum inside that range cannot change ``t[o]``. The tests below hold
    the full program (``_TANGENT_WINDOW = False``) against the windowed one
    on 32 seeded instances at tight tolerances, and the range against an
    independently written LP.
    """

    @pytest.mark.parametrize("seed", _WINDOW_SEEDS)
    def test_the_windowed_optimum_equals_the_full_optimum(self, tmp_path, seed):
        fixture, windowed, full = _solve_pair(tmp_path, seed)
        w_solver, w_model, _ = windowed.captured
        _, f_model, _ = full.captured
        assert w_model.objective() == pytest.approx(f_model.objective(), abs=1e-9, rel=0)
        # not vacuous: the window cut rows and narrowed W, the full arm cut nothing
        total = _WINDOW_S * _WINDOW_TANGENTS
        assert _live_tangent_rows(w_solver, w_model) < 0.5 * total
        assert _live_tangent_rows(*full.captured[:2]) == total
        envelope = fixture["account"]["wealth_hi"] - fixture["account"]["wealth_lo"]
        for o in range(_WINDOW_S):
            lower, upper = w_model.W[o].lb, w_model.W[o].ub
            assert upper - lower < 0.5 * envelope
            assert lower - 1e-6 <= f_model.W[o].value <= upper + 1e-6

    def test_the_default_solve_at_production_tolerances_matches_the_full_program(self, tmp_path):
        fixture, params = _window_instance(_WINDOW_SEEDS[4])
        windowed = WindowedSolve("windowed", params).run(_ctx(tmp_path), fixture)
        full = FullEnvelopeSolve("full", params).run(_ctx(tmp_path), fixture)
        assert windowed["target"] == full["target"]
        assert windowed["metrics"]["expected_utility"] == pytest.approx(
            full["metrics"]["expected_utility"], rel=1e-9
        )


def _relaxed_lp(fixture, o):
    """An independent statement of the ALWAYS-present rows, W[o] as an expression.

    ``b``/``s`` continuous, ``s <= held``, per-name notional ``<= x_max``,
    cash above the reserve, buying power, the gross limit, tranche values
    free per name, and (when the fixture carries a mean-error set) the
    protection as its own minimizing LP. Nothing here reads the doorway.
    """
    import numpy as np
    from pyomo.environ import ConcreteModel, Constraint, NonNegativeReals, Var

    names, rows, account = fixture["names"], fixture["rows"], fixture["account"]
    model = ConcreteModel()
    model.b = Var(names, domain=NonNegativeReals)
    model.s = Var(names, domain=NonNegativeReals, bounds=lambda m, i: (0.0, rows[i]["held"]))
    shape = {i: np.asarray(fixture["r"][i], dtype=float) for i in names}
    many = [i for i in names if shape[i].ndim == 2 and shape[i].shape[0] > 1]
    model.e = Var([(i, k) for i in many for k in range(shape[i].shape[0])], domain=NonNegativeReals)

    def q(i):
        return rows[i]["held"] + model.b[i] - model.s[i]

    model.allocation = Constraint(many, rule=lambda m, i: sum(
        m.e[i, k] for k in range(shape[i].shape[0])) == q(i))
    model.notional = Constraint(
        names, rule=lambda m, i: rows[i]["price"] * q(i) <= max(rows[i]["x_max"], 0.0))
    cash_after = account["cash"] + sum(
        (rows[i]["price"] - rows[i]["cost_sell"]) * model.s[i]
        - (rows[i]["price"] + rows[i]["cost_buy"]) * model.b[i] for i in names)
    model.cash = Constraint(expr=cash_after >= account["cash_reserve"])
    model.power = Constraint(expr=sum((rows[i]["price"] + rows[i]["cost_buy"]) * model.b[i]
                                      for i in names)
                             <= account["buying_power"] + account["sale_credit"] * sum(
        (rows[i]["price"] - rows[i]["cost_sell"]) * model.s[i] for i in names))
    if account.get("gross_limit") is not None:
        model.gross = Constraint(expr=sum(rows[i]["price"] * q(i) for i in names)
                                 <= account["gross_limit"])

    def value(i, k):
        row = shape[i][o] if shape[i].ndim == 1 else shape[i][k][o]
        return rows[i]["price"] * (1.0 + row) - rows[i]["exit_cost_per_share"]

    nominal = cash_after + account.get("carried_wealth", 0.0) + sum(
        value(i, 0) * q(i) if i not in many
        else sum(value(i, k) * model.e[i, k] for k in range(shape[i].shape[0]))
        for i in names)
    mean = fixture.get("mean_uncertainty")
    protection = 0.0
    if mean is not None:
        model.theta = Var(domain=NonNegativeReals)
        model.rho = Var(sorted(mean["deviation_below"]), domain=NonNegativeReals)

        def impact(i):
            dev = mean["deviation_below"][i]
            if i in many:
                return rows[i]["price"] * sum(dev[k] * model.e[i, k] for k in range(len(dev)))
            return rows[i]["price"] * dev[0] * q(i)

        model.counterpart = Constraint(
            sorted(mean["deviation_below"]), rule=lambda m, i: m.theta + m.rho[i] >= impact(i))
        budget = min(mean["budget"], float(len(mean["deviation_below"])))
        protection = budget * model.theta + sum(model.rho[i] for i in model.rho)
    model.nominal = nominal
    model.wealth = nominal - protection
    return model


def _extreme_of_relaxed_lp(fixture, o, sense):
    """The maximum (``sense=-1``) or minimum (``+1``) of W[o] over :func:`_relaxed_lp`."""
    from pyomo.environ import Objective, SolverFactory, minimize, maximize, value

    model = _relaxed_lp(fixture, o)
    model.probe = Objective(expr=model.wealth, sense=minimize if sense > 0 else maximize)
    solver = SolverFactory(DEFAULT_SOLVER)
    solver.solve(model)
    return float(value(model.probe))


def _protection_of(fixture, model):
    """The exact minimal protection at a solved relaxed LP's point: min over theta of
    ``budget * theta + sum(max(0, impact_i - theta))``, theta at 0 or an impact."""
    from pyomo.environ import value

    mean, rows = fixture["mean_uncertainty"], fixture["rows"]
    impacts = []
    for i in sorted(mean["deviation_below"]):
        dev = mean["deviation_below"][i]
        if (i, 0) in model.e:
            shares = [value(model.e[i, k]) for k in range(len(dev))]
        else:
            shares = [rows[i]["held"] + value(model.b[i]) - value(model.s[i])]
        impacts.append(rows[i]["price"] * sum(d * s for d, s in zip(dev, shares)))
    budget = min(mean["budget"], float(len(impacts)))
    return min(budget * t + sum(max(0.0, v - t) for v in impacts) for t in [0.0, *impacts])


class TestTangentWindowRange:
    """The per-scenario range is valid against the relaxation it claims to bound."""

    _PROBED = (0, 7, 15, 23)

    @pytest.mark.parametrize("seed", _WINDOW_SEEDS[0:8:2])
    def test_the_range_contains_the_lp_extremes_when_there_is_no_mean_error_block(
        self, tmp_path, seed
    ):
        fixture, params = _window_instance(seed)
        fixture.pop("mean_uncertainty", None)
        node = WindowedSolve("windowed", params)
        node.run(_ctx(tmp_path), fixture)
        _, model, _ = node.captured
        account = fixture["account"]
        for o in self._PROBED:
            top = _extreme_of_relaxed_lp(fixture, o, -1)
            bottom = _extreme_of_relaxed_lp(fixture, o, +1)
            assert model.W[o].ub >= min(top, account["wealth_hi"]) - 1e-7
            assert model.W[o].lb <= max(bottom, account["wealth_lo"]) + 1e-7
            # not vacuous: the range is a small fraction of the envelope
            assert model.W[o].ub - model.W[o].lb < 0.5 * (account["wealth_hi"] - account["wealth_lo"])

    @pytest.mark.parametrize("seed", _WINDOW_SEEDS[1:8:2])
    def test_the_range_contains_the_lp_maximum_and_the_vertices_with_a_mean_error_block(
        self, tmp_path, seed
    ):
        import numpy as np
        from pyomo.environ import Objective, SolverFactory, maximize, value

        fixture, params = _window_instance(seed)
        assert "mean_uncertainty" in fixture
        node = WindowedSolve("windowed", params)
        node.run(_ctx(tmp_path), fixture)
        _, model, _ = node.captured
        account = fixture["account"]
        rng = np.random.default_rng(seed)
        for o in self._PROBED[:2]:
            # not vacuous: the range is a small fraction of the envelope
            assert model.W[o].ub - model.W[o].lb < 0.5 * (account["wealth_hi"] - account["wealth_lo"])
            assert model.W[o].ub >= min(_extreme_of_relaxed_lp(fixture, o, -1),
                                        account["wealth_hi"]) - 1e-7
            # The lower edge is an argument about the protection-minimal point: probe the
            # vertices of the decision polytope with random objectives and evaluate the
            # exact wealth there (nominal minus the minimal protection).
            relaxed = _relaxed_lp(fixture, o)
            variables = list(relaxed.b.values()) + list(relaxed.s.values()) + list(relaxed.e.values())
            solver = SolverFactory(DEFAULT_SOLVER)
            for _ in range(6):
                direction = rng.normal(size=len(variables))
                relaxed.probe = Objective(
                    expr=sum(float(c) * v for c, v in zip(direction, variables)), sense=maximize)
                solver.solve(relaxed)
                wealth = value(relaxed.nominal) - _protection_of(fixture, relaxed)
                relaxed.del_component(relaxed.probe)
                assert wealth >= account["wealth_lo"]
                assert model.W[o].lb <= wealth + 1e-7
                assert wealth <= model.W[o].ub + 1e-7


def _prepared_of(node, fixture):
    """The doorway's own ``prepared`` mapping for ``fixture`` (what a cache hit refreshes from)."""
    names, rows, account = node.instruments(fixture)
    node._scn = {"names": list(names), "rows": rows, "account": account}
    try:
        return node._prepare_model(fixture, node.params)
    finally:
        node._scn = None


def _assert_full_envelope(window, prepared):
    import numpy as np

    assert window.windowed is False
    assert np.all(window.lower == prepared["w_lo"]) and np.all(window.upper == prepared["w_hi"])
    assert window.live.shape == (len(prepared["weights"]), prepared["n_tangents"])
    assert bool(window.live.all())


class TestTangentWindowFallbacks:
    """Any doubt gives the full envelope and every tangent: a cut is never a guess."""

    @staticmethod
    def _case(seed=_WINDOW_SEEDS[3], robust=False):
        fixture, params = _window_instance(seed)
        if not robust:
            fixture.pop("mean_uncertainty", None)
        node = WindowedSolve("windowed", params)
        return node, fixture, _prepared_of(node, fixture)

    def test_a_healthy_instance_is_windowed(self):
        import numpy as np

        node, _, prepared = self._case()
        window = node._tangent_window(prepared)
        assert window.windowed is True
        assert np.all(window.lower >= prepared["w_lo"]) and np.all(window.upper <= prepared["w_hi"])
        assert np.all(window.lower < window.upper)
        assert 0 < int(window.live.sum()) < window.live.size
        assert bool(window.live.any(axis=1).all())  # every scenario keeps a tangent

    @pytest.mark.parametrize("field", ["price", "cost_buy", "cost_sell", "x_max", "exit_cost_per_share"])
    def test_a_non_finite_row_number_falls_back(self, field):
        node, _, prepared = self._case()
        prepared["rows"] = {name: dict(row) for name, row in prepared["rows"].items()}
        prepared["rows"][prepared["names"][1]][field] = float("nan")
        _assert_full_envelope(node._tangent_window(prepared), prepared)

    @pytest.mark.parametrize("field, value", [("cost_buy", -0.01), ("cost_sell", -0.01), ("price", 0.0)])
    def test_a_negative_cost_or_a_non_positive_price_falls_back(self, field, value):
        # a rebate can make the book worth MORE than it started: the bound's premise is gone
        node, _, prepared = self._case()
        prepared["rows"] = {name: dict(row) for name, row in prepared["rows"].items()}
        prepared["rows"][prepared["names"][0]][field] = value
        _assert_full_envelope(node._tangent_window(prepared), prepared)

    def test_a_negative_reserve_or_sale_credit_is_not_a_doubt_the_range_stays_valid(self):
        # the range never needed cash >= 0: a margin account only widens it
        node, fixture, prepared = self._case()
        trial = dict(prepared, cash_reserve=-0.3 * prepared["cash0"], sale_credit=-0.5)
        window = node._tangent_window(trial)
        assert window.windowed is True
        account = dict(fixture["account"], cash_reserve=trial["cash_reserve"],
                       sale_credit=trial["sale_credit"])
        margin = dict(fixture, account=account)
        for o in (0, 11, 23):
            top = _extreme_of_relaxed_lp(margin, o, -1)
            bottom = _extreme_of_relaxed_lp(margin, o, +1)
            assert window.upper[o] >= min(top, prepared["w_hi"]) - 1e-7
            assert window.lower[o] <= max(bottom, prepared["w_lo"]) + 1e-7

    def test_an_envelope_the_reachable_range_cannot_meet_falls_back(self):
        # inverted after the intersection: reachable wealth is entirely below wealth_lo
        node, _, prepared = self._case()
        prepared["w_lo"], prepared["w_hi"] = 50.0 * prepared["w0_mark"], 60.0 * prepared["w0_mark"]
        _assert_full_envelope(node._tangent_window(prepared), prepared)

    def test_tangents_that_are_not_strictly_concave_fall_back(self):
        node, _, prepared = self._case()
        flat = dict(prepared, tangent_slope=[prepared["tangent_slope"][0]] * prepared["n_tangents"])
        _assert_full_envelope(node._tangent_window(flat), flat)
        shuffled = dict(prepared, tangent_slope=list(reversed(prepared["tangent_slope"])))
        _assert_full_envelope(node._tangent_window(shuffled), shuffled)
        broken = dict(prepared, tangent_intercept=[float("nan")] * prepared["n_tangents"])
        _assert_full_envelope(node._tangent_window(broken), broken)

    def test_the_reference_arm_never_windows(self):
        _, params = _window_instance(_WINDOW_SEEDS[3])
        fixture, _ = _window_instance(_WINDOW_SEEDS[3])
        node = FullEnvelopeSolve("full", params)
        prepared = _prepared_of(node, fixture)
        _assert_full_envelope(node._tangent_window(prepared), prepared)

    def test_a_subclass_that_has_not_opted_in_keeps_the_envelope_floor_under_a_mean_error_block(self):
        import numpy as np

        opted_in, fixture, prepared = self._case(seed=_WINDOW_SEEDS[1], robust=True)
        assert prepared["mean_uncertainty"] is not None
        default = RobustTwoNameSolve("default", opted_in.params)
        assert default._WINDOW_PAST_PROTECTION is False
        floor = default._tangent_window(prepared)
        assert floor.windowed and np.all(floor.lower == prepared["w_lo"])
        assert np.all(floor.upper < prepared["w_hi"])  # the upper edge is still cut
        past = opted_in._tangent_window(prepared)
        assert np.all(past.lower > prepared["w_lo"]) and np.all(past.lower <= past.upper)
        assert np.all(past.upper == floor.upper)  # protection only ever lowers wealth

    def test_the_kept_tangents_are_every_line_that_is_the_minimum_somewhere_in_the_window(self):
        import numpy as np

        for seed in _WINDOW_SEEDS[:6]:
            node, _, prepared = self._case(seed=seed)
            window = node._tangent_window(prepared)
            icpt = np.asarray(prepared["tangent_intercept"])
            slope = np.asarray(prepared["tangent_slope"])
            for o in range(window.live.shape[0]):
                grid = np.linspace(window.lower[o], window.upper[o], 401)
                argmin = np.argmin(icpt[None, :] + slope[None, :] * grid[:, None], axis=1)
                assert set(np.unique(argmin)) <= set(np.flatnonzero(window.live[o]))


def _dense_matrix(solver):
    """The constraint matrix HiGHS holds as a dense array, whatever its storage orientation."""
    import numpy as np

    lp = solver._solver_model.getLp()
    matrix = lp.a_matrix_
    dense = np.zeros((lp.num_row_, lp.num_col_))
    start, index, value = (np.asarray(a) for a in (matrix.start_, matrix.index_, matrix.value_))
    by_column = "col" in str(matrix.format_).lower()
    for major in range(len(start) - 1):
        for at in range(start[major], start[major + 1]):
            row, col = (index[at], major) if by_column else (major, index[at])
            dense[row, col] = value[at]
    return dense


class _DenseLpSpy(_LpSpy):
    """Mixin: also record the LP's dense matrix at each solve (a cold and a hit store it differently)."""

    dense = None

    def _resolve_solver(self):
        solver = super()._resolve_solver()
        recorded = solver._solve

        def spy(timer):
            if self.dense is None:
                self.dense = []
            self.dense.append(_dense_matrix(solver))
            return recorded(timer)

        solver._solve = spy
        return solver


class WindowedReusable(_DenseLpSpy, CompiledReusable):
    """The persistent opt-in with the compiled update, past-protection windows on."""

    _WINDOW_PAST_PROTECTION = True

    def build_model(self, inputs, params):
        self.builds = getattr(self, "builds", 0) + 1
        return super().build_model(inputs, params)


def _tangent_rows(node):
    """HiGHS row indices of the persistent model's tangent rows, in ``(o, j)`` order."""
    entry = _only_entry(node)
    rows = entry["solver"]._pyomo_con_to_solver_con_map
    return [rows[con] for con in entry["model"].tangent.values()]


def _live_pattern(node, lp):
    import numpy as np

    return np.isfinite(lp["row_upper_"][_tangent_rows(node)])


class TestTangentWindowPersistentPath:
    """A cache hit re-windows the SAME model: same shape, same compiled update, same LP as cold."""

    def test_hits_stay_hits_and_the_compiled_update_engages(self, tmp_path):
        node, outputs, records = _run_minutes(WindowedReusable, tmp_path)
        assert node.builds == 1 and len(node._persistent_cache) == 1
        updater = _only_entry(node).get("updater")
        assert updater is not None and not updater.retired
        assert updater.n_fallback == 0 and updater.n_compiled > 100
        assert _only_entry(node)["solver"].update_config.update_params is False
        assert all(record["termination"] == "optimal" for record in records)

    def test_the_lp_after_every_hit_equals_a_cold_build_bit_for_bit(self, tmp_path):
        import numpy as np

        minutes = [TestScenarioUtilityPersistentReuse._first(), *_persistent_minutes()]
        hot, _, _ = _run_minutes(WindowedReusable, tmp_path, minutes=minutes[1:])
        patterns = [_live_pattern(hot, lp) for lp in hot.lps]
        # not vacuous: rows are inert, W is narrowed, and the live set moves between hits
        assert all(0 < pattern.sum() < pattern.size for pattern in patterns)
        assert any(not np.array_equal(a, b) for a, b in zip(patterns, patterns[1:]))
        assert len({lp["col_upper_"].tobytes() for lp in hot.lps}) > 1
        for minute, (fixture, lp) in enumerate(zip(minutes, hot.lps)):
            cold = WindowedReusable("cold", {**SU_PARAMS, "cardinality": None, "min_ticket": 0.0})
            cold.run(_ctx(tmp_path), fixture)
            # the matrix is compared as a dense array: HiGHS stores a hit's by column, a cold build's by row
            matrix = ("a_matrix_.start_", "a_matrix_.index_", "a_matrix_.value_")
            _assert_same_lp(
                {k: v for k, v in lp.items() if k not in matrix},
                {k: v for k, v in cold.lps[0].items() if k not in matrix},
                minute,
            )
            assert np.array_equal(hot.dense[minute], cold.dense[0]), minute

    def test_the_hit_and_appsis_own_update_hold_the_same_lp(self, tmp_path):
        class StockWindowed(WindowedReusable):
            _PERSISTENT_COMPILED_UPDATE = False

        fast, fast_out, fast_rec = _run_minutes(WindowedReusable, tmp_path)
        stock, stock_out, stock_rec = _run_minutes(StockWindowed, tmp_path)
        assert len(fast.lps) == len(stock.lps) == 7
        for minute, (a, b) in enumerate(zip(fast.lps, stock.lps)):
            _assert_same_lp(a, b, minute)
        assert fast_out == stock_out and fast_rec == stock_rec

    def test_a_hit_solves_to_the_same_optimum_as_the_full_envelope_reference(self, tmp_path):
        class FullReusable(WindowedReusable):
            _TANGENT_WINDOW = False

        windowed, w_out, _ = _run_minutes(WindowedReusable, tmp_path)
        full, f_out, _ = _run_minutes(FullReusable, tmp_path)
        for a, b in zip(w_out, f_out):
            assert a["metrics"]["objective"] == pytest.approx(b["metrics"]["objective"], abs=1e-6)
            assert a["target"] == b["target"]


def test_wasserstein_dual_embeds_the_existing_primal():
    import dskit.pipeline.libs.pyomo as pack
    assert hasattr(pack, "WassersteinDual"), "missing reusable W1 dual embedding"
    from pyomo.environ import ConcreteModel, Objective, SolverFactory, value
    from dskit.pipeline.libs.predictive_cdf import DiscreteCDFGrid
    grid, masses, loss = [80., 95., 110., 130.], [.15, .35, .4, .1], [7., 2., 0., 9.]
    primal = DiscreteCDFGrid(grid, [.15, .5, .9, 1.])
    for radius in (0., .001, .03, 1.):
        model = ConcreteModel()
        dual = pack.WassersteinDual(grid, masses, radius, 100.)
        block = dual.attach(model, loss)
        model.objective = Objective(expr=block.cost)
        SolverFactory("appsi_highs").solve(model)
        assert value(block.cost) == pytest.approx(
            primal.worst_expected_loss(loss, radius, 100.), abs=1e-8)


@pytest.mark.parametrize("radius,scale", [(True,100), (-.1,100), (float("inf"),100),
                                         (0,0), (0,True), (0,float("nan"))])
def test_wasserstein_dual_invalid_budget_or_scale(radius, scale):
    from dskit.pipeline.libs.pyomo import WassersteinDual
    with pytest.raises(ValueError):
        WassersteinDual([1.,2.], [.5,.5], radius, scale)


def test_wasserstein_dual_bands_and_invalid_loss():
    from dskit.pipeline.libs.pyomo import WassersteinDual
    from pyomo.environ import ConcreteModel, Objective, SolverFactory, value
    dual = WassersteinDual([1.,2.,4.], [.2,.5,.3], .3, 2.,
                           q_lo=[.2,.7,1.],q_hi=[.2,.7,1.])
    model = ConcreteModel()
    block = dual.attach(model,[8.,2.,9.])
    model.objective = Objective(expr=block.cost)
    SolverFactory("appsi_highs").solve(model)
    assert value(block.cost) == pytest.approx(5.3, abs=1e-8)
    with pytest.raises(ValueError, match="losses"):
        dual.attach(ConcreteModel(), [float("nan"),0.,0.])
    with pytest.raises(ValueError, match="name"):
        dual.attach(model, [0.,0.,0.])


def test_wasserstein_dual_refuses_nonfinite_or_foreign_expressions():
    from dskit.pipeline.libs.pyomo import WassersteinDual
    from pyomo.environ import ConcreteModel, Var
    dual = WassersteinDual([1.,2.],[.5,.5],.1,1.)
    model, foreign = ConcreteModel(), ConcreteModel()
    model.x, foreign.x = Var(), Var()
    for loss in (float("inf")*model.x, float("nan")*model.x, foreign.x, model.x**2):
        with pytest.raises(ValueError):
            dual.attach(model, [loss,0.])
    assert not hasattr(model, "wasserstein")



@pytest.mark.parametrize("radius", [0., .05, .3])
def test_transport_portfolio_joint_integer_oracle(radius):
    """Joint integer sizing matches an independent transport LP enumeration."""
    import itertools
    import numpy as np
    from scipy.optimize import linprog
    from dskit.pipeline.libs import pyomo as pack

    assert hasattr(pack, "TransportPortfolioSolve"), "missing shared joint transport selector"
    groups = [
        {"id": "a", "grid": [0., 1., 2.], "masses": [.2, .6, .2],
         "radius": radius, "scale": 1., "credit": [3., -4.],
         "losses": [[10., 0.], [0., 0.], [0., -8.]],
         "capacity": [3, 3], "exclusive": [],
         "reserve_rows": [[7., 4.], [-3., 4.], [-3., -4.]],
         "linear_rows": []},
        {"id": "b", "grid": [0., 1., 2.], "masses": [.2, .6, .2],
         "radius": radius, "scale": 1., "credit": [2.],
         "losses": [[0.], [0.], [5.]], "capacity": [3],
         "exclusive": [], "reserve_rows": [[-2.], [3.]], "linear_rows": []}]
    caps = [{"groups": ["a", "b"], "upper": 12.}, {"groups": ["a"], "upper": 9.}]
    def worst(loss):
        cost = np.abs(np.arange(3)[:, None]-np.arange(3)[None, :]).reshape(-1)
        equality = np.zeros((3, 9))
        for i in range(3):
            equality[i, i*3:i*3+3] = 1.
        result = linprog(-np.tile(loss, 3), A_ub=[cost], b_ub=[radius],
                         A_eq=equality, b_eq=[.2, .6, .2], bounds=(0, None), method="highs")
        assert result.success
        return -result.fun
    possible = []
    for x in itertools.product(range(4), repeat=3):
        reserves, value = [], 0.
        for g, q in zip(groups, (x[:2], x[2:])):
            reserves.append(max(0., *np.asarray(g["reserve_rows"]) @ q))
            value += np.asarray(g["credit"]) @ q-worst(np.asarray(g["losses"]) @ q)
        if sum(reserves) <= 12.+1e-8 and reserves[0] <= 9.+1e-8:
            possible.append((float(value), sum(x), x))
    best = max(v[0] for v in possible)
    node = pack.TransportPortfolioSolve("joint", {
        "absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
        "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1}})
    result = node.run(None, {"groups": groups, "caps": caps})["selection"]
    assert result["value"] == pytest.approx(best, abs=2e-6)
    assert tuple(q for group in result["quantities"] for q in group) in [v[2] for v in possible]
    assert result["value"] <= result["bound"]+1e-5



def test_transport_portfolio_arbitrary_count_exclusion_and_cash():
    """No strategy or four-leg limit; cash wins zero and losing objectives."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = {"absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
                    "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1}}
    group = {"id": "g", "grid": [0., 1.], "masses": [.5, .5], "radius": .1, "scale": 1.,
             "credit": [1.]*6, "losses": [[0.]*6]*2, "capacity": [2]*6,
             "exclusive": [], "reserve_rows": [[1.]*6], "linear_rows": []}
    inputs = {"groups": [group], "caps": [{"groups": ["g"], "upper": 100.}]}
    result = TransportPortfolioSolve("all", params).run(None, inputs)["selection"]
    assert result["quantities"] == [[2]*6]
    group["exclusive"] = [[0, 1]]
    result = TransportPortfolioSolve("exclusive", params).run(None, inputs)["selection"]
    assert result["value"] == pytest.approx(10.)
    assert not (result["quantities"][0][0] and result["quantities"][0][1])
    for credit in [0., -1.]:
        group["credit"] = [credit]*6
        result = TransportPortfolioSolve("cash", params).run(None, inputs)["selection"]
        assert result["value"] == 0. and sum(result["quantities"][0]) == 0


def _roundtrip_portfolio(radius=0.):
    """A cost-bearing opposite pair plus an independent finite action."""
    import numpy as np
    credit = [1., -1.1, 1.5]
    losses = [[0., 0., 2.], [1., -1., 0.], [2., -2., 0.]]
    group = {"id": "g", "grid": [0., 1., 2.], "masses": [.2, .3, .5],
             "radius": radius, "scale": 1., "credit": credit, "losses": losses,
             "capacity": [2, 2, 2], "exclusive": [[0, 1]],
             "reserve_rows": (np.asarray(losses)-credit).tolist()+[[-v for v in credit]],
             "linear_rows": []}
    return {"groups": [group], "caps": [{"groups": ["g"], "upper": 3.}]}


def _roundtrip_selector():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    return TransportPortfolioSolve("opposite", {
        "absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
        "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1}})


@pytest.mark.parametrize("radius", [0., .08])
def test_transport_portfolio_dominated_pair_matches_exhaustive_oracle(radius):
    import itertools
    import numpy as np
    from scipy.optimize import linprog

    inputs = _roundtrip_portfolio(radius)
    g = inputs["groups"][0]
    node = _roundtrip_selector()
    model = node.build_model(inputs, node.params)
    assert len(model.side) == 0, "provably costly opposite pair still introduces a binary"
    equality = np.zeros((3, 9))
    for i in range(3):
        equality[i, 3*i:3*i+3] = 1.
    distance = np.abs(np.arange(3)[:, None]-np.arange(3)[None, :]).ravel()
    possible = []
    for q in itertools.product(range(3), repeat=3):
        if q[0] and q[1]:
            continue
        reserve = max(0., *np.asarray(g["reserve_rows"]) @ q)
        if reserve > 3.:
            continue
        loss = np.asarray(g["losses"]) @ q
        lp = linprog(-np.tile(loss, 3), A_ub=[distance], b_ub=[radius],
                     A_eq=equality, b_eq=g["masses"], bounds=(0, None), method="highs")
        assert lp.success
        possible.append((np.dot(g["credit"], q)+lp.fun, sum(q)))
    best = max(p[0] for p in possible)
    result = node.run(None, inputs)["selection"]
    assert result["value"] == pytest.approx(best, abs=2e-6)
    assert result["value"] <= result["bound"]+1e-5
    assert result["canonicalization"]["primary"]["removed_contracts"] >= 0
    assert len(result["certificates"]) == 1


@pytest.mark.parametrize("condition", ["loss", "tiny_loss", "credit", "zero_credit",
                                        "reserve", "linear"])
def test_transport_portfolio_dominance_proof_refuses_each_failed_condition(condition):
    inputs = _roundtrip_portfolio()
    g = inputs["groups"][0]
    if condition in ("loss", "tiny_loss"):
        g["losses"][1][1] -= 1. if condition == "loss" else 1e-13
    elif condition in ("credit", "zero_credit"):
        g["credit"][1] = -.9 if condition == "credit" else -1.
    elif condition == "reserve":
        g["reserve_rows"].append([-1., -1., 0.])
    else:
        g["linear_rows"] = [{"coefficients": [-1., -1., 1.], "upper": 0.}]
    node = _roundtrip_selector()
    assert len(node.build_model(inputs, node.params).side) == 1


def test_transport_portfolio_unsafe_upper_row_preserves_exclusion():
    inputs = _roundtrip_portfolio()
    g = inputs["groups"][0]
    g.update(credit=[-1., -1., 10.], losses=[[0., 0., 0.]]*3,
             capacity=[1, 1, 2], reserve_rows=[[0., 0., 0.]],
             linear_rows=[{"coefficients": [-1., -1., 1.], "upper": 0.}])
    node = _roundtrip_selector()
    assert len(node.build_model(inputs, node.params).side) == 1
    result = node.run(None, inputs)["selection"]
    assert result["value"] == pytest.approx(9.)
    assert not (result["quantities"][0][0] and result["quantities"][0][1])


def test_transport_portfolio_canonicalizes_overlapping_pairs_and_model_value():
    import copy
    from pyomo.environ import value

    inputs = _roundtrip_portfolio()
    g = inputs["groups"][0]
    g.update(credit=[1., -1.1, 1.], losses=[[0., 0., 0.], [1., -1., 1.], [2., -2., 2.]],
             capacity=[3, 3, 3], exclusive=[[0, 1], [1, 2], [1, 0]],
             reserve_rows=[[1., 1., 1.]], linear_rows=[])
    inputs["caps"][0]["upper"] = 100.
    original = copy.deepcopy(inputs)
    node = _roundtrip_selector()
    model = node.build_model(inputs, node.params)
    assert len(model.side) == 0
    for j, q in enumerate([2, 1, 3]):
        model.x[0, j].set_value(q)
    raw_value = value(model.profit)
    result = node._incumbent(model)
    assert result["quantities"] == [[1, 0, 3]]
    assert [value(model.x[0, j]) for j in range(3)] == [1, 0, 3]
    assert result["value"] == pytest.approx(value(model.profit))
    assert result["canonicalization"]["removed_contracts"] == 2
    assert result["canonicalization"]["profit_gain"] == pytest.approx(.1)
    assert result["value"]-raw_value == pytest.approx(.1)
    assert result["canonicalization"]["pairs"] == [
        {"group": "g", "pair": [0, 1], "matched_quantity": 1}]
    assert inputs == original


@pytest.mark.parametrize("loss", [[3., -1., 2., 12.], [9., 2., -4., 0.], [-4.]*4])
@pytest.mark.parametrize("radius", [0., .001, .3, 4.])
def test_wasserstein_sparse_matches_legacy_and_independent_transport(loss, radius):
    import inspect
    import numpy as np
    from scipy.optimize import linprog
    from pyomo.environ import ConcreteModel, Constraint, Objective, SolverFactory, Var, value
    from dskit.pipeline.libs.pyomo import WassersteinDual

    assert "sparse" in inspect.signature(WassersteinDual.attach).parameters, "missing sparse dual path"
    grid, masses, scale = [0., .5, 2., 7.], [.4, 0., .6, 0.], 2.
    n = len(grid)
    equality = np.zeros((n, n*n))
    for i in range(n):
        equality[i, i*n:i*n+n] = 1.
    distance = np.abs(np.asarray(grid)[:, None]-np.asarray(grid)[None, :]).ravel()/scale
    oracle = linprog(-np.tile(loss, n), A_ub=[distance], b_ub=[radius],
                     A_eq=equality, b_eq=masses, bounds=(0, None), method="highs")
    assert oracle.success
    for sparse in (False, True):
        model = ConcreteModel()
        block = WassersteinDual(grid, masses, radius, scale).attach(model, loss, sparse=sparse)
        model.objective = Objective(expr=block.cost)
        solver = SolverFactory("appsi_highs")
        solver.options["threads"] = 1
        solver.solve(model)
        assert value(block.cost) == pytest.approx(-oracle.fun, abs=1e-8)
        if sparse:
            assert len(list(block.component_data_objects(Var))) == n+1
            assert len(list(block.component_data_objects(Constraint))) == 3*n-2
            assert all(v.lb is None and v.ub is None for v in block.potential.values())
        else:
            assert hasattr(block, "alpha") and hasattr(block, "beta")
            assert not hasattr(block, "potential")


def test_wasserstein_sparse_refusals_leave_no_partial_block():
    import inspect
    from pyomo.environ import ConcreteModel, Var
    from dskit.pipeline.libs.pyomo import WassersteinDual

    assert "sparse" in inspect.signature(WassersteinDual.attach).parameters, "missing sparse dual path"
    dual = WassersteinDual([1., 3.], [1., 0.], .25, 2.)
    for flag in (1, 0, None, "true"):
        model = ConcreteModel()
        with pytest.raises(ValueError, match="sparse"):
            dual.attach(model, [0., 10.], sparse=flag)
        assert not hasattr(model, "wasserstein")
    banded = WassersteinDual([1., 3.], [1., 0.], .25, 2.,
                             q_lo=[1., 1.], q_hi=[1., 1.])
    model = ConcreteModel()
    with pytest.raises(ValueError, match="bands"):
        banded.attach(model, [0., 10.], sparse=True)
    assert not hasattr(model, "wasserstein")
    model, foreign = ConcreteModel(), ConcreteModel()
    model.x, foreign.x = Var(), Var()
    for loss in (float("inf")*model.x, float("nan")*model.x, foreign.x, model.x**2):
        with pytest.raises(ValueError):
            dual.attach(model, [loss, 0.], sparse=True)
        assert not hasattr(model, "wasserstein")
    with pytest.raises(ValueError):
        dual.attach(model, [0.], sparse=True)
    assert not hasattr(model, "wasserstein")


def test_transport_portfolio_requests_sparse_only_for_positive_radius():
    from pyomo.environ import ConcreteModel
    from dskit.pipeline.libs.pyomo import WassersteinDual

    positive = _roundtrip_selector().build_model(_roundtrip_portfolio(.08), _roundtrip_selector().params)
    assert hasattr(positive.transport_0, "potential"), "portfolio still uses cumulative dual"
    nominal = _roundtrip_selector().build_model(_roundtrip_portfolio(0.), _roundtrip_selector().params)
    assert not hasattr(nominal, "transport_0")
    legacy = WassersteinDual([0., 2.], [.5, .5], .1, 1.).attach(ConcreteModel(), [-1., 2.])
    assert hasattr(legacy, "alpha") and not hasattr(legacy, "potential")


@pytest.mark.parametrize("radius", [0., .08])
def test_transport_portfolio_cash_start_and_single_solve(monkeypatch, radius):
    """Cash is a feasible warm start and profit needs only one solver call."""
    from pyomo.environ import Constraint, Var, value
    node = _roundtrip_selector()
    inputs = _roundtrip_portfolio(radius)
    # Retain an exclusion binary and add a second group with its own reserve.
    import copy
    other = copy.deepcopy(inputs["groups"][0])
    other["id"] = "other"
    other["credit"][1] = -other["credit"][0]
    inputs["groups"].append(other)
    inputs["caps"].append({"groups": ["other"], "upper": 3.})
    model = node.build_model(inputs, node.params)
    assert all(v.value == 0 for v in model.component_data_objects(Var))
    for row in model.component_data_objects(Constraint, active=True):
        observed = value(row.body)
        assert not row.has_lb() or observed >= value(row.lower)
        assert not row.has_ub() or observed <= value(row.upper)
    original = node._resolve_solver
    calls, primary = [], {}
    def resolve():
        solver = original()
        actual_solve = solver.solve
        def solve(model, **kwargs):
            assert kwargs == {"warmstart": True}
            current = {v.name: v.value for v in model.component_data_objects(Var)}
            secondary = hasattr(model, "primary_floor")
            calls.append(secondary)
            if secondary:
                assert current == primary
                assert sum(value(v) for v in model.x.values()) > 0
            else:
                assert all(v == 0 for v in current.values())
            result = actual_solve(model, **kwargs)
            if not secondary:
                primary.update({v.name: v.value for v in model.component_data_objects(Var)})
            return result
        monkeypatch.setattr(solver, "solve", solve)
        return solver
    monkeypatch.setattr(node, "_resolve_solver", resolve)
    got = node.run(None, inputs)["selection"]
    assert calls == [False]
    assert len(got["certificates"]) == 1
    assert got["value"] > 0


@pytest.mark.parametrize("capable", [None, False, True])
def test_transport_portfolio_warm_start_backend_capability(capable):
    """Unsupported backends keep the old call; backend failures still propagate."""
    node = _roundtrip_selector()
    calls = []
    class Backend:
        def solve(self, model, **kwargs):
            calls.append((model, kwargs))
            return "result"
    solver = Backend()
    if capable is not None:
        solver.warm_start_capable = lambda: capable
    marker = object()
    assert node._solve(solver, marker) == "result"
    assert calls == [(marker, {"warmstart": True} if capable else {})]
    def fail(model, **kwargs):
        raise RuntimeError("backend failure")
    solver.solve = fail
    with pytest.raises(RuntimeError, match="backend failure"):
        node._solve(solver, marker)


def _profit_certificate_case(credit=5., bound_gap=0.):
    """A loaded one-action incumbent with a separately supplied solver bound."""
    from dskit.pipeline.libs.pyomo import SolveRecord
    from pyomo.environ import value

    node = _roundtrip_selector()
    node.params.update(absolute_gap=1., relative_gap=0., parity_tolerance=.001)
    group = {"id": "g", "grid": [0., 1.], "masses": [.5, .5],
             "radius": 0., "scale": 1., "credit": [credit],
             "losses": [[0.], [0.]], "capacity": [1], "exclusive": [],
             "reserve_rows": [[0.]], "linear_rows": []}
    model = node.build_model({"groups": [group], "caps": [{"groups": ["g"], "upper": 1.}]}, node.params)
    model.x[0, 0].set_value(1)
    objective = value(model.profit)
    node.solve_record = SolveRecord("appsi_highs", "ok", "optimal",
        objective, objective+bound_gap, bound_gap/max(abs(objective), 1e-10),
        .01, 2, 2, ())
    return node, model


@pytest.mark.parametrize("credit", [0., .005, 5., 1000000.])
@pytest.mark.parametrize("gap", [0., .99, 1., 1.0000001, 1.0005, 2.])
def test_transport_portfolio_exact_final_dollar_gap(monkeypatch, credit, gap):
    """Acceptance is in objective dollars and uses the returned portfolio."""
    node, model = _profit_certificate_case(credit, gap)
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    if gap > 1.:
        with pytest.raises(ValueError, match="objective|gap"):
            node.extract(model, None)
    else:
        got = node.extract(model, None)["selection"]
        assert got["value"] == credit
        assert got["quantities"] == [[0 if credit == 0 else 1]]
        assert got["gap"] <= 1.
        assert got["model_value"] == credit
        assert len(got["certificates"]) == 1


@pytest.mark.parametrize("change", [
    {"bound": None}, {"bound": float("nan")}, {"bound": float("inf")},
    {"bound": 4.}, {"objective": None}, {"objective": float("nan")},
    {"objective": 4.}, {"objective": 6.},
    {"status": "error", "termination": "infeasible"},
    {"status": "error", "termination": "optimal"},
    {"status": "ok", "termination": "unknown"},
    {"status": "aborted", "termination": "userInterrupt"},
])
def test_transport_portfolio_rejects_missing_or_contradictory_certificate(monkeypatch, change):
    from dataclasses import replace
    node, model = _profit_certificate_case()
    node.solve_record = replace(node.solve_record, **change)
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    with pytest.raises(ValueError):
        node.extract(model, None)


def test_transport_portfolio_timeout_uses_same_certificate_gate(monkeypatch):
    from dataclasses import replace
    node, model = _profit_certificate_case(bound_gap=.99)
    node.solve_record = replace(node.solve_record, status="aborted", termination="maxTimeLimit")
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    got = node.extract(model, None)["selection"]
    assert got["gap"] == pytest.approx(.99)
    assert got["certificates"][0]["termination"] == "maxTimeLimit"
    node.solve_record = replace(node.solve_record, bound=6.0005)
    with pytest.raises(ValueError):
        node.extract(model, None)


def test_transport_portfolio_profit_tie_retains_primary_quantities(monkeypatch):
    from dskit.pipeline.libs.pyomo import SolveRecord
    node = _roundtrip_selector()
    group = {"id": "g", "grid": [0., 1.], "masses": [.5, .5],
             "radius": 0., "scale": 1., "credit": [1., 2.],
             "losses": [[0., 0.], [0., 0.]], "capacity": [2, 1],
             "exclusive": [], "reserve_rows": [[1., 2.]], "linear_rows": []}
    model = node.build_model({"groups": [group], "caps": [{"groups": ["g"], "upper": 2.}]}, node.params)
    model.x[0, 0].set_value(2)
    model.x[0, 1].set_value(0)
    node.solve_record = SolveRecord("appsi_highs", "ok", "optimal", 2., 2., 0., .01, 3, 2, ())
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    got = node.extract(model, None)["selection"]
    # [0,1] would have equal profit and fewer contracts; that is no longer an objective.
    assert got["quantities"] == [[2, 0]] and got["value"] == 2.


def test_transport_portfolio_cash_final_gap_and_canonicalization_record(monkeypatch):
    from dataclasses import replace
    from dskit.pipeline.libs.pyomo import SolveRecord
    from pyomo.environ import value
    node, model = _profit_certificate_case(credit=-.0005, bound_gap=1.0005)
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    got = node.extract(model, None)["selection"]
    assert got["value"] == 0. and got["gap"] == 1.
    node.solve_record = replace(node.solve_record, bound=1.0001)
    with pytest.raises(ValueError):
        node.extract(model, None)
    node, model = _profit_certificate_case(credit=-1.)
    with pytest.raises(ValueError):
        node.extract(model, None)
    node = _roundtrip_selector()
    inputs = _roundtrip_portfolio()
    model = node.build_model(inputs, node.params)
    for j, q in enumerate([1, 1, 1]):
        model.x[0, j].set_value(q)
    before = value(model.profit)
    node.solve_record = SolveRecord("appsi_highs", "ok", "optimal", before, 1.1, .1, .01, 4, 4, ())
    monkeypatch.setattr(node, "_resolve_solver",
        lambda: (_ for _ in ()).throw(AssertionError("second solve forbidden")))
    got = node.extract(model, None)["selection"]
    assert got["quantities"] == [[0, 0, 1]]
    assert got["canonicalization"]["primary"]["profit_gain"] == pytest.approx(.1)
    assert got["certificates"][0]["objective"] == before
    assert got["value"] == pytest.approx(1.1)


def test_transport_portfolio_removed_tie_policy_refuses():
    node = _roundtrip_selector()
    assert any("tie_tolerance" in p for p in node.validate_params({**node.params, "tie_tolerance": .01}))


@pytest.mark.parametrize("gap,bound_missing,reason", [
    (.99, False, None), (1., False, None), (1.01, False, "gap"),
    (0., True, "missing_bound"),
])
def test_transport_portfolio_timeout_diagnostic_and_recorded_replay(gap, bound_missing, reason):
    import json
    from dataclasses import replace
    node, model = _profit_certificate_case(bound_gap=gap)
    node.params["timeout_policy"] = "return"
    from dskit.pipeline.libs.pyomo import SolveRecord
    c = node.solve_record
    node.solve_record = replace(c, status="aborted", termination="maxTimeLimit",
        **({"bound": None, "gap": None} if bound_missing else
           {"gap": SolveRecord._gap(c.objective, c.bound)}))
    program = {"groups": node._groups, "caps": node._caps}
    selection = node.extract(model, None)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"}
                    for c in selection.pop("certificates")]
    if reason:
        assert selection["timeout"] == reason and "quantities" not in selection
        assert selection["candidate"]["quantities"] == [[1]]
    else:
        assert selection["quantities"] == [[1]] and "timeout" not in selection
    replay = node._recorded(program, *json.loads(json.dumps([selection, certificates])))
    assert replay == {**selection, "certificates": certificates}
    if reason:
        bad = json.loads(json.dumps(selection))
        bad["timeout"] = "no_incumbent"
        with pytest.raises(ValueError):
            node._recorded(program, bad, certificates)
        node.params.pop("timeout_policy")
        with pytest.raises(ValueError):
            node._recorded(program, selection, certificates)


def test_transport_portfolio_timeout_no_incumbent_is_not_warmstart_cash():
    from types import SimpleNamespace
    from pyomo.opt import SolverResults, SolverStatus, TerminationCondition
    node, model = _profit_certificate_case()
    node.params["timeout_policy"] = "return"
    results = SolverResults()
    results.solver.status = SolverStatus.aborted
    results.solver.termination_condition = TerminationCondition.maxTimeLimit
    results.problem.upper_bound = float("inf")
    solver = SimpleNamespace(solve=lambda m, **kw: results, warm_start_capable=lambda: True)
    node._solve(solver, model)
    node.solve_record = node._build_solve_record(solver, model, results, "appsi_highs", .01)
    assert node.solve_record.objective is None and node.solve_record.gap is None
    selection = node.extract(model, results)["selection"]
    assert selection["timeout"] == "no_incumbent" and selection["candidate"] is None
    certs = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    program = {"groups": node._groups, "caps": node._caps}
    assert node._recorded(program, selection, certs)["timeout"] == "no_incumbent"
    for change in ({"objective": 0.}, {"gap": 0.}, {"termination": "optimal"},
                   {"status": "error"}, {"bound": -1.}, {"variables": 99},
                   {"seconds": -1.}, {"solver": "invented"}):
        with pytest.raises(ValueError):
            node._recorded(program, selection, [{**certs[0], **change}])


def _solver_error_case(policy="return", bound=None):
    from types import SimpleNamespace
    from pyomo.opt import SolverResults, SolverStatus, TerminationCondition
    node, model = _profit_certificate_case()
    node.params["timeout_policy"] = policy
    results = SolverResults()
    results.solver.status = SolverStatus.error
    results.solver.termination_condition = TerminationCondition.error
    if bound is not None:
        results.problem.upper_bound = bound
    solver = SimpleNamespace(solve=lambda m, **kw: results, warm_start_capable=lambda: True)
    node._solve(solver, model)
    node.solve_record = node._build_solve_record(solver, model, results, "appsi_highs", .01)
    return node, model, results


def test_transport_portfolio_solver_error_without_incumbent_is_a_named_cash_week():
    node, model, results = _solver_error_case()
    record = node.solve_record
    assert (record.termination, record.objective, record.bound, record.gap) == ("error", None, None, None)
    selection = node.extract(model, results)["selection"]
    assert selection["timeout"] == "solver_error" and selection["candidate"] is None
    certs = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    assert certs[0]["termination"] == "error"
    program = {"groups": node._groups, "caps": node._caps}
    assert node._recorded(program, selection, certs)["timeout"] == "solver_error"
    with pytest.raises(ValueError):   # the envelope must name what the certificate says
        node._recorded(program, {**selection, "timeout": "no_incumbent"}, certs)
    for change in ({"objective": 0.}, {"gap": 0.}, {"bound": 1.}, {"status": "ok"}, {"variables": 99},
                   {"seconds": -1.}, {"solver": "invented"}):
        with pytest.raises(ValueError):
            node._recorded(program, selection, [{**certs[0], **change}])
    node.params.pop("timeout_policy")
    with pytest.raises(ValueError):
        node._recorded(program, selection, certs)


def test_transport_portfolio_solver_error_under_raise_still_raises():
    node, model, results = _solver_error_case(policy="raise")
    with pytest.raises(ValueError):
        node.extract(model, results)


def test_transport_portfolio_solver_error_with_a_bound_is_refused():
    node, model, results = _solver_error_case(bound=5.)
    assert node.solve_record.bound is not None
    with pytest.raises(ValueError):
        node.extract(model, results)


@pytest.mark.parametrize("policy", [None, True, 1, "skip", {}, []])
def test_transport_portfolio_timeout_policy_refuses_unknown_values(policy):
    node = _roundtrip_selector()
    assert node.validate_params({**node.params, "timeout_policy": policy})


def test_transport_portfolio_timeout_return_real_backend_and_error_refusal(monkeypatch):
    node = _roundtrip_selector()
    node.params["timeout_policy"] = "return"
    node.params["solver_options"].update(time_limit=0., presolve="off")
    result = node.run(None, _roundtrip_portfolio())["selection"]
    # Backend may retain its feasible cash start, but cannot invent certification.
    assert "timeout" in result or result["gap"] <= node.params["absolute_gap"]
    node.params["solver_options"]["time_limit"] = 10.
    solved = node.run(None, _roundtrip_portfolio())["selection"]
    strict = _roundtrip_selector()
    strict.params["solver_options"].update(time_limit=10., presolve="off")
    expected = strict.run(None, _roundtrip_portfolio())["selection"]
    assert solved["value"] == pytest.approx(expected["value"]) and "timeout" not in solved
    monkeypatch.setattr(node, "_resolve_solver", lambda: type("Broken", (), {
        "solve": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("backend failure"))})())
    with pytest.raises(RuntimeError, match="backend failure"):
        node.run(None, _roundtrip_portfolio())


def _screen_groups(radius=.1):
    """A live group, a dead group (negative credits) and a strictly zero group."""
    live = {"id": "live", "grid": [0., 1., 2.], "masses": [.2, .6, .2],
            "radius": radius, "scale": 1., "credit": [3., -4.],
            "losses": [[10., 0.], [0., 0.], [0., -8.]], "capacity": [3, 3],
            "exclusive": [], "reserve_rows": [[7., 4.], [-3., 4.], [-3., -4.]],
            "linear_rows": []}
    dead = {"id": "dead", "grid": [0., 1., 2.], "masses": [.2, .6, .2],
            "radius": radius, "scale": 1., "credit": [-1., -2.],
            "losses": [[0., 0.], [0., 0.], [0., 0.]], "capacity": [5, 5],
            "exclusive": [], "reserve_rows": [[1., 1.]], "linear_rows": []}
    zero = {"id": "zero", "grid": [0., 1.], "masses": [.5, .5], "radius": radius,
            "scale": 1., "credit": [0.], "losses": [[0.], [0.]], "capacity": [4],
            "exclusive": [], "reserve_rows": [[1.]], "linear_rows": []}
    caps = [{"groups": ["live", "dead", "zero"], "upper": 12.}, {"groups": ["dead"], "upper": 3.}]
    return [live, dead, zero], caps


def _screen_params(screen):
    return {"absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
            "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1},
            "group_screen": screen}


@pytest.mark.parametrize("radius", [0., .03])
def test_transport_portfolio_group_screen_matches_unscreened_optimum(radius):
    """LP screening drops only groups that cannot add value; the optimum is unchanged."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _screen_groups(radius)
    inputs = {"groups": groups, "caps": caps}
    plain = TransportPortfolioSolve("plain", _screen_params("none")).run(None, inputs)["selection"]
    node = TransportPortfolioSolve("screen", _screen_params("lp"))
    screened = node.run(None, inputs)["selection"]
    assert TransportPortfolioSolve._group_lp_bound(groups[0]) > 0., "the live group must be live"
    assert plain["value"] > 0.
    assert node._active == [0]
    assert screened["value"] == pytest.approx(plain["value"], abs=1e-6)
    assert screened["quantities"] == plain["quantities"]
    assert screened["quantities"][1:] == [[0, 0], [0]]
    assert screened["reserves"][1:] == [0., 0.]
    assert screened["certificates"][0]["variables"] < plain["certificates"][0]["variables"]
    assert screened["certificates"][0]["constraints"] < plain["certificates"][0]["constraints"]
    assert screened["certificates"][0]["termination"] == "optimal"
    # The relaxation is a valid upper bound on every integer book of the group.
    assert TransportPortfolioSolve._group_lp_bound(groups[0]) >= plain["group_values"][0]-1e-6
    assert TransportPortfolioSolve._group_lp_bound(groups[1]) <= 0.
    assert TransportPortfolioSolve._group_lp_bound(groups[2]) == pytest.approx(0.)


def test_transport_portfolio_candidate_screen_matches_model_without_solving(monkeypatch):
    """The public screen reports the exact active identities used by model construction."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _screen_groups()
    inputs = {"groups": groups, "caps": caps}
    node = TransportPortfolioSolve("screen", _screen_params("lp"))

    def forbidden_solve(*args, **kwargs):
        raise AssertionError("candidate_screen must not build or solve the portfolio model")

    monkeypatch.setattr(node, "run", forbidden_solve)
    monkeypatch.setattr(node, "build_model", forbidden_solve)
    screen = node.candidate_screen(inputs)
    assert screen["screen"] == "lp"
    assert screen["parity_tolerance"] == node.params["parity_tolerance"]
    assert screen["active_indices"] == [0]
    assert screen["active_ids"] == ["live"]
    assert [(entry["index"], entry["id"], entry["active"])
            for entry in screen["groups"]] == [
                (0, "live", True), (1, "dead", False), (2, "zero", False)]
    assert [entry["lp_bound"] for entry in screen["groups"]] == pytest.approx(
        [TransportPortfolioSolve._group_lp_bound(group) for group in groups])
    model_owner = TransportPortfolioSolve("model", _screen_params("lp"))
    model_owner.build_model(inputs, model_owner.params)
    assert model_owner._active == screen["active_indices"]


def test_transport_portfolio_candidate_screen_preserves_none_and_fallback():
    """Screen metadata retains the unscreened path and all-dead fallback exactly."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, _ = _screen_groups()
    inputs = {"groups": groups, "caps": [
        {"groups": [group["id"] for group in groups], "upper": 12.}]}
    plain = TransportPortfolioSolve("plain", _screen_params("none")).candidate_screen(inputs)
    assert plain["active_indices"] == [0, 1, 2]
    assert plain["active_ids"] == ["live", "dead", "zero"]
    assert plain["fallback_index"] is None
    assert all(entry["lp_bound"] is None for entry in plain["groups"])

    dead_inputs = {"groups": groups[1:], "caps": [{"groups": ["dead", "zero"], "upper": 12.}]}
    screened = TransportPortfolioSolve("dead", _screen_params("lp")).candidate_screen(dead_inputs)
    bounds = [entry["lp_bound"] for entry in screened["groups"]]
    assert screened["active_indices"] == [max(range(2), key=lambda i: bounds[i])]
    assert screened["fallback_index"] == screened["active_indices"][0]
    assert screened["active_ids"] == [screened["groups"][screened["fallback_index"]]["id"]]


def test_transport_portfolio_group_screen_keeps_one_group_when_none_is_live():
    """An all-dead program still solves to a certified cash selection."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _screen_groups()
    inputs = {"groups": groups[1:], "caps": [{"groups": ["dead", "zero"], "upper": 12.}]}
    node = TransportPortfolioSolve("screen", _screen_params("lp"))
    result = node.run(None, inputs)["selection"]
    assert len(node._active) == 1
    assert result["value"] == 0. and result["quantities"] == [[0, 0], [0]]
    assert result["certificates"][0]["termination"] == "optimal"
    # A wide radius kills every group, including the one that is live at .03.
    groups, caps = _screen_groups(.1)
    assert all(TransportPortfolioSolve._group_lp_bound(g) <= 0. for g in groups)
    node = TransportPortfolioSolve("wide", _screen_params("lp"))
    assert node.run(None, {"groups": groups, "caps": caps})["selection"]["value"] == 0.
    assert len(node._active) == 1


def test_transport_portfolio_group_screen_recorded_replay_refuses_pruned_actions():
    """A saved record replays through the same screen; actions in a pruned group refuse."""
    import copy
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _screen_groups()
    inputs = {"groups": groups, "caps": caps}
    node = TransportPortfolioSolve("screen", _screen_params("lp"))
    result = node.run(None, inputs)["selection"]
    selection = {k: v for k, v in result.items() if k != "certificates"}
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in result["certificates"]]
    replay = TransportPortfolioSolve("replay", _screen_params("lp"))
    assert replay._recorded(inputs, selection, certificates)["value"] == result["value"]
    forged = copy.deepcopy(selection)
    forged["primary_quantities"][1][0] = forged["quantities"][1][0] = 1
    with pytest.raises(ValueError, match="screened-out group"):
        TransportPortfolioSolve("forged", _screen_params("lp"))._recorded(
            inputs, forged, certificates)
    with pytest.raises(ValueError, match="recorded model dimensions differ"):
        TransportPortfolioSolve("other", _screen_params("none"))._recorded(
            inputs, selection, certificates)


@pytest.mark.parametrize("screen", ["LP", "", None, 1, "ilp"])
def test_transport_portfolio_group_screen_refuses_unknown_values(screen):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    assert TransportPortfolioSolve.validate_params({**_screen_params("lp"), "group_screen": screen})


def _joint_groups(radius=0.):
    """Two independent one-item groups whose joint sum a cross-group row can cap."""
    def group(key, credit):
        return {"id": key, "grid": [0., 1.], "masses": [.5, .5], "radius": radius,
                "scale": 1., "credit": [credit], "losses": [[0.], [0.]], "capacity": [4],
                "exclusive": [], "reserve_rows": [[1.]], "linear_rows": []}
    groups = [group("a", 3.), group("b", 2.)]
    caps = [{"groups": ["a", "b"], "upper": 100.}]
    return groups, caps


def _joint_params(screen="none"):
    return {"absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
            "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1},
            "group_screen": screen}


@pytest.mark.parametrize("screen", ["none", "lp"])
def test_transport_portfolio_joint_row_binds_across_groups(screen):
    """One linear row over both groups caps the joint integer optimum."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    free = TransportPortfolioSolve("free", _joint_params(screen)).run(
        None, {"groups": groups, "caps": caps})["selection"]
    assert free["quantities"] == [[4], [4]]
    rows = [{"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}]
    bound = TransportPortfolioSolve("bound", _joint_params(screen)).run(
        None, {"groups": groups, "caps": caps, "joint_rows": rows})["selection"]
    # Exhaustive oracle: maximize 3a + 2b with 2a + b <= 5, a, b in 0..4.
    best = max(((3*a+2*b, a, b) for a in range(5) for b in range(5) if 2*a+b <= 5))
    assert bound["value"] == pytest.approx(best[0])
    assert 2*bound["quantities"][0][0]+bound["quantities"][1][0] <= 5
    assert bound["certificates"][0]["constraints"] == free["certificates"][0]["constraints"]+1


def test_transport_portfolio_joint_row_over_screened_group_is_ignored():
    """A row whose only live term is in a screened-out group costs nothing."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _screen_groups(0.)
    rows = [{"id": "dead-only", "terms": {"dead": [1., 1.]}, "upper": 0.},
            {"id": "mixed", "terms": {"live": [0., 1.], "dead": [5., 5.]}, "upper": 1.}]
    inputs = {"groups": groups, "caps": caps, "joint_rows": rows}
    plain = TransportPortfolioSolve("plain", _joint_params("none")).run(None, inputs)["selection"]
    screened = TransportPortfolioSolve("lp", _joint_params("lp")).run(None, inputs)["selection"]
    assert screened["value"] == pytest.approx(plain["value"], abs=1e-5)
    assert screened["quantities"] == plain["quantities"]
    assert screened["quantities"][0][1] <= 1
    assert screened["certificates"][0]["constraints"] < plain["certificates"][0]["constraints"]


@pytest.mark.parametrize("change", [
    lambda r: r.update(id=""),
    lambda r: r.update(id=3),
    lambda r: r.update(terms={}),
    lambda r: r.update(terms={"c": [1.]}),
    lambda r: r.update(terms={"a": [1., 1.]}),
    lambda r: r.update(terms={"a": [float("nan")]}),
    lambda r: r.update(upper=-1.),
    lambda r: r.update(upper=float("inf")),
    lambda r: r.update(extra=1),
    lambda r: r.pop("upper"),
])
def test_transport_portfolio_joint_row_refuses_invalid(change):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    row = {"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}
    change(row)
    with pytest.raises(ValueError):
        TransportPortfolioSolve("bad", _joint_params()).run(
            None, {"groups": groups, "caps": caps, "joint_rows": [row]})


def test_transport_portfolio_joint_rows_refuse_duplicate_ids_and_wrong_shape():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    row = {"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}
    for rows in ([row, dict(row)], {"sum": row}, [["sum"]]):
        with pytest.raises(ValueError):
            TransportPortfolioSolve("bad", _joint_params()).run(
                None, {"groups": groups, "caps": caps, "joint_rows": rows})


def test_transport_portfolio_joint_row_recorded_replay_refuses_violation():
    """Replay re-audits the saved actions against the joint rows it is given."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    rows = [{"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}]
    inputs = {"groups": groups, "caps": caps, "joint_rows": rows}
    node = TransportPortfolioSolve("joint", _joint_params())
    selection = node.run(None, inputs)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"}
                    for c in selection["certificates"]]
    claimed = {k: v for k, v in selection.items() if k != "certificates"}
    replay = node._recorded(inputs, claimed, certificates)
    assert replay["quantities"] == selection["quantities"]
    tighter = {**inputs, "joint_rows": [{**rows[0], "upper": 4.}]}
    with pytest.raises(ValueError, match="joint row"):
        node._recorded(tighter, claimed, certificates)
    without = {"groups": groups, "caps": caps}
    with pytest.raises(ValueError, match="dimensions"):
        node._recorded(without, claimed, certificates)


def test_transport_portfolio_joint_row_keeps_pair_that_loosens_it():
    """A round-trip pair with a negative joint sum is not a pure cost and stays solvable."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    groups[1].update(credit=[-1., -.5], losses=[[1., -1.], [1., -1.]], capacity=[4, 1],
                     exclusive=[[0, 1]], reserve_rows=[[1., 1.]])
    rows = [{"id": "r", "terms": {"a": [1.], "b": [-1., -1.]}, "upper": 0.}]
    node = TransportPortfolioSolve("pair", _joint_params())
    selection = node.run(None, {"groups": groups, "caps": caps, "joint_rows": rows})["selection"]
    # Oracle: credits 3a - b0 - .5 b1 less b's expected loss b0 - b1, with
    # a <= b0 + b1, b0 b1 exclusive, a <= 4, b0 <= 4, b1 <= 1.
    best = max(3*a-2*b0+.5*b1 for a in range(5) for b0 in range(5) for b1 in range(2)
               if a <= b0+b1 and not (b0 and b1))
    assert selection["value"] == pytest.approx(best)
    assert selection["canonicalization"]["primary"]["removed_contracts"] == 0
    assert (1, 0) not in node._redundant
    plain = TransportPortfolioSolve("plain", _joint_params())
    plain.run(None, {"groups": groups, "caps": caps})
    assert (1, 0) in plain._redundant


def test_transport_portfolio_group_screen_with_joint_rows_restricts_hedges():
    """Documented restriction: the screen drops a hedge group without standalone value."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, caps = _joint_groups()
    groups[1].update(credit=[-1.])
    rows = [{"id": "r", "terms": {"a": [1.], "b": [-10.]}, "upper": 0.}]
    inputs = {"groups": groups, "caps": caps, "joint_rows": rows}
    exact = TransportPortfolioSolve("none", _joint_params("none")).run(None, inputs)["selection"]
    screened = TransportPortfolioSolve("lp", _joint_params("lp")).run(None, inputs)["selection"]
    assert exact["quantities"] == [[4], [1]] and exact["value"] == pytest.approx(11.)
    assert screened["value"] == 0. and screened["quantities"] == [[0], [0]]
    candidate_screen = TransportPortfolioSolve("screen_metadata", _joint_params("lp")).candidate_screen(inputs)
    assert candidate_screen["active_ids"] == ["a"]
    assert candidate_screen["groups"][1]["active"] is False


# ---------------------------------------------------------------------------
# risk_charge: a per-book estimation-risk charge (ADR-0278 amendment)
# ---------------------------------------------------------------------------

_RISK_MASSES = [.5, .3, .2]


def _lottery_spread(price=None, capacity=1, radius=0.):
    """A far call (lottery) and a call spread with the same mean profit, 0.5 each.

    Outcomes 0, 1, 2 have masses .5, .3, .2. The lottery costs 1.5 and pays
    10 in outcome 2; the spread costs .75 and pays 2.5 in outcomes 1 and 2.
    A row allows ``capacity`` contracts in total.
    """
    group = {"id": "g", "grid": [0., 1., 2.], "masses": list(_RISK_MASSES), "radius": radius,
             "scale": 1., "credit": [-1.5, -.75],
             "losses": [[0., 0.], [0., -2.5], [-10., -2.5]],
             "capacity": [capacity, capacity], "exclusive": [],
             "reserve_rows": [[1.5, .75]],
             "linear_rows": [{"coefficients": [1., 1.], "upper": float(capacity)}]}
    if price is not None:
        group["risk_charge"] = {"measure": "mad", "price": price}
    return {"groups": [group], "caps": [{"groups": ["g"], "upper": 100.}]}


def _binary_mad(size, probability):
    """Closed form: the mean absolute deviation of a payoff ``size`` with ``probability``."""
    return 2.*size*probability*(1.-probability)


def _timeless(selection):
    """The selection with each certificate's wall-clock seconds removed."""
    return {**selection, "certificates": [{k: v for k, v in c.items() if k != "seconds"}
                                          for c in selection["certificates"]]}


def _with_risk(inputs, price):
    """A copy of a program with the same risk_charge declared on every group."""
    import copy
    changed = copy.deepcopy(inputs)
    for group in changed["groups"]:
        group["risk_charge"] = {"measure": "mad", "price": price}
    return changed


def _identity_programs():
    groups, caps = _screen_groups(.03)
    joint, joint_caps = _joint_groups()
    yield "screen", _screen_params("lp"), {"groups": groups, "caps": caps}
    yield "plain", _screen_params("none"), {"groups": _screen_groups(0.)[0], "caps": caps}
    yield "roundtrip", _screen_params("none"), _roundtrip_portfolio(.08)
    yield "joint", _joint_params("lp"), {
        "groups": joint, "caps": joint_caps,
        "joint_rows": [{"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}]}
    yield "lottery", _screen_params("none"), _lottery_spread()


@pytest.mark.parametrize("case", [name for name, _, _ in _identity_programs()])
def test_transport_risk_charge_absent_or_zero_is_byte_identical(tmp_path, case):
    """kappa 0 writes the same LP file and returns the same selection as no key."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    _, params, inputs = next(p for p in _identity_programs() if p[0] == case)
    free = _with_risk(inputs, 0.)
    files = []
    for label, program in (("absent", inputs), ("zero", free)):
        node = TransportPortfolioSolve(label, params)
        model = node.build_model(program, params)
        path = tmp_path/f"{label}.lp"
        model.write(str(path), io_options={"symbolic_solver_labels": True})
        files.append(path.read_bytes())
        assert node._charged is False
    assert files[0] == files[1]
    base = TransportPortfolioSolve("absent", params).run(None, inputs)["selection"]
    same = TransportPortfolioSolve("zero", params).run(None, free)["selection"]
    assert "risk_charges" not in base and "risk_charges" not in same
    assert _timeless(same) == _timeless(base)
    for group, zero in zip(inputs["groups"], free["groups"]):
        assert TransportPortfolioSolve._group_lp_bound(zero) == TransportPortfolioSolve._group_lp_bound(group)
    claimed = {k: v for k, v in base.items() if k != "certificates"}
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in base["certificates"]]
    replay = TransportPortfolioSolve("replay", params)._recorded(free, claimed, certificates)
    assert replay["value"] == base["value"]


def test_transport_risk_charge_prefers_the_spread_to_an_equal_mean_lottery():
    """Equal means tie at kappa 0; any kappa > 0 buys the spread, charged in closed form."""
    from dskit.pipeline.libs.pyomo import MeanAbsoluteDeviation, TransportPortfolioSolve

    mad = MeanAbsoluteDeviation(_RISK_MASSES, 1.)
    lottery, spread = _binary_mad(10., .2), _binary_mad(2.5, .5)
    assert (lottery, spread) == (pytest.approx(3.2), pytest.approx(1.25))
    assert mad.deviation([0., 0., -10.]) == pytest.approx(lottery, abs=1e-12)
    assert mad.deviation([0., -2.5, -2.5]) == pytest.approx(spread, abs=1e-12)
    params = _screen_params("none")
    tie = TransportPortfolioSolve("tie", params).run(None, _lottery_spread())["selection"]
    assert tie["value"] == pytest.approx(.5) and sum(tie["quantities"][0]) == 1
    for kappa in (.01, .1, .3):
        chosen = TransportPortfolioSolve("charged", params).run(
            None, _lottery_spread(kappa))["selection"]
        assert chosen["quantities"] == [[0, 1]]
        assert chosen["risk_charges"] == [pytest.approx(kappa*spread, abs=1e-12)]
        assert chosen["group_values"] == [pytest.approx(.5, abs=1e-12)]
        assert chosen["value"] == pytest.approx(.5-kappa*spread, abs=1e-9)
        assert chosen["value"] == pytest.approx(sum(chosen["group_values"])-sum(chosen["risk_charges"]))
    # Above 0.4 even the spread's charge exceeds its mean, so cash wins.
    cash = TransportPortfolioSolve("cash", params).run(None, _lottery_spread(.5))["selection"]
    assert cash["quantities"] == [[0, 0]] and cash["value"] == 0. and cash["risk_charges"] == [0.]


def _epigraph_minimum(charge, losses):
    """Minimize the epigraph cost over its auxiliaries with the loss fixed (scipy)."""
    import numpy as np
    from scipy.optimize import linprog

    parts = charge.relaxation(np.asarray(losses, dtype=float)[:, None])
    ub = np.hstack(parts["ub"])
    eq = np.hstack(parts["eq"])
    result = linprog(np.r_[0., parts["cost"]], A_ub=ub, b_ub=np.zeros(len(ub)),
                     A_eq=eq, b_eq=np.zeros(len(eq)), bounds=[(1., 1.)]+parts["bounds"],
                     method="highs")
    assert result.success
    return result.fun


@pytest.mark.parametrize("seed", range(6))
def test_mean_absolute_deviation_is_homogeneous_and_its_epigraph_is_exact(seed):
    """D(2L) = 2 D(L), D(L + c) = D(L), and both epigraphs reach D exactly."""
    import numpy as np
    from pyomo.environ import ConcreteModel, Objective, SolverFactory, Var, minimize, value
    from dskit.pipeline.libs.pyomo import DeviationCharge, MeanAbsoluteDeviation

    rng = np.random.default_rng(seed)
    masses = rng.dirichlet(np.ones(7))
    masses[seed % 7] = 0.  # a zero-mass outcome adds no row and nothing to D
    masses /= masses.sum()
    losses = rng.normal(0., 50., 7)
    charge = DeviationCharge.from_spec({"measure": "mad", "price": 1.7}, masses)
    assert isinstance(charge, MeanAbsoluteDeviation) and charge.active
    d = charge.deviation(losses)
    assert d > 0.
    assert charge.deviation(2.*losses) == pytest.approx(2.*d, rel=1e-12)
    assert charge.deviation(losses+123.) == pytest.approx(d, rel=1e-9)
    assert charge.deviation(np.full(7, 9.)) == pytest.approx(0., abs=1e-12)
    assert charge.charge(losses) == pytest.approx(1.7*d, rel=1e-12)
    assert _epigraph_minimum(charge, losses) == pytest.approx(1.7*d, rel=1e-9)
    lower, cost, rows = charge.epigraph()
    assert len(lower) == 1+int((masses > 0).sum()) and len(rows) == 1+2*int((masses > 0).sum())
    model = ConcreteModel()
    model.y = Var(bounds=(1., 1.))
    block = charge.attach(model, [float(v)*model.y for v in losses], "risk")
    model.objective = Objective(expr=block.cost, sense=minimize)
    solver = SolverFactory("appsi_highs")
    # One thread, as every transport test: HiGHS fixes its global scheduler at the first solve.
    solver.options["threads"] = 1
    solver.solve(model)
    assert value(block.cost) == pytest.approx(1.7*d, rel=1e-7)


def _call_ladder(price=None):
    """Four long calls with different edges and deviations on a five-point grid."""
    import numpy as np
    grid = np.arange(5.)
    masses = [.1, .2, .4, .2, .1]
    strikes, edges = [.5, 1.5, 2.5, 3.5], [.12, .1, .08, .03]
    payoff = np.maximum(grid[:, None]-np.asarray(strikes)[None, :], 0.)
    premium = np.asarray(masses) @ payoff - np.asarray(edges)
    group = {"id": "ladder", "grid": grid.tolist(), "masses": masses, "radius": 0.,
             "scale": 1., "credit": (-premium).tolist(), "losses": (-payoff).tolist(),
             "capacity": [3]*4, "exclusive": [], "reserve_rows": [premium.tolist()],
             "linear_rows": [{"coefficients": [1.]*4, "upper": 4.}]}
    if price is not None:
        group["risk_charge"] = {"measure": "mad", "price": price}
    return {"groups": [group], "caps": [{"groups": ["ladder"], "upper": 100.}]}


def test_transport_risk_charge_is_homogeneous_and_selected_deviation_falls_with_kappa():
    """Doubling capacity doubles the charged book; a larger kappa never selects more deviation."""
    import numpy as np
    from dskit.pipeline.libs.pyomo import MeanAbsoluteDeviation, TransportPortfolioSolve

    params = _screen_params("none")
    one = TransportPortfolioSolve("one", params).run(None, _lottery_spread(.1))["selection"]
    two = TransportPortfolioSolve("two", params).run(None, _lottery_spread(.1, capacity=2))["selection"]
    assert two["quantities"] == [[2*q for q in one["quantities"][0]]]
    assert two["risk_charges"] == [pytest.approx(2.*one["risk_charges"][0], rel=1e-12)]
    program = _call_ladder()
    group = program["groups"][0]
    mad = MeanAbsoluteDeviation(group["masses"], 1.)
    path = []
    for kappa in (0., .02, .05, .1, .2, .4, 1.):
        chosen = TransportPortfolioSolve("ladder", params).run(None, _call_ladder(kappa))["selection"]
        loss = np.asarray(group["losses"]) @ chosen["quantities"][0]
        path.append(mad.deviation(loss))
        if kappa:
            assert chosen["risk_charges"][0] == pytest.approx(kappa*path[-1], abs=1e-9)
    assert all(b <= a+1e-7 for a, b in zip(path, path[1:])), path
    assert len({round(d, 9) for d in path}) >= 3, path


@pytest.mark.parametrize("radius", [0., .05])
@pytest.mark.parametrize("kappa", [.05, .1, .5, 2.])
def test_transport_risk_charge_lp_screen_still_bounds_every_integer_book(radius, kappa):
    """The charged relaxation bounds the exact charged integer optimum and never exceeds the uncharged one."""
    import numpy as np
    from dskit.pipeline.libs.pyomo import MeanAbsoluteDeviation, TransportPortfolioSolve
    from dskit.pipeline.libs.predictive_cdf import DiscreteCDFGrid

    for program in (_lottery_spread(kappa, capacity=3, radius=radius), _call_ladder(kappa)):
        group = {**program["groups"][0], "radius": radius}
        plain = {k: v for k, v in group.items() if k != "risk_charge"}
        distribution = DiscreteCDFGrid.from_masses(group["grid"], group["masses"])
        mad = MeanAbsoluteDeviation(group["masses"], kappa)
        best = 0.
        ranges = [range(c+1) for c in group["capacity"]]
        for x in np.array(np.meshgrid(*ranges)).reshape(len(ranges), -1).T:
            if any(np.dot(r["coefficients"], x) > r["upper"] for r in group["linear_rows"]):
                continue
            loss = np.asarray(group["losses"]) @ x
            worst = distribution.worst_expected_loss(loss, radius, group["scale"])
            best = max(best, float(np.dot(group["credit"], x)-worst-mad.charge(loss)))
        charged = TransportPortfolioSolve._group_lp_bound(group)
        assert charged >= best-1e-7
        assert charged <= TransportPortfolioSolve._group_lp_bound(plain)+1e-9


def test_transport_risk_charge_screen_drops_a_group_the_charge_kills():
    """A group live without the charge is screened out with it; the optimum is unchanged."""
    import copy
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    live = _screen_groups(0.)[0][0]
    lottery = copy.deepcopy(_lottery_spread(2.)["groups"][0])
    groups = [lottery, live]
    caps = [{"groups": ["g", "live"], "upper": 12.}]
    plain = {k: v for k, v in lottery.items() if k != "risk_charge"}
    assert TransportPortfolioSolve._group_lp_bound(plain) > 1e-5
    assert TransportPortfolioSolve._group_lp_bound(lottery) <= 1e-9
    node = TransportPortfolioSolve("screen", _screen_params("lp"))
    screened = node.run(None, {"groups": groups, "caps": caps})["selection"]
    exact = TransportPortfolioSolve("exact", _screen_params("none")).run(
        None, {"groups": groups, "caps": caps})["selection"]
    assert node._active == [1]
    assert screened["quantities"] == exact["quantities"]
    assert screened["value"] == pytest.approx(exact["value"], abs=1e-6)
    assert screened["risk_charges"] == [0., 0.] == exact["risk_charges"]


def test_transport_risk_charge_replay_reverifies_and_refuses_tampering():
    """Replay rebuilds the charged program; a changed charge, kappa or missing field refuses."""
    import copy
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = _screen_params("none")
    inputs = _lottery_spread(.1)
    result = TransportPortfolioSolve("charged", params).run(None, inputs)["selection"]
    claimed = {k: v for k, v in result.items() if k != "certificates"}
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in result["certificates"]]
    replay = TransportPortfolioSolve("replay", params)._recorded(inputs, claimed, certificates)
    assert replay["risk_charges"] == result["risk_charges"] and replay["value"] == result["value"]

    def refused(selection, program=inputs, match="recorded"):
        with pytest.raises(ValueError, match=match):
            TransportPortfolioSolve("replay", params)._recorded(program, selection, certificates)

    bad = copy.deepcopy(claimed)
    bad["risk_charges"][0] += .01
    refused(bad, match="differs: risk_charges")
    bad = copy.deepcopy(claimed)
    bad["value"] += .01
    refused(bad, match="differs: value")
    refused({k: v for k, v in claimed.items() if k != "risk_charges"}, match="risk charges differ")
    refused(claimed, _lottery_spread(.2), match="invalid recorded primary valuation")
    refused(claimed, _lottery_spread(), match="risk charges differ")
    plain = TransportPortfolioSolve("plain", params).run(None, _lottery_spread())["selection"]
    forged = {**{k: v for k, v in plain.items() if k != "certificates"}, "risk_charges": [0.]}
    with pytest.raises(ValueError, match="risk charges differ"):
        TransportPortfolioSolve("replay", params)._recorded(
            _lottery_spread(), forged,
            [{k: v for k, v in c.items() if k != "binding"} for c in plain["certificates"]])


@pytest.mark.parametrize("spec", [
    {"measure": "mad", "price": -.1},
    {"measure": "mad", "price": float("nan")},
    {"measure": "mad", "price": float("inf")},
    {"measure": "mad", "price": "1"},
    {"measure": "mad", "price": True},
    {"measure": "mad", "price": None},
    {"measure": "cvar", "price": 1.},
    {"measure": "MAD", "price": 1.},
    {"measure": None, "price": 1.},
    {"measure": "mad"},
    {"price": 1.},
    {"measure": "mad", "price": 1., "alpha": .9},
    "mad", None, [],
])
def test_transport_risk_charge_refuses_negative_price_and_unknown_measure(spec):
    from dskit.pipeline.libs.pyomo import DeviationCharge, TransportPortfolioSolve

    with pytest.raises(ValueError, match="risk_charge"):
        DeviationCharge.check_spec(spec)
    inputs = _lottery_spread()
    inputs["groups"][0]["risk_charge"] = spec
    with pytest.raises(ValueError):
        TransportPortfolioSolve("bad", _screen_params("none")).run(None, inputs)
    with pytest.raises(ValueError):
        TransportPortfolioSolve._group_lp_bound(inputs["groups"][0])


def _charged_incumbent(node, inputs, quantities, *, bound_gap=0., timeout=False):
    """Load fixed actions into a radius-0 charged model with exact epigraph auxiliaries."""
    import numpy as np
    from dskit.pipeline.libs.pyomo import SolveRecord
    from pyomo.environ import Constraint, Var, value

    model = node.build_model(inputs, node.params)
    for i, (group, q) in enumerate(zip(node._groups, quantities)):
        for j, v in enumerate(q):
            model.x[i, j].set_value(v)
        charge = node._charges[i]
        if charge is None:
            continue
        loss = np.asarray(group["losses"]) @ q
        mean = float(np.dot(charge.masses, loss))
        block = getattr(model, f"risk_{i}")
        block.aux[0].set_value(mean)
        support = [k for k, p in enumerate(charge.masses) if p > 0]
        for t, k in enumerate(support, start=1):
            block.aux[t].set_value(abs(float(loss[k])-mean))
    objective = value(model.profit)
    bound = objective+bound_gap
    count = {key: sum(1 for _ in model.component_data_objects(c, active=True))
             for key, c in (("variables", Var), ("constraints", Constraint))}
    node.solve_record = SolveRecord(
        "appsi_highs", "aborted" if timeout else "ok", "maxTimeLimit" if timeout else "optimal",
        objective, bound, SolveRecord._gap(objective, bound), .01,
        count["variables"], count["constraints"], ())
    return model


def _split(selection):
    """Separate a returned selection from its replayable certificates."""
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection["certificates"]]
    return {k: v for k, v in selection.items() if k != "certificates"}, certificates


def test_transport_risk_charge_cash_zero_out_records_and_replays_zero_charges():
    """A parity-sized negative charged book becomes cash with zero charges, and replays so."""
    import copy
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = {**_screen_params("none"), "parity_tolerance": .001}
    inputs = _lottery_spread(.4004)  # the spread is worth .5-.4004*1.25 = -.0005
    node = TransportPortfolioSolve("cash", params)
    model = _charged_incumbent(node, inputs, [[0, 1]])
    got = node.extract(model, None)["selection"]
    assert got["primary_quantities"] == [[0, 1]] and got["quantities"] == [[0, 0]]
    assert got["value"] == 0. and got["risk_charges"] == [0.] and got["group_values"] == [0.]
    claimed, certificates = _split(got)
    replay = TransportPortfolioSolve("replay", params)._recorded(inputs, claimed, certificates)
    assert replay["risk_charges"] == [0.] and replay["value"] == 0.
    forged = copy.deepcopy(claimed)
    forged["risk_charges"] = [.5]
    with pytest.raises(ValueError, match="differs: risk_charges"):
        TransportPortfolioSolve("replay", params)._recorded(inputs, forged, certificates)


def test_transport_risk_charge_timeout_candidate_carries_and_replays_its_charges():
    """An uncertified charged incumbent is a non-executable diagnostic whose charges replay."""
    import copy
    import json
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = {**_screen_params("none"), "timeout_policy": "return"}
    inputs = _lottery_spread(.1)
    node = TransportPortfolioSolve("timeout", params)
    model = _charged_incumbent(node, inputs, [[0, 1]], bound_gap=2., timeout=True)
    got = node.extract(model, None)["selection"]
    assert got["timeout"] == "gap" and "quantities" not in got
    assert got["candidate"]["risk_charges"] == [pytest.approx(.125, abs=1e-12)]
    selection = {k: v for k, v in got.items() if k != "certificates"}
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in got["certificates"]]
    replay = TransportPortfolioSolve("replay", params)._recorded(
        inputs, *json.loads(json.dumps([selection, certificates])))
    assert replay == {**selection, "certificates": certificates}
    bad = copy.deepcopy(selection)
    bad["candidate"]["risk_charges"][0] += .01
    with pytest.raises(ValueError, match="differs: risk_charges"):
        TransportPortfolioSolve("replay", params)._recorded(inputs, bad, certificates)


def _charged_joint():
    """Two groups under a joint row; only the risky one pays a charge, which moves the optimum.

    Uncharged, 2.5a + 2b under 2a + b <= 5 buys (1, 3) for 8.5; at kappa .3 the
    risky group nets 1.9 a unit, so (0, 4) for 8.0 wins.
    """
    groups, caps = _joint_groups()
    groups[0].update(credit=[4.5], losses=[[0.], [4.]], risk_charge={"measure": "mad", "price": .3})
    groups[1]["risk_charge"] = {"measure": "mad", "price": .3}
    return {"groups": groups, "caps": caps,
            "joint_rows": [{"id": "sum", "terms": {"a": [2.], "b": [1.]}, "upper": 5.}]}


def _charged_oracle(inputs):
    """Exhaustive charged optimum over every integer action vector of a small program."""
    import itertools
    import numpy as np
    from dskit.pipeline.libs.predictive_cdf import DiscreteCDFGrid
    from dskit.pipeline.libs.pyomo import MeanAbsoluteDeviation

    groups = inputs["groups"]
    sizes = [len(g["capacity"]) for g in groups]
    best = 0.
    for flat in itertools.product(*[range(c+1) for g in groups for c in g["capacity"]]):
        xs, start = [], 0
        for n in sizes:
            xs.append(np.asarray(flat[start:start+n], dtype=float))
            start += n
        if any(x[a] and x[b] for g, x in zip(groups, xs) for a, b in g["exclusive"]):
            continue
        if any(np.dot(r["coefficients"], x) > r["upper"]+1e-9
               for g, x in zip(groups, xs) for r in g["linear_rows"]):
            continue
        reserves = {g["id"]: max(0., *(np.asarray(g["reserve_rows"]) @ x)) for g, x in zip(groups, xs)}
        if any(sum(reserves[k] for k in cap["groups"]) > cap["upper"]+1e-9 for cap in inputs["caps"]):
            continue
        index = {g["id"]: x for g, x in zip(groups, xs)}
        if any(sum(np.dot(c, index[k]) for k, c in row["terms"].items()) > row["upper"]+1e-9
               for row in inputs.get("joint_rows", [])):
            continue
        value = 0.
        for g, x in zip(groups, xs):
            loss = np.asarray(g["losses"]) @ x
            worst = DiscreteCDFGrid.from_masses(g["grid"], g["masses"]).worst_expected_loss(
                loss, g["radius"], g["scale"])
            price = g.get("risk_charge", {}).get("price", 0.)
            value += float(np.dot(g["credit"], x)-worst-MeanAbsoluteDeviation(g["masses"], price).charge(loss))
        best = max(best, value)
    return best


@pytest.mark.parametrize("case", ["roundtrip", "joint", "lottery_w1"])
@pytest.mark.parametrize("screen", ["none", "lp"])
def test_transport_risk_charge_matches_an_exhaustive_oracle(case, screen):
    """Charged W1, round-trip cleanup and joint rows reach the exhaustive charged optimum and replay."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    inputs = {"roundtrip": lambda: _with_risk(_roundtrip_portfolio(.08), .3),
              "joint": _charged_joint,
              "lottery_w1": lambda: _lottery_spread(.1, capacity=2, radius=.05)}[case]()
    params = _joint_params(screen)
    node = TransportPortfolioSolve(case, params)
    got = node.run(None, inputs)["selection"]
    assert got["value"] == pytest.approx(_charged_oracle(inputs), abs=1e-6)
    assert got["value"] == pytest.approx(sum(got["group_values"])-sum(got["risk_charges"]), abs=1e-9)
    claimed, certificates = _split(got)
    replay = TransportPortfolioSolve("replay", params)._recorded(inputs, claimed, certificates)
    assert replay["risk_charges"] == got["risk_charges"]
    if case == "joint":
        assert got["quantities"] == [[0], [4]] and got["value"] == pytest.approx(8.)
        free = TransportPortfolioSolve("free", params).run(None, _with_risk(inputs, 0.))["selection"]
        assert free["quantities"] == [[1], [3]] and free["value"] == pytest.approx(8.5)


def _transport_action_score_program(radius=0.2, risk_charge=None):
    group = {"id": "g", "grid": [0., 1.], "masses": [.5, .5],
             "radius": radius, "scale": 1., "credit": [60.],
             "losses": [[0.], [100.]], "capacity": [2], "exclusive": [],
             "reserve_rows": [[5.]], "linear_rows": []}
    if risk_charge is not None:
        group["risk_charge"] = risk_charge
    return {"groups": [group], "caps": [{"groups": ["g"], "upper": 5.}]}


def test_transport_action_score_public_economic_oracle_red():
    """Nominal, W1 and MAD values agree with a hand calculation."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    score = TransportActionScore(
        _transport_action_score_program(risk_charge={"measure": "mad", "price": .2}),
        {"parity_tolerance": 1e-8},
    ).value([[1]])
    assert score["nominal_values"] == pytest.approx([10.])
    assert score["uncertainty_deductions"] == pytest.approx([20.])
    assert score["risk_charges"] == pytest.approx([10.])
    assert score["group_values"] == pytest.approx([-10.])
    assert score["value"] == pytest.approx(-20.)

def test_transport_action_score_cash_shape_and_value_validation():
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program(radius=0.)
    score = TransportActionScore(program, {}).value([[0]])
    assert score["value"] == pytest.approx(0.)
    assert score["nominal_values"] == pytest.approx([0.])
    assert score["uncertainty_deductions"] == pytest.approx([0.])
    assert score["risk_charges"] == pytest.approx([0.])
    assert score["reserves"] == pytest.approx([0.])
    for bad in ([], [[1.]], [[True]], [[-1]], [[3]], [[1, 0]]):
        with pytest.raises(ValueError):
            TransportActionScore(program, {}).value(bad)
    with pytest.raises(ValueError):
        TransportActionScore(program, {"solver": "appsi_highs"})


@pytest.mark.parametrize("bad", [
    {"radius": float("nan")},
    {"radius": 0., "risk_charge": {"measure": "unknown", "price": 1.}},
])
def test_transport_action_score_rejects_malformed_program(bad):
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program()
    program["groups"][0].update(bad)
    with pytest.raises(ValueError):
        TransportActionScore(program, {})


def test_transport_action_score_evaluate_checks_every_constraint_family():
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program(radius=0.)
    group = program["groups"][0]
    group["linear_rows"] = [{"coefficients": [1.], "upper": 1.}]
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-9})
    assert scorer.evaluate([[1]])["feasible"] is True

    group_row = _transport_action_score_program(radius=0.)
    group_row["groups"][0]["linear_rows"] = [{"coefficients": [1.], "upper": .5}]
    with pytest.raises(ValueError, match="group linear"):
        TransportActionScore(group_row, {}).evaluate([[1]])

    reserve = _transport_action_score_program(radius=0.)
    reserve["caps"][0]["upper"] = 4.
    with pytest.raises(ValueError, match="shared reserve"):
        TransportActionScore(reserve, {}).evaluate([[1]])

    joint = _transport_action_score_program(radius=0.)
    joint["joint_rows"] = [{"id": "net", "terms": {"g": [1.]}, "upper": 0.}]
    with pytest.raises(ValueError, match="joint row"):
        TransportActionScore(joint, {}).evaluate([[1]])
    joint["joint_rows"][0]["terms"]["g"] = [-1.]
    assert TransportActionScore(joint, {}).evaluate([[1]])["feasible"] is True


def test_transport_action_score_check_feasible_is_lightweight_and_narrow():
    """The feasibility query avoids valuation and reports only actual infeasibility."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program(radius=0.)
    scorer = TransportActionScore(program, {})

    def forbidden_valuation(_quantities):
        raise AssertionError("feasibility checks must not price the action")

    scorer._value_components = forbidden_valuation
    assert scorer.check_feasible([[0]]) == {"feasible": True, "reason": None}

    program["groups"][0]["linear_rows"] = [{"coefficients": [1.], "upper": 0.}]
    constrained = TransportActionScore(program, {})
    result = constrained.check_feasible([[1]])
    assert result["feasible"] is False
    assert "group linear" in result["reason"]
    for malformed in ([], [[True]], [[-1]], [[3]], [[1, 0]]):
        with pytest.raises(ValueError):
            constrained.check_feasible(malformed)

    exclusive_program = _transport_action_score_program(radius=0.)
    exclusive_group = exclusive_program["groups"][0]
    exclusive_group.update(
        credit=[0., 0.], losses=[[0., 0.], [0., 0.]], capacity=[1, 1],
        exclusive=[[0, 1]], reserve_rows=[[1., 1.]])
    assert TransportActionScore(exclusive_program, {}).check_feasible(
        [[1, 1]])["feasible"] is False

    reserve_program = _transport_action_score_program(radius=0.)
    reserve_program["caps"][0]["upper"] = 0.
    reserve_result = TransportActionScore(reserve_program, {}).check_feasible([[1]])
    assert reserve_result["feasible"] is False
    assert "shared reserve" in reserve_result["reason"]

    joint_program = _transport_action_score_program(radius=0.)
    joint_program["joint_rows"] = [{"id": "net", "terms": {"g": [1.]}, "upper": 0.}]
    joint_result = TransportActionScore(joint_program, {}).check_feasible([[1]])
    assert joint_result["feasible"] is False
    assert "joint row" in joint_result["reason"]


def test_transport_action_score_evaluate_checks_feasibility_before_valuation(monkeypatch):
    """An infeasible proposal is rejected before its expensive objective is evaluated."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program(radius=0.)
    program["groups"][0]["linear_rows"] = [{"coefficients": [1.], "upper": 0.}]
    scorer = TransportActionScore(program, {})

    def forbidden_valuation(_quantities):
        raise AssertionError("infeasible action was valued before validation")

    monkeypatch.setattr(scorer, "_value_components", forbidden_valuation)
    with pytest.raises(ValueError, match="group linear"):
        scorer.evaluate([[1]])


def test_transport_action_score_catalogue_matches_full_cartesian_oracle():
    import itertools
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _transport_action_score_program(radius=0.)
    group = program["groups"][0]
    group["capacity"] = [1, 1]
    group["credit"] = [2., 1.]
    group["losses"] = [[0., 0.], [0., 0.]]
    group["exclusive"] = [[0, 1]]
    group["reserve_rows"] = [[1., 1.]]
    program["caps"][0]["upper"] = 1.
    program["joint_rows"] = [{"id": "negative-hedge", "terms": {"g": [-1., 1.]},
                              "upper": 1.}]
    scorer = TransportActionScore(program, {})
    catalogue = scorer.catalogue(4)
    oracle = []
    for flat in itertools.product(range(2), repeat=2):
        action = [list(flat)]
        try:
            scorer.evaluate(action)
        except ValueError:
            continue
        oracle.append(action)
    assert catalogue == sorted(
        oracle, key=lambda action: (sum(map(sum, action)),
                                   tuple(q for row in action for q in row)))
    assert catalogue[0] == [[0, 0]]
    with pytest.raises(ValueError, match="complete action space"):
        scorer.catalogue(3)
    for invalid in (0, -1, 2., True):
        with pytest.raises(ValueError):
            scorer.catalogue(invalid)


def test_transport_action_score_matches_mio_primal_audit_schema():
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    program = _transport_action_score_program(
        risk_charge={"measure": "mad", "price": .2})
    program["groups"][0]["credit"] = [200.]
    params = {"absolute_gap": 1e-7, "relative_gap": 0.,
              "parity_tolerance": 1e-7,
              "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1}}
    result = TransportPortfolioSolve("score_parity", params).run(
        None, program)["selection"]
    assert sum(map(sum, result["quantities"])) > 0
    scored = TransportActionScore(program, {"parity_tolerance": 1e-7}).evaluate(
        result["quantities"])
    assert result["quantities"] == scored["quantities"]
    for key in ("reserves", "group_values", "value", "risk_charges"):
        assert result[key] == pytest.approx(scored[key])
    assert set(result) == {
        "quantities", "reserves", "group_values", "value", "risk_charges",
        "bound", "gap", "model_value", "primary_quantities", "canonicalization",
        "certificates",
    }

def test_transport_action_score_mixed_losses_and_multiple_reserve_members():
    from dskit.pipeline.libs.pyomo import TransportActionScore

    group = _transport_action_score_program(radius=0.)["groups"][0]
    group["credit"] = [0., 0.]
    group["losses"] = [[-2., 3.], [4., -1.]]
    group["capacity"] = [1, 1]
    group["reserve_rows"] = [[1., 1.]]
    group["exclusive"] = []
    first = dict(group, id="a")
    second = dict(group, id="b")
    program = {"groups": [first, second],
               "caps": [{"groups": ["a", "b"], "upper": 1.}]}
    scorer = TransportActionScore(program, {})
    scored = scorer.value([[1, 1], [0, 0]])
    assert scored["nominal_values"] == pytest.approx([-2., 0.])
    assert scored["uncertainty_deductions"] == pytest.approx([0., 0.])
    assert len(scored["program_identity"]) == 64
    with pytest.raises(ValueError, match="shared reserve"):
        scorer.evaluate([[1, 1], [1, 0]])

def test_transport_action_score_catalogue_propagates_valuation_errors(monkeypatch):
    from dskit.pipeline.libs.pyomo import TransportActionScore

    scorer = TransportActionScore(_transport_action_score_program(radius=0.), {})
    assert scorer.evaluate([[0]])["feasible"] is True

    def fail_valuation(_quantities):
        raise ValueError("valuation failed")

    monkeypatch.setattr(scorer, "value", fail_valuation)
    with pytest.raises(ValueError, match="valuation failed"):
        scorer.catalogue(3)


def _derive(params, inputs, solved):
    """Return what a second host derives from ``solved``'s integer actions and certificate alone."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in solved["certificates"]]
    return TransportPortfolioSolve("derive", params).derived(
        inputs, TransportPortfolioSolve.actions(solved), certificates)["selection"]


def _priced_program(radius, scale, charged=False):
    """One group worth 10 a contract nominally; its W1 deduction is 100 x radius x scale a contract."""
    program = _transport_action_score_program(radius=radius)
    group = program["groups"][0]
    group.update(scale=scale, reserve_rows=[[5.]])
    if charged:
        group["risk_charge"] = {"measure": "mad", "price": .02}
    program["caps"] = [{"groups": ["g"], "upper": 10.}]
    return program


@pytest.mark.parametrize("radius, scale", [(0., 1.), (.05, 1.), (.05, .5), (.02, 2.)])
@pytest.mark.parametrize("charged", [False, True], ids=["plain", "mad"])
def test_transport_portfolio_derived_prices_the_worst_case_dual_of_foreign_actions(radius, scale, charged):
    """The dual variables are not in the actions: ``derived`` must price them, not read zeros."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    inputs = _priced_program(radius, scale, charged)
    params = _screen_params("lp")
    solved = TransportPortfolioSolve("solve", params).run(None, inputs)["selection"]
    assert solved["quantities"] == [[2]], "a book is held, so the dual cost is not zero"
    expected = 2*(10-100*radius*scale-(1. if charged else 0.))
    assert solved["value"] == pytest.approx(expected, abs=1e-6)
    derived = _derive(params, inputs, solved)
    assert derived["quantities"] == solved["quantities"]
    assert derived["value"] == pytest.approx(solved["value"], abs=1e-7)
    assert derived["group_values"] == pytest.approx(solved["group_values"], abs=1e-7)


def test_transport_portfolio_derived_refuses_actions_priced_on_another_scale():
    """A group's scale sets its W1 ball: the certificate of one scale does not fit another's actions."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = _screen_params("lp")
    inputs = _priced_program(.05, .5)
    solved = TransportPortfolioSolve("solve", params).run(None, inputs)["selection"]
    assert solved["quantities"] == [[2]]
    assert _derive(params, inputs, solved)["value"] == pytest.approx(solved["value"], abs=1e-7)
    with pytest.raises(ValueError, match="certificate"):
        _derive(params, _priced_program(.05, 1.), solved)


def _foreign(program, params, change=None, **certificate):
    """Solve ``program``, then hand ``derived`` a foreign file: ``certificate`` fields replaced, ``change`` applied to the actions."""
    import copy
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    certificates = [{**{k: v for k, v in c.items() if k != "binding"}, **certificate} for c in solved["certificates"]]
    actions = copy.deepcopy(TransportPortfolioSolve.actions(solved))
    if change is not None:
        change(actions)
    return TransportPortfolioSolve("derive", params).derived(program, actions, certificates), solved


def test_recorded_refusal_names_the_check_and_sizes_a_tolerance_miss_as_a_ratio():
    """A foreign objective off by 2.5 tolerances is a 'tolerance' refusal with ratio 2.5 and no dollar value."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _screen_params("lp"), _priced_program(.05, .5)
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    tol, objective = params["parity_tolerance"], solved["certificates"][0]["objective"]
    for factor, within in ((2.5, False), (.5, True)):
        try:
            _foreign(program, params, objective=objective+factor*tol)
        except RecordedCheckRefusal as exc:
            assert not within and exc.category == "tolerance" and exc.check == "certificate_objective"
            assert exc.ratio == pytest.approx(2.5, rel=.05) and "certificate" in str(exc)
            assert exc.week is None
        else:
            assert within, "a miss inside the tolerance is accepted"
    assert issubclass(RecordedCheckRefusal, ValueError)


def test_recorded_refusal_categories_for_an_invalid_trade_a_bad_certificate_and_dimensions():
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

    params, program = _screen_params("lp"), _priced_program(.05, .5)

    def over(actions):
        actions["primary_quantities"][0][0] = 99
    with pytest.raises(RecordedCheckRefusal, match="exceed capacity") as caught:
        _foreign(program, params, over)
    assert (caught.value.category, caught.value.check, caught.value.ratio) == ("invalid_trade", "capacity", None)

    def pair(actions):
        actions["pairs"] = [{"group": "g", "pair": [0, 1], "matched_quantity": 1}]
    with pytest.raises(RecordedCheckRefusal, match="cleanup pair") as caught:
        _foreign(program, params, pair)
    assert caught.value.category == "invalid_trade"

    def ragged(actions):
        actions["primary_quantities"][0] = [1, 2, 3]
    with pytest.raises(RecordedCheckRefusal, match="primary quantities") as caught:
        _foreign(program, params, ragged)
    assert caught.value.category == "invalid_trade"
    with pytest.raises(RecordedCheckRefusal, match="dimensions") as caught:
        _foreign(program, params, variables=123456)
    assert (caught.value.category, caught.value.check) == ("certificate", "model_dimensions")
    with pytest.raises(RecordedCheckRefusal, match="contradictory") as caught:
        _foreign(program, params, solver="other")
    assert caught.value.category == "certificate"
    describe = RecordedCheckRefusal.describe
    assert describe(ValueError("anything 12.5"))["category"] == "other" and describe(caught.value)["check"] == caught.value.check


def test_derived_refuses_actions_in_a_screened_out_group_and_other_model_dimensions():
    """Two guards of ``derived`` itself (not ``_recorded``): a pruned group's actions, and another model's size."""
    import copy
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    groups, caps = _screen_groups()
    program = {"groups": groups, "caps": caps}
    solved = TransportPortfolioSolve("screen", _screen_params("lp")).run(None, program)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in solved["certificates"]]
    actions = copy.deepcopy(TransportPortfolioSolve.actions(solved))
    assert TransportPortfolioSolve("ok", _screen_params("lp")).derived(program, actions, certificates)
    forged = copy.deepcopy(actions)
    forged["primary_quantities"][1][0] = 1
    with pytest.raises(RecordedCheckRefusal, match="screened-out group") as caught:
        TransportPortfolioSolve("forged", _screen_params("lp")).derived(program, forged, certificates)
    assert caught.value.category == "invalid_trade"
    with pytest.raises(ValueError, match="recorded model dimensions differ"):
        TransportPortfolioSolve("other", _screen_params("none")).derived(program, actions, certificates)


def test_derived_refuses_an_incumbent_the_certificate_contradicts_with_a_ratio():
    """A bound below the audited value by 4 tolerances: category 'tolerance', ratio about 4 (never a dollar figure)."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _screen_params("lp"), _priced_program(.05, .5)
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    tol, value = params["parity_tolerance"], solved["value"]
    cert = solved["certificates"][0]
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, params, objective=cert["objective"], bound=value-4*tol)
    assert caught.value.category == "tolerance" and caught.value.ratio == pytest.approx(4., rel=.05)
    assert str(caught.value.check) in {"certificate_bound", "bound_below_value"}
    assert "$" not in str(caught.value)


def test_derived_refuses_feasible_but_suboptimal_foreign_actions_priced_at_their_own_quantities():
    """The duals are priced with the actions FIXED. Without that, the pricing solve re-optimises the quantities, silently
    replaces the foreign book with the optimum, and the optimum's certificate would match."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

    params, program = _screen_params("lp"), _priced_program(.05, .5)

    def fewer(actions):
        assert actions["primary_quantities"] == [[2]]
        actions["primary_quantities"] = [[1]]  # feasible (capacity 10), worth less than the certificate's optimum
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, params, fewer)
    assert caught.value.check == "certificate_objective" and caught.value.category in ("tolerance", "numeric")


def test_a_numeric_miss_is_a_tolerance_issue_only_below_a_stated_ratio_else_numeric():
    """C4: a garbage file's miss used to read as ``tolerance`` like float noise; above the limit it is ``numeric``."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    limit = RecordedCheckRefusal.TOLERANCE_RATIO_LIMIT
    assert limit == 100.
    sized = RecordedCheckRefusal.sized
    assert sized("m", "c", 2.5, 1.).category == "tolerance" and sized("m", "c", limit, 1.).category == "tolerance"
    assert sized("m", "c", limit*1.01, 1.).category == "numeric" and sized("m", "c", 1e9, 1.).category == "numeric"
    unsized = sized("m", "c", 1., 0.)
    assert (unsized.category, unsized.ratio) == ("numeric", None), "no tolerance to size against: not a tolerance issue"
    assert "numeric" in RecordedCheckRefusal.CATEGORIES
    params, program = _screen_params("lp"), _priced_program(.05, .5)
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    objective = solved["certificates"][0]["objective"]
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, params, objective=objective+1e6*params["parity_tolerance"])
    assert (caught.value.category, caught.value.check) == ("numeric", "certificate_objective")
    assert caught.value.ratio == pytest.approx(1e6, rel=.01)


def test_an_uncertified_gap_against_a_zero_allowance_has_no_ratio():
    """Test gap: ``gap`` refusals size the miss over the allowance; with no allowance there is nothing to divide by."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _screen_params("lp"), _priced_program(.05, .5)
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    certificate = solved["certificates"][0]
    wide = {**params, "absolute_gap": 1e-7}
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, wide, bound=certificate["bound"]+1e-6)
    assert (caught.value.category, caught.value.check) == ("gap", "gap") and caught.value.ratio == pytest.approx(10., rel=.2)
    tight = {**params, "absolute_gap": 0., "relative_gap": 0.}
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, tight, bound=certificate["bound"]+1e-9)
    assert (caught.value.category, caught.value.check, caught.value.ratio) == ("gap", "gap", None)


# -- skeptic round 3: pins on the refusal checks (mutants that survived) ------------------------------------------------
def test_derived_refuses_when_the_dual_pricing_solve_is_not_optimal(monkeypatch):
    """A foreign book whose pricing LP did not end optimal must be refused as ``dual_pricing`` (``pricing``), never priced."""
    from types import SimpleNamespace
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, SolveRecord

    params, program = _screen_params("lp"), _priced_program(.05, .5)
    real = SolveRecord.from_solve.__func__
    state = {"armed": False}

    def from_solve(cls, *args, **kwargs):
        record = real(cls, *args, **kwargs)
        return SimpleNamespace(termination="infeasible") if state["armed"] else record

    monkeypatch.setattr(SolveRecord, "from_solve", classmethod(from_solve))
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in solved["certificates"]]
    state["armed"] = True
    with pytest.raises(RecordedCheckRefusal, match="could not be priced") as caught:
        TransportPortfolioSolve("derive", params).derived(program, TransportPortfolioSolve.actions(solved), certificates)
    assert (caught.value.check, caught.value.category, caught.value.ratio) == ("dual_pricing", "pricing", None)


def test_a_miss_exactly_at_the_tolerance_is_accepted_and_one_past_it_is_refused():
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    check = TransportPortfolioSolve._refuse_over_tolerance
    check("m", [("c", 1e-5)], 1e-5)  # difference == tolerance: within
    with pytest.raises(RecordedCheckRefusal) as caught:
        check("m", [("c", 1.0001e-5)], 1e-5)
    assert caught.value.ratio == pytest.approx(1.0, abs=.01) or caught.value.ratio == 1.0


def test_a_refusal_never_keeps_a_non_finite_ratio_and_rounds_to_three_figures():
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

    for bad in (float("inf"), float("-inf"), float("nan")):
        assert RecordedCheckRefusal("m", "c", "numeric", bad).ratio is None
    assert RecordedCheckRefusal("m", "c", "numeric", 2.34567).ratio == 2.35
    assert RecordedCheckRefusal("m", "c", "numeric", None).ratio is None


def test_derived_refuses_a_cleanup_pair_matching_zero_contracts():
    """``matched_quantity`` must be positive: a valid exclusive pair with 0 matched was accepted when the check read ``< 0``."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

    program, params = _roundtrip_portfolio(), _roundtrip_selector().params

    def zero(actions):
        actions["pairs"] = [{"group": "g", "pair": [0, 1], "matched_quantity": 0}]
    with pytest.raises(RecordedCheckRefusal) as caught:
        _foreign(program, params, zero)
    assert (caught.value.check, caught.value.category) == ("cleanup_pair", "invalid_trade")


@pytest.mark.parametrize("field", ["objective", "bound", "gap", "seconds"])
def test_derived_refuses_a_non_finite_number_anywhere_in_the_file(field):
    params, program = _screen_params("lp"), _priced_program(.05, .5)
    with pytest.raises(ValueError, match="Out of range float"):
        _foreign(program, params, **{field: float("nan")})


# --- the utility objective: fractional Kelly over joint scenario wealth (ADR-0299) ------------------------------------

def _bet_group(key="g", p=.85, credit=100., loss=500., capacity=400):
    """One short contract: keeps ``credit`` with probability ``p``, loses ``loss`` otherwise; reserve is the net loss.

    At p .85 the mean is 25 a contract and the full-Kelly stake sits well inside the 25 contracts the cash rule allows.
    """
    return {"id": key, "grid": [0., 1.], "masses": [p, 1.-p], "radius": 0., "scale": 1.,
            "credit": [credit], "losses": [[0.], [loss]], "capacity": [capacity], "exclusive": [],
            "reserve_rows": [[loss-credit]], "linear_rows": []}


QUIET = {"id": "market:0", "weight": 1., "terms": {}}
def _point_spread(masses, profits):
    """The charge's S for a book by hand, over every atom: the larger of 1.25 x the mean absolute deviation and the
    Cauchy-Schwarz bounds ``sum_T p_k |dev_k| / sqrt(sum_T p_k)`` on the sd over the single atoms and each lowest and
    highest set of atoms (atoms in grid order, zero masses dropped).

    An independent oracle: deviations and means in exact fractions, one loop per bound.
    """
    import math
    from fractions import Fraction

    m = [Fraction(x) for x in masses]
    total = sum(m)
    keep = [i for i, x in enumerate(m) if x > 0]
    p = [m[i]/total for i in keep]
    v = [Fraction(profits[i]) for i in keep]
    mean = sum(a*b for a, b in zip(p, v))
    t = [abs(x-mean) for x in v]
    best = 1.25*float(sum(a*b for a, b in zip(p, t)))
    for k in range(len(p)):
        best = max(best, math.sqrt(p[k])*float(t[k]))
    for order in (range(len(p)), reversed(range(len(p)))):
        weight = numerator = Fraction(0)
        for count, k in enumerate(order, start=1):
            weight += p[k]
            numerator += p[k]*t[k]
            if count < len(p):
                best = max(best, float(numerator)/math.sqrt(weight))
    return best


def _spread_per_contract(group, item=0):
    """The charge's S for one contract of one item (:func:`_point_spread`)."""
    credit = group["credit"][item]
    return _point_spread(group["masses"], [credit-row[item] for row in group["losses"]])


def _kelly_program(groups, fraction=1., w0=10000., n_tangents=64, wealth_lo=None, aggregate=None,
                   joint=None, core=2.):
    return {"groups": groups, "caps": [{"groups": [g["id"] for g in groups], "upper": w0}],
            "utility": {"w0": w0, "gamma": 1./fraction, "n_tangents": n_tangents, "core": core,
                        "wealth_lo": w0*.01 if wealth_lo is None else wealth_lo,
                        "aggregate": {g["id"]: g["id"] for g in groups} if aggregate is None else aggregate,
                        "joint": [QUIET] if joint is None else list(joint)}}


def _kelly_params():
    """The study's parity tolerance (1e-3): the charge lines' intercepts reach c x ceiling^2, so HiGHS's scaled row
    tolerance leaves the charge variable up to about 1e-4 under its lines."""
    return {"absolute_gap": 1e-3, "relative_gap": 0., "parity_tolerance": 1e-3,
            "solver_options": {"mip_abs_gap": 1e-9, "mip_rel_gap": 0., "threads": 1}}


def _exact_objective(q, gamma, p=.85, credit=100., loss=500., w0=10000.):
    """The objective by hand: w0 times the CRRA utility of the expected wealth less the charge on the book's own outcomes."""
    from dskit.pipeline.libs.pyomo import tangent_utility

    mean = p*credit-(1.-p)*(loss-credit)
    spread = _point_spread([p, 1.-p], [credit, credit-loss])
    return w0*tangent_utility([w0+mean*q], w0, gamma)[0][0]-gamma*(spread*q)**2/(2.*w0)


def test_full_kelly_log_utility_picks_the_hand_computed_stake():
    """+100 / -400 at .85 on 10,000: the stake maximizes the hand-written objective; the scorer values it as the model does."""
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    program = _kelly_program([_bet_group()])
    selection = TransportPortfolioSolve("kelly", _kelly_params()).run(None, program)["selection"]
    q = selection["quantities"][0][0]
    exact = max(range(100), key=lambda n: _exact_objective(n, 1.))
    mean_variance = 25.*10000./(1.*_spread_per_contract(_bet_group())**2)   # mu w0 / (gamma S^2), the small-stake stake
    assert abs(q-exact) <= 1 and abs(exact-mean_variance) <= 3, (q, exact, mean_variance)
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-8})
    assert q == max(range(100), key=lambda n: scorer.value([[n]])["value"]), "the model maximizes the scorer's value"
    assert selection["utility"]["exact"] == pytest.approx(_exact_objective(q, 1.))
    assert selection["utility"]["envelope"]-sum(selection["utility"]["charges"]) == selection["value"]
    assert selection["utility"]["charges"][0] <= selection["utility"]["exact_charges"][0], "the lines undercount the square"
    assert selection["group_values"] == pytest.approx([q*25.]), "the dollar expectation stays beside it"
    assert selection["utility"]["wealth"] == {"market:0": pytest.approx(10000.+25.*q)}
    assert q*400. < 10000., "the cash rule does not bind"


def test_the_kelly_fraction_sizes_the_position_in_proportion():
    """A quarter Kelly takes about a quarter of full Kelly's stake, a half about half: each the exact argmax within one."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    sizes = {}
    for fraction in (.25, .5, 1.):
        selection = TransportPortfolioSolve("kelly", _kelly_params()).run(
            None, _kelly_program([_bet_group()], fraction=fraction))["selection"]
        sizes[fraction] = selection["quantities"][0][0]
        exact = max(range(100), key=lambda n: _exact_objective(n, 1./fraction))
        assert abs(sizes[fraction]-exact) <= 1, (fraction, sizes[fraction], exact)
    assert sizes[.25] < sizes[.5] < sizes[1.]
    assert .2 <= sizes[.25]/sizes[1.] <= .35 and .4 <= sizes[.5]/sizes[1.] <= .65, sizes


def test_a_losing_book_takes_zero_under_the_utility():
    """Credit below the expected loss: the expected wealth falls and the charge grows, so the selection is cash."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    losing = _bet_group(p=.5, credit=100., loss=500.)
    selection = TransportPortfolioSolve("kelly", _kelly_params()).run(None, _kelly_program([losing]))["selection"]
    assert selection["quantities"] == [[0]] and selection["value"] == 0.
    assert selection["utility"]["exact"] == 0. and selection["utility"]["wealth_min"] == 10000.


def test_the_wealth_floor_is_a_hard_cut_and_the_scorer_refuses_a_breach():
    """A nearly sure bet with a rare crash would go past the floor; the solve stops at it, and the audit refuses below it."""
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    sure = {**_bet_group(p=1., credit=100., loss=500., capacity=400), "masses": [1., 0.]}
    crash = {"id": "market:-0.3", "weight": .001, "terms": {"g": [-400.]}}
    program = _kelly_program([sure], wealth_lo=5000.,
                             joint=[{**QUIET, "weight": .999}, crash])
    selection = TransportPortfolioSolve("kelly", _kelly_params()).run(None, program)["selection"]
    q = selection["quantities"][0][0]
    assert q == 16 and 10000.-300.*q >= 5000. > 10000.-300.*(q+1), "the floor binds exactly"
    assert selection["utility"]["wealth_min"] == pytest.approx(10000.-300.*q)
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-8})
    assert scorer.check_feasible([[q]])["feasible"]
    verdict = scorer.check_feasible([[q+1]])
    assert not verdict["feasible"] and "wealth floor" in verdict["reason"]


@pytest.mark.parametrize("n", [8, 32, 128])
def test_the_tangent_envelope_overestimates_by_at_most_its_stated_error(n):
    """The envelope is above the utility everywhere on its range, by no more than ``error``, which falls with more knots."""
    import numpy as np
    from dskit.pipeline.libs.pyomo import _TangentEnvelope, tangent_utility

    envelope = _TangentEnvelope(10000., 2., 100., 25000., n, 2.)
    w = np.linspace(100., 25000., 20001)
    gap = envelope.value(w)-tangent_utility(w, 10000., 2.)[0]
    assert gap.min() >= -1e-12 and gap.max() <= envelope.error+1e-12
    assert envelope.value([10000.])[0] == 0., "exactly zero at w0: cash is worth nothing"
    coarser = _TangentEnvelope(10000., 2., 100., 25000., max(2, n//2), 2.)
    assert envelope.error < coarser.error and envelope.core_error < coarser.core_error
    assert envelope.core_error < envelope.error, "the core band is the finer grid"
    live = envelope.live(9000., 11000.)
    assert 0 < len(live) < len(envelope.knots), "only the tangents that can bind in a range are live"
    inside = [j for j in range(len(envelope.knots)) if 9000. <= envelope.knots[j] <= 11000.]
    assert set(inside) <= set(live)


def test_the_charge_lines_sit_under_the_square_and_touch_it_at_the_knots():
    import numpy as np
    from dskit.pipeline.libs.pyomo import _ChargeLines

    lines = _ChargeLines(2e-6, 10000., 32)
    assert lines.value(0.) == 0. and lines.exact(0.) == 0.
    knots = [-(b/a) for a, b in lines.lines[1:]]   # a knot k has line 2ck r - ck^2: zero at r = k/2
    assert len(lines.lines) == 33 and min(knots) == pytest.approx(10000.*2**-15.5/2) and max(knots) == 5000.
    r = np.linspace(0., 10000., 4001)
    under = np.array([lines.exact(x)-lines.value(x) for x in r])
    assert under.min() >= -1e-9, "never above the square"
    reach = r >= 10000.*2**-15.5
    assert (under[reach] <= .03*np.array([lines.exact(x) for x in r[reach]])+1e-9).all(), "within 3% from the lowest knot up"
    assert all(lines.value(2*k) == pytest.approx(lines.exact(2*k)) for k in knots), "touching at the knots"
    assert _ChargeLines(2e-6, float("inf"), 32).lines == [(0., 0.)] and _ChargeLines(2e-6, 0., 32).lines == [(0., 0.)]


def _loss_bet(key, q, ratio=1.3, loss=100., capacity=99):
    """A fair-looking bet the market prices at ``ratio`` times the model's loss probability ``q``: win ``G``, lose ``loss``."""
    market = min(.99, q*ratio)
    gain = loss*market/(1.-market)
    return {"id": key, "grid": [0., 1.], "masses": [1.-q, q], "radius": 0., "scale": 1., "credit": [gain],
            "losses": [[0.], [gain+loss]], "capacity": [capacity], "exclusive": [], "reserve_rows": [[loss]],
            "linear_rows": []}


def _kelly_stake(q, fraction, ratio=1.3, loss=100., w0=10000.):
    """The exact full-Kelly stake of ``_loss_bet`` by golden-section search, times ``fraction``."""
    import math

    market = min(.99, q*ratio)
    gain = loss*market/(1.-market)
    f = lambda x: (1.-q)*math.log(1.+x*gain/w0)+q*math.log(1.-x*loss/w0)
    a, b, r = 0., .999*w0/loss, (math.sqrt(5)-1)/2
    for _ in range(200):
        c, d = b-r*(b-a), a+r*(b-a)
        a, b = (a, d) if f(c) > f(d) else (c, b)
    return fraction*(a+b)/2.


def _plan_of(groups, aggregate=None):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _kelly_program(groups, aggregate=aggregate)
    return TransportPortfolioSolve._charge_plan(groups, program["utility"])


def test_the_charge_plan_reads_each_groups_payoff_over_every_atom_in_grid_order():
    """Every positive-mass atom is a point (no quantile levels to miss a tail); the rows are the books' payoffs, the
    credit (the same at every atom) cancelling in a deviation; no LP, no reference book."""
    import numpy as np

    plan = _plan_of([_bet_group()])
    assert np.asarray(plan["rows"][0]).ravel() == pytest.approx([0., -500.]), "payoff: -losses"
    charge = plan["charge"][0]
    assert list(charge.masses) == pytest.approx([.85, .15]) and charge.price == 1.25
    assert charge.charge(np.asarray(plan["rows"][0]).ravel()) == pytest.approx(_point_spread([.85, .15], [100., -400.]))
    unordered = {**_bet_group(), "grid": [1., 0.], "masses": [.15, .85], "losses": [[500.], [0.]]}
    assert np.asarray(_plan_of([unordered])["rows"][0]).ravel() == pytest.approx([0., -500.]), "sorted by the grid"
    for q in (.02, .05, .1, .3, .5):
        bet = _loss_bet("g", q)
        plan = _plan_of([bet])
        assert plan["charge"][0].charge(plan["rows"][0].ravel()) == pytest.approx(_spread_per_contract(bet))
    assert _plan_of([_bet_group()], aggregate={"g": "n"})["members"] == {"n": [0]}
    assert _plan_of([{**_bet_group(), "masses": [1., 0.]}])["members"] == {}, "no spread, no charge"


def test_the_dispersion_never_exceeds_the_larger_of_the_mad_and_the_sd_and_has_no_null_direction():
    """Every tail bound is at most the sd (Cauchy-Schwarz), so S is at most max(1.25 MAD, sd); and any payoff that is
    not the same at every atom is charged (the 7-point build left an 81-dimensional zero-charge space)."""
    import numpy as np
    from dskit.pipeline.libs.pyomo import _AtomDeviation

    rng = np.random.default_rng(3)
    for atoms in (2, 3, 13, 25):
        masses = rng.random(atoms)+.01
        masses /= masses.sum()
        measure = _AtomDeviation(masses, 1.25)
        for _ in range(60):
            payoff = rng.normal(size=atoms)*np.where(rng.random(atoms) < .5, 1., 0.)   # sparse, like an OTM leg
            mean = masses @ payoff
            mad, sd = masses @ np.abs(payoff-mean), float(np.sqrt(masses @ (payoff-mean)**2))
            value = measure.charge(payoff)
            assert 1.25*mad-1e-12 <= value <= max(1.25*mad, sd)+1e-12, (atoms, value, mad, sd)
            assert value == pytest.approx(_point_spread(masses, payoff))
        assert measure.charge(np.full(atoms, 7.)) == pytest.approx(0., abs=1e-12)
        assert measure.charge(np.eye(atoms)[0]) > 0


def test_the_dispersion_of_a_binary_is_near_its_standard_deviation_at_every_loss_probability():
    """Per contract, S over the exact sd of a binary: the sd bound at the loss atom is exact for a rare loss, the
    normal MAD ratio covers the middle (1.25 x MAD is 1.25 sd at q .5)."""
    for q in (.02, .05, .1, .3, .5):
        bet = _loss_bet("g", q)
        sd = (q*(1.-q))**.5*(bet["credit"][0]+100.)
        assert .9 <= _spread_per_contract(bet)/sd <= 1.3, q


def _exact_stake(group, gamma, w0):
    """The exact CRRA stake of a one-item group: the best integer within capacity and the cash rule."""
    reserve = group["reserve_rows"][0][0]
    return max(range(0, group["capacity"][0]+1),
               key=lambda n: _crra_gain(group, n, gamma, w0) if n*reserve <= w0 else -1e9)


@pytest.mark.parametrize("fraction", [.25, .5])
@pytest.mark.parametrize("q", [.02, .05, .1, .3, .5])
def test_a_binary_is_sized_near_the_exact_crra_stake_across_loss_probabilities(q, fraction):
    """p1.py's binary bets, loss probability .02 to .5, the market at 1.3 x it, 300,000 of wealth: the stake is within
    [0.6, 1.5] x the exact CRRA stake (gamma = 1/f) with a regret under 15% of the gain. Before the sd lower bound the
    rare losses (q <= .1) were sized 5x to 17x."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    group, gamma, w0 = _loss_bet("g", q, capacity=2000), 1./fraction, 300000.
    # At 300,000 the charge variable sits under its lines by up to ~0.006 (HiGHS's feasibility tolerance times the
    # intercepts), above the study's 1e-3 parity tolerance: the ADR's recommended HiGHS tolerances (the MIP one is the one that matters).
    params = _kelly_params()
    params["solver_options"] = {**params["solver_options"], "primal_feasibility_tolerance": 1e-9, "mip_feasibility_tolerance": 1e-9}
    stake = TransportPortfolioSolve("kelly", params).run(
        None, _kelly_program([group], fraction=fraction, w0=w0))["selection"]["quantities"][0][0]
    exact = _exact_stake(group, gamma, w0)
    gain = _crra_gain(group, exact, gamma, w0)
    regret = gain-_crra_gain(group, stake, gamma, w0)
    print(f"binary q={q} f={fraction}: stake {stake} exact {exact} ratio {stake/exact:.2f} regret {regret:.2f} of {gain:.2f}")
    assert .6 <= stake/exact <= 1.5, (stake, exact)
    assert regret <= .15*gain, (regret, gain)


SPOTS = [85., 91., 95.5, 100., 104.5, 109., 115.]
SPOT_MASSES = [.0135, .1, .2325, .308, .2325, .1, .0135]
#: A seller's legs ``(right, strike, side, quantity)``, side +1 sold and -1 bought.
STRUCTURES = {
    "put spread": [("put", 95., 1, 1), ("put", 90., -1, 1)],
    "condor": [("put", 95., 1, 1), ("put", 90., -1, 1), ("call", 105., 1, 1), ("call", 110., -1, 1)],
    "long butterfly": [("call", 95., -1, 1), ("call", 100., 1, 2), ("call", 105., -1, 1)],
    "wide put spread": [("put", 100., 1, 1), ("put", 90., -1, 1)],
}


def _structure(legs, edge=20.):
    """One structure as a one-item group on a seven-point spot law: it is sold for its expected payout plus ``edge``."""
    loss = [100.*sum(side*qty*max(k-s if right == "put" else s-k, 0.) for right, k, side, qty in legs) for s in SPOTS]
    credit = sum(p*v for p, v in zip(SPOT_MASSES, loss))+edge
    return {"id": "g", "grid": SPOTS, "masses": SPOT_MASSES, "radius": 0., "scale": 100., "credit": [credit],
            "losses": [[v] for v in loss], "capacity": [600], "exclusive": [],
            "reserve_rows": [[max(loss)-credit]], "linear_rows": []}


def _crra_gain(group, stake, gamma, w0):
    """The exact CRRA gain over cash of holding ``stake`` contracts: w0 times the expected utility of wealth."""
    import math

    credit = group["credit"][0]
    total = 0.
    for p, row in zip(group["masses"], group["losses"]):
        z = (w0+stake*(credit-row[0]))/w0
        total += p*(math.log(z) if gamma == 1. else (z**(1.-gamma)-1.)/(1.-gamma))
    return w0*total


#: Seven spot laws on a 13-point grid (the bench week's shape): ``(points, span in sds, student-t df or None, daily sigma)``.
LAWS_13 = {"normal +-3": (13, 3., None, .04), "normal +-2.5": (13, 2.5, None, .04), "normal +-3.5": (13, 3.5, None, .04),
           "t4 +-4": (13, 4., 4, .04), "t3 +-5": (13, 5., 3, .04), "normal +-3 sigma 2%": (13, 3., None, .02),
           "normal +-3 sigma 8%": (13, 3., None, .08)}


def _spread_on_law(law, delta, width, edge, capacity=2000):
    """A short put spread (short at the ``delta`` quantile, long ``width`` of the spot below) as a one-item group on a
    discretized law, sold at ``edge`` times its expected payout."""
    import math
    from scipy import stats

    points, span, df, sigma = law
    z = [-span+2.*span*k/(points-1) for k in range(points)]
    cdf = stats.norm.cdf if df is None else stats.t(df).cdf
    cuts = [-math.inf]+[(a+b)/2. for a, b in zip(z, z[1:])]+[math.inf]
    masses = [cdf(hi)-cdf(lo) for lo, hi in zip(cuts, cuts[1:])]
    spots = [100.*math.exp(sigma*v) for v in z]
    short = 100.*math.exp(sigma*stats.norm.ppf(delta))
    loss = [100.*(max(short-s, 0.)-max(short-100.*width-s, 0.)) for s in spots]
    credit = edge*sum(p*v for p, v in zip(masses, loss))
    return {"id": "g", "grid": spots, "masses": [p/sum(masses) for p in masses], "radius": 0., "scale": 100.,
            "credit": [credit], "losses": [[v] for v in loss], "capacity": [capacity], "exclusive": [],
            "reserve_rows": [[max(loss)-credit]], "linear_rows": []}


def _stake_ratio(group, fraction, w0=300000.):
    """The solved stake of a one-item group, its exact CRRA stake, the regret over the gain and the recorded book."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = _kelly_params()
    params["solver_options"] = {**params["solver_options"], "mip_feasibility_tolerance": 1e-9}
    gamma = 1./fraction
    selection = TransportPortfolioSolve("kelly", params).run(
        None, _kelly_program([group], fraction=fraction, w0=w0))["selection"]
    stake = selection["quantities"][0][0]
    exact = _exact_stake(group, gamma, w0)
    gain = _crra_gain(group, exact, gamma, w0)
    return stake, exact, (gain-_crra_gain(group, stake, gamma, w0))/gain if gain > 0 else 0., selection["utility"]["book"]


STAKE_BAND = (.6, 1.6)


def _put_pair_on_law(law, delta, width, edge, capacity=2000):
    """A whole two-item book on a discretized law: the short put and the long put of ``_spread_on_law`` as separate
    items the solve sizes freely (the long one bought at its expected payout, the short sold at ``edge`` times it)."""
    import math
    from scipy import stats

    one = _spread_on_law(law, delta, width, edge, capacity)
    points, span, _df, sigma = law
    spots, masses = one["grid"], one["masses"]
    short = 100.*math.exp(sigma*stats.norm.ppf(delta))
    pay_short = [100.*max(short-s, 0.) for s in spots]
    pay_long = [100.*max(short-100.*width-s, 0.) for s in spots]
    credit = [edge*sum(p*v for p, v in zip(masses, pay_short)), -sum(p*v for p, v in zip(masses, pay_long))]
    losses = [[a, -b] for a, b in zip(pay_short, pay_long)]
    return {**one, "credit": credit, "losses": losses, "capacity": [capacity, capacity],
            "reserve_rows": [[a-credit[0], -b-credit[1]] for a, b in zip(pay_short, pay_long)]}


def _independent_book(group, quantities, gamma):
    """The recorded book by hand, from the full grid in plain python: exact sd, the oracle's M, their ratio and f_eff."""
    p = group["masses"]
    pay = [-sum(r*q for r, q in zip(row, quantities)) for row in group["losses"]]
    mean = sum(a*b for a, b in zip(p, pay))
    sd = sum(a*(b-mean)**2 for a, b in zip(p, pay))**.5
    dispersion = _point_spread(p, pay)
    return sd, dispersion, sd/dispersion, (sd/dispersion)**2/gamma


@pytest.mark.parametrize("fraction", [.25, .5])
def test_the_recorded_book_pins_the_exact_sd_the_dispersion_and_the_effective_fraction(fraction):
    """A whole book (both legs free) is solved, and the utility block's ``book`` is checked against an independent
    computation from the full grid: sd, M, sd / M and the implied effective fraction f x (sd / M)^2. The labels
    (.25, .5) are nominal: the second pins what the solve actually stakes."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    group = _put_pair_on_law(LAWS_13["normal +-3"], .10, .05, 1.3)
    params = _kelly_params()
    params["solver_options"] = {**params["solver_options"], "mip_feasibility_tolerance": 1e-9}
    program = _kelly_program([group], fraction=fraction, w0=300000.)
    selection = TransportPortfolioSolve("kelly", params).run(None, program)["selection"]
    quantities = selection["quantities"][0]
    assert sum(quantities) > 0, quantities
    sd, dispersion, ratio, effective = _independent_book(group, quantities, 1./fraction)
    book, utility = selection["utility"]["book"], selection["utility"]
    assert utility["group_sd"] == pytest.approx([sd]) and utility["dispersion"] == pytest.approx([dispersion])
    assert book["sd"] == pytest.approx(sd) and book["dispersion"] == pytest.approx(dispersion)
    assert book["ratio"] == pytest.approx(ratio) and book["effective_fraction"] == pytest.approx(effective)
    assert 1.0 <= book["effective_fraction"]/fraction <= 1.5, "M under the sd by 10-30%: the label understates the f staked"


def test_the_recorded_book_adds_a_names_groups_and_squares_the_names():
    """Within a name the groups' sds and dispersions add (perfect correlation, as the charge does); across names they add
    in quadrature; a cash book records no ratio."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    a, b = _loss_bet("a", .1), _loss_bet("b", .3)
    sd_a, sd_b = 3.*(.1*.9)**.5*(a["credit"][0]+100.), 5.*(.3*.7)**.5*(b["credit"][0]+100.)
    m_a, m_b = 3.*_spread_per_contract(a), 5.*_spread_per_contract(b)
    for names, sd, m in (({"a": "n", "b": "n"}, sd_a+sd_b, m_a+m_b),
                         ({"a": "x", "b": "y"}, (sd_a**2+sd_b**2)**.5, (m_a**2+m_b**2)**.5)):
        scorer = TransportActionScore(_kelly_program([a, b], fraction=.5, aggregate=names), {"parity_tolerance": 1e-8})
        book = scorer.value([[3], [5]])["utility"]["book"]
        assert book["sd"] == pytest.approx(sd) and book["dispersion"] == pytest.approx(m)
        assert book["ratio"] == pytest.approx(sd/m) and book["effective_fraction"] == pytest.approx(.5*(sd/m)**2)
    cash = scorer.value([[0], [0]])["utility"]["book"]
    assert cash == {"sd": 0., "dispersion": 0., "ratio": None, "effective_fraction": None}


def test_the_put_spread_table_pins_the_measured_overshoot_of_the_stake():
    """This test does NOT claim the stake is near the exact CRRA stake: it pins what was measured, so it fails if the
    overshoot moves either way. Short put spreads at 5 to 15 delta, 2.5 to 5% wide, sold at 1.1x and 1.3x their
    expected payout, on seven 13-point laws at f .25 and .5 (112 rows): the stake is never below the exact one (0.95x),
    its median is 1.25 to 1.55x, at most 15% of rows exceed 1.6x and none 2.1x. The recorded ``book`` explains part of
    it: ``effective_fraction`` is f x (sd / M)^2 with M 0.84 to 0.98 of the sd (so 1.04 to 1.42 f); the rest is the
    third-order loss of a negatively skewed bet at a large stake (the worst rows risk half the wealth at the larger edge)."""
    import statistics

    rows = []
    for law in sorted(LAWS_13):
        for delta, width in ((.10, .025), (.10, .05), (.05, .025), (.15, .05)):
            for edge in (1.1, 1.3):
                group = _spread_on_law(LAWS_13[law], delta, width, edge)
                for fraction in (.25, .5):
                    stake, exact, regret, book = _stake_ratio(group, fraction)
                    rows.append((stake/exact, law, delta, width, edge, fraction, regret, book["effective_fraction"]/fraction))
    ratios = [r[0] for r in rows]
    over = sum(x > STAKE_BAND[1] for x in ratios)/len(ratios)
    print(f"{len(rows)} rows: stake/exact {min(ratios):.2f} to {max(ratios):.2f}, median {statistics.median(ratios):.2f}, "
          f"{over:.0%} above {STAKE_BAND[1]}; worst {max(rows)}; f_eff/f {min(r[-1] for r in rows):.2f} to "
          f"{max(r[-1] for r in rows):.2f}")
    assert min(ratios) >= .95 and max(ratios) <= 2.1, (min(rows), max(rows))
    assert 1.25 <= statistics.median(ratios) <= 1.55, statistics.median(ratios)
    assert over <= .15, over
    assert all(1.0 <= r[-1] <= 1.5 for r in rows), (min(r[-1] for r in rows), max(r[-1] for r in rows))


def test_a_put_spread_is_sized_near_the_exact_crra_stake_on_a_25_atom_grid():
    """A fine grid works too (the sd bounds run over every atom: 25 atoms, 8 rows each)."""
    rows = []
    for delta, width in ((.10, .025), (.10, .05), (.05, .025), (.15, .05)):
        for edge in (1.1, 1.3):
            group = _spread_on_law((25, 3., None, .04), delta, width, edge)
            rows += [stake/exact for stake, exact, _, _ in (_stake_ratio(group, fraction) for fraction in (.25, .5))]
    print("25 atoms: stake/exact", round(min(rows), 2), "to", round(max(rows), 2))
    assert .6 <= min(rows) and max(rows) <= 2.1, rows
    assert sum(x <= 1.6 for x in rows) >= .85*len(rows)


@pytest.mark.parametrize("fraction", [.25, .5])
@pytest.mark.parametrize("name", sorted(STRUCTURES))
def test_a_structure_is_sized_by_its_own_outcomes_against_the_exact_crra_stake(name, fraction):
    """Spread, condor and butterfly each sized by their own outcomes: near the exact CRRA stake (gamma = 1/f), with a
    small utility regret. Before, one reference book's dispersion charged every book of a group and a butterfly in the
    reference was 5x undersized."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    group = _structure(STRUCTURES[name])
    gamma, w0 = 1./fraction, 300000.
    exact = _exact_stake(group, gamma, w0)
    stake = TransportPortfolioSolve("kelly", _kelly_params()).run(
        None, _kelly_program([group], fraction=fraction, w0=w0))["selection"]["quantities"][0][0]
    gain, regret = _crra_gain(group, exact, gamma, w0), _crra_gain(group, exact, gamma, w0)-_crra_gain(group, stake, gamma, w0)
    print(f"{name} f={fraction}: stake {stake} exact {exact} ratio {stake/exact:.2f} regret {regret:.2f} of {gain:.2f}")
    assert .6 <= stake/exact <= 1.5, (stake, exact)
    assert regret <= .15*gain, (regret, gain)


@pytest.mark.parametrize("splits", [1, 2, 4, 8])
def test_splitting_a_name_across_expiries_does_not_cut_its_charge(splits):
    """The same bet cut into ``splits`` expiries of one name is charged on the name's total reserve: the total stake
    stays that of one group (before, independent charges grew it 17, 34, 66, 100 against the exact 12)."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    def total(aggregate):
        groups = [_bet_group(f"e{k}", capacity=400) for k in range(splits)]
        names = {g["id"]: "name" if aggregate else g["id"] for g in groups}
        program = _kelly_program(groups, fraction=.5, aggregate=names)
        selection = TransportPortfolioSolve("kelly", _kelly_params()).run(None, program)["selection"]
        return sum(q[0] for q in selection["quantities"])
    single = TransportPortfolioSolve("kelly", _kelly_params()).run(
        None, _kelly_program([_bet_group("e0", capacity=400)], fraction=.5))["selection"]["quantities"][0][0]
    together = total(True)
    assert abs(together-single) <= 1, (splits, together, single)
    if splits > 1:
        assert total(False) >= 1.6*single, "independent charges (distinct names) do grow the stake"


def test_the_name_charge_adds_rows_only_for_a_name_with_several_groups():
    """Sparse: a name with one group has no aggregate variable or equality row; the charge lines read its dispersion."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    def size(aggregate):
        groups = [_bet_group(f"e{k}", capacity=400) for k in range(4)]
        names = {g["id"]: aggregate[k] for k, g in enumerate(groups)}
        model = TransportPortfolioSolve("kelly", _kelly_params()).build_model(
            _kelly_program(groups, fraction=.5, aggregate=names), _kelly_params())
        return len(list(model.charge)), len(list(model.total)), len(model.charges)
    lines = 65   # 64 knots and the zero line
    assert size("abcd") == (4, 0, 4*lines), "four names of one group: no aggregate rows"
    assert size("aabb") == (2, 2, 2*lines+2), "two names of two groups: one equality row each"
    assert size("aaaa") == (1, 1, lines+1)


def _five_point_group(key="g", profits=((30., 30., 30., 30., -90.), (-90., 90., 60., -30., 0.)), capacity=100):
    """Items with the same mean (6) and reserve (90) a contract and different spreads, on five outcomes of mass .2.

    With one outcome to a slice the five-point charge is the exact mean absolute deviation: 38.4 and 55.2 a contract.
    """
    return {"id": key, "grid": [0., 1., 2., 3., 4.], "masses": [.2]*5, "radius": 0., "scale": 1.,
            "credit": [0.]*len(profits), "losses": [[-p[k] for p in profits] for k in range(5)],
            "capacity": [capacity]*len(profits), "exclusive": [],
            "reserve_rows": [[max(0., -min(p)) for p in profits]], "linear_rows": []}


def test_the_dispersion_rows_are_sparse_and_follow_the_items():
    """8 atoms' worth of rows per group (8m - 2), each over at most three auxiliaries plus, only in the one row that
    ties an atom's payoff variable to the actions, the items that pay at that atom: no dense row."""
    from pyomo.core.expr.visitor import identify_variables
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    items = 12
    profits = tuple(tuple(float((7*j+3*k) % 11-5) if k < 3 or j % 2 else 0. for k in range(5)) for j in range(items))
    group = _five_point_group(profits=profits)
    model = TransportPortfolioSolve("kelly", _kelly_params()).build_model(
        _kelly_program([group], fraction=.5), _kelly_params())
    rows = list(model.dispersion_0.rows.values())
    atoms = len(model.dispersion_0.aux)//4   # P, mu, t, lo, hi, D: 4m + 2
    paying = [sum(1 for p in profits if p[k] != 0.) for k in range(5)]
    widths = [len(list(identify_variables(row.body))) for row in rows]
    assert atoms == 5 and len(rows) == 8*atoms-2, (atoms, len(rows))
    assert sorted(widths)[-atoms:] == sorted(n+1 for n in paying), "the payoff ties are the only rows over items"
    assert max(sorted(widths)[:-atoms]) <= max(atoms+1, 3), "every other row is over three auxiliaries or the mean row"
    assert sum(widths) <= sum(paying)+3*len(rows)+2*atoms


def test_a_book_is_charged_on_its_own_outcomes_not_a_reference_books():
    """Two items with the same mean and reserve and different spreads: a contract of each is charged its own deviation.

    Before, one reference direction per group set the charge of every book of it (a long butterfly's, 5x too small for
    other books): now ``[n, 0]`` and ``[0, n]`` differ, a mix nets where its outcomes offset, and the model maximizes the
    scorer's charged value over every book of the group.
    """
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    group = _five_point_group(capacity=12)
    program = _kelly_program([group], fraction=.5)
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-8})
    charge = lambda book: scorer.value([book])["utility"]["exact_charges"][0]
    for book, spread in (([4, 0], 38.4), ([0, 4], 55.2)):
        assert scorer.value([book])["utility"]["dispersion"] == pytest.approx([1.25*spread*4])
        assert charge(book) == pytest.approx(2.*(1.25*spread*4)**2/(2.*10000.))
    mixed = [4, 4]   # profit 36, 120, 90, 0, -90: its own deviation, not the sum of the two
    assert scorer.value([mixed])["utility"]["dispersion"] == pytest.approx(
        [_point_spread([.2]*5, [4*a+4*b for a, b in zip(*[[30., 30., 30., 30., -90.], [-90., 90., 60., -30., 0.]])])])
    assert scorer.value([mixed])["utility"]["dispersion"][0] < 1.25*4*(38.4+55.2)
    selection = TransportPortfolioSolve("kelly", _kelly_params()).run(None, program)["selection"]
    best = max(scorer.value([[a, b]])["value"] for a in range(13) for b in range(13))
    assert scorer.value(selection["quantities"])["value"] >= best-1e-3
    assert selection["value"] == pytest.approx(scorer.value(selection["quantities"])["value"], abs=1e-6)


def test_a_book_of_offsetting_legs_records_no_ratio_from_float_noise():
    """Two legs whose payoffs cancel to float noise (1e-13 relative) have an sd and an M of ~1e-11: the record gives
    them no ratio and no effective fraction (their quotient would be arbitrary), while a real book keeps both."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    group = _five_point_group(profits=((30., 30., 30., 30., -90.), (-30.*(1.+1e-13), -30.*(1.+1e-13), -30.*(1.+1e-13),
                                                                     -30.*(1.+1e-13), 90.*(1.+1e-13))))
    scorer = TransportActionScore(_kelly_program([group], fraction=.5), {"parity_tolerance": 1e-8})
    noise = scorer.value([[3, 3]])["utility"]["book"]
    assert 0. < noise["sd"] < 1e-9 and 0. < noise["dispersion"] < 1e-9, noise
    assert noise["ratio"] is None and noise["effective_fraction"] is None
    real = scorer.value([[3, 0]])["utility"]["book"]
    assert real["ratio"] is not None and real["effective_fraction"] == pytest.approx(.5*real["ratio"]**2)


def test_a_recorded_book_differing_in_the_last_bits_replays_but_a_forged_one_refuses():
    """``book`` and ``group_sd`` are records a host orders its own way: compared to a relative 1e-9 and by type, so a
    last-bit difference replays, while a materially different ratio, a wrong type or a missing key refuses (a forged
    record must not reach the saved row)."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params = _kelly_params()
    program = _kelly_program([_five_point_group(capacity=12)], fraction=.5)
    solved = TransportPortfolioSolve("solve", params).run(None, program)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in solved["certificates"]]
    claimed = {k: v for k, v in solved.items() if k != "certificates"}
    node = TransportPortfolioSolve("replay", params)
    assert node._recorded(program, claimed, certificates)["utility"] == solved["utility"]

    def with_record(**changes):
        utility = {**claimed["utility"], **changes}
        return {**claimed, "utility": utility}
    book, group_sd = claimed["utility"]["book"], claimed["utility"]["group_sd"]
    nudged = with_record(book={**book, "sd": book["sd"]*(1.+1e-12), "ratio": book["ratio"]*(1.-1e-12)},
                         group_sd=[x*(1.+1e-12) for x in group_sd])
    assert node._recorded(program, nudged, certificates)["quantities"] == solved["quantities"]
    forged = {"book ratio": with_record(book={**book, "ratio": book["ratio"]*1.01}),
              "book effective fraction": with_record(book={**book, "effective_fraction": book["effective_fraction"]*2.}),
              "book none": with_record(book={**book, "ratio": None}),
              "book type": with_record(book={**book, "sd": str(book["sd"])}),
              "book key": with_record(book={k: v for k, v in book.items() if k != "sd"}),
              "book nan": with_record(book={**book, "sd": float("nan")}),
              "group_sd value": with_record(group_sd=[x*1.01 for x in group_sd]),
              "group_sd length": with_record(group_sd=[*group_sd, 0.]),
              "missing book": {**claimed, "utility": {k: v for k, v in claimed["utility"].items() if k != "book"}},
              "changed charge": with_record(exact=claimed["utility"]["exact"]+1.)}
    for name, record in forged.items():
        with pytest.raises(ValueError, match="audit differs: utility|not JSON compliant"):   # a nan is refused earlier
            node._recorded(program, record, certificates)
            pytest.fail(name)


def test_a_names_groups_are_charged_on_the_sum_of_their_dispersions():
    """Two groups of one name: charge = gamma x (S_1 + S_2)^2 / (2 w0); two names: the sum of the squares."""
    from dskit.pipeline.libs.pyomo import TransportActionScore

    a, b = _loss_bet("a", .1), _loss_bet("b", .3)
    s_a, s_b = 3.*_spread_per_contract(a), 5.*_spread_per_contract(b)
    for names, expected in (({"a": "n", "b": "n"}, ((s_a+s_b)**2,)), ({"a": "x", "b": "y"}, (s_a**2, s_b**2))):
        scorer = TransportActionScore(_kelly_program([a, b], fraction=.5, aggregate=names), {"parity_tolerance": 1e-8})
        utility = scorer.value([[3], [5]])["utility"]
        assert utility["exact_charges"] == pytest.approx([2.*c/(2.*10000.) for c in expected])
        assert utility["dispersion"] == pytest.approx([s_a, s_b]) and utility["charge_names"] == sorted(set(names.values()))


def test_the_screen_is_recorded_as_a_decision_field():
    """The last screen's size is data on the solver (a caller records it), not only a log line."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _kelly_program([_bet_group("a"), _bet_group("b", p=.5)], fraction=.5)
    node = TransportPortfolioSolve("lp", {**_kelly_params(), "group_screen": "lp"})
    node.run(None, program)
    assert node.last_screen == {"rule": "lp", "candidates": 2, "kept": 1, "screened": 1, "fallback": None}
    node = TransportPortfolioSolve("none", _kelly_params())
    node.run(None, program)
    assert node.last_screen == {"rule": "none", "candidates": 2, "kept": 2, "screened": 0, "fallback": None}


def test_a_joint_scenario_shrinks_correlated_books_together():
    """Two bets that lose together in one joint scenario are each sized smaller than when only one of them is in it."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    a, b = _bet_group("a", loss=150.), _bet_group("b", loss=150.)   # mean 77.5 on a reserve of 50
    quiet = TransportPortfolioSolve("kelly", _kelly_params()).run(None, _kelly_program([a, b], fraction=.5))["selection"]
    crash = {"id": "market:-0.1", "weight": .1, "terms": {"a": [-200.], "b": [-200.]}}
    scenarios = [{**QUIET, "weight": .9}, crash]
    together = TransportPortfolioSolve("kelly", _kelly_params()).run(
        None, _kelly_program([a, b], fraction=.5, joint=scenarios))["selection"]
    only_a = TransportPortfolioSolve("kelly", _kelly_params()).run(None, _kelly_program(
        [a, b], fraction=.5, joint=[scenarios[0], {**crash, "terms": {"a": [-200.]}}]))["selection"]
    # Two identical names: the charge lines are linear between knots, so how a total splits between them is a tie the
    # solver breaks either way; the per-name size is the average.
    q_quiet = sum(q[0] for q in quiet["quantities"])/2.
    assert q_quiet > 0
    (q_a, q_b), (q_a_only, q_b_only) = (q[0] for q in together["quantities"]), (q[0] for q in only_a["quantities"])
    assert (q_a+q_b)/2. < q_a_only < q_quiet, "the shared crash shrinks a more than a crash of its own"
    assert q_b_only >= q_quiet, "a book the crash does not reach keeps (at least) its quiet size"
    assert together["utility"]["wealth"]["market:-0.1"] == pytest.approx(10000.+77.5*(q_a+q_b)-200.*(q_a+q_b))


@pytest.mark.parametrize("screen", ["none", "lp"])
def test_derived_and_recorded_price_utility_actions_as_this_host_does(screen):
    """A foreign action file is re-valued by the same envelope and charges; the recorded route replays it; a floor breach refuses."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportActionScore, TransportPortfolioSolve

    params = {**_kelly_params(), "group_screen": screen}
    crash = {"id": "m", "weight": .03, "terms": {"a": [-400.], "b": [-400.]}}
    program = _kelly_program([_bet_group("a"), _bet_group("b", p=.5)], fraction=.5,
                             joint=[{**QUIET, "weight": .97}, crash])
    derived, solved = _foreign(program, params)
    assert derived["selection"]["quantities"] == solved["quantities"] and solved["quantities"][0][0] > 0
    assert derived["selection"]["value"] == solved["value"]
    assert derived["selection"]["utility"] == solved["utility"]
    scored = TransportActionScore(program, {"parity_tolerance": 1e-5}).evaluate(solved["quantities"])
    assert scored["value"] == solved["value"] and scored["utility"] == solved["utility"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in solved["certificates"]]
    claimed = {k: v for k, v in solved.items() if k != "certificates"}
    node = TransportPortfolioSolve("replay", params)
    assert node._recorded(program, claimed, certificates)["utility"] == solved["utility"]
    forged = {**claimed, "utility": {**claimed["utility"], "exact": claimed["utility"]["exact"]+1.}}
    with pytest.raises(ValueError, match="audit differs: utility"):
        node._recorded(program, forged, certificates)
    without = {k: v for k, v in claimed.items() if k != "utility"}
    with pytest.raises(ValueError, match="utility differs"):
        node._recorded(program, without, certificates)

    def too_many(actions):
        actions["primary_quantities"][0][0] = 400
    with pytest.raises(RecordedCheckRefusal):
        _foreign(program, params, too_many)


def test_derived_and_recorded_value_a_foreign_book_by_its_own_dispersion_charge():
    """A foreign action is charged on its own outcomes by the same epigraph's value: the solved book's exact charge is
    the hand deviation, and a different book of equal reserve and mean (so the old reserve-based charge could not tell
    them apart) is valued differently, so its claimed objective is refused."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportActionScore

    program = _kelly_program([_five_point_group()], fraction=.5)
    params = _kelly_params()
    derived, solved = _foreign(program, params)
    a, b = solved["quantities"][0]
    hand = _point_spread([.2]*5, [30.*a-90.*b, 30.*a+90.*b, 30.*a+60.*b, 30.*a-30.*b, -90.*a])
    assert derived["selection"]["utility"]["dispersion"] == pytest.approx([hand])
    assert derived["selection"]["utility"]["exact_charges"] == pytest.approx([2.*hand**2/(2.*10000.)])
    assert derived["selection"]["utility"] == solved["utility"] and derived["selection"]["value"] == solved["value"]
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-8})
    other = [[a+b, 0]]
    assert scorer.value(other)["utility"]["dispersion"] != pytest.approx([hand], rel=1e-3), "a different book, its own charge"

    def swap(actions):
        actions["primary_quantities"][0] = other[0]
    with pytest.raises(RecordedCheckRefusal):
        _foreign(program, params, swap)


@pytest.mark.parametrize("change", [
    lambda u: u.update(w0=0.),
    lambda u: u.update(gamma=.5),
    lambda u: u.update(n_tangents=1),
    lambda u: u.update(n_tangents=32.),
    lambda u: u.update(core=1.),
    lambda u: u.update(core=float("inf")),
    lambda u: u.update(wealth_lo=0.),
    lambda u: u.update(wealth_lo=10000.),
    lambda u: u.update(aggregate={}),
    lambda u: u.update(aggregate={"g": ""}),
    lambda u: u.update(aggregate={"g": "n", "x": "n"}),
    lambda u: u.update(aggregate=None),
    lambda u: u.update(dispersion=.1),
    lambda u: u.update(joint=[]),
    lambda u: u.update(joint=[{**QUIET, "weight": .5}]),
    lambda u: u.update(joint=[{**QUIET, "weight": .5}, {"id": "m", "weight": .5, "terms": {"x": [1.]}}]),
    lambda u: u.update(joint=[{**QUIET, "weight": .5}, {"id": "m", "weight": .5, "terms": {"g": [1., 1.]}}]),
    lambda u: u.update(joint=[{**QUIET, "weight": .5}, {"id": "", "weight": .5, "terms": {"g": [1.]}}]),
    lambda u: u.update(joint=[{**QUIET, "weight": .5}, {**QUIET, "weight": .5}]),
    lambda u: u.update(joint=[{**QUIET, "terms": None}]),
    lambda u: u.update(joint=[{"id": "m", "weight": 1., "terms": {"g": [1.]}, "upper": 1.}]),
    lambda u: u.update(marginal_weight=1.),
    lambda u: u.update(extra=1),
    lambda u: u.pop("joint"),
])
def test_the_utility_block_refuses_bad_keys(change):
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _kelly_program([_bet_group()])
    change(program["utility"])
    with pytest.raises(ValueError):
        TransportActionScore(program, {})


@pytest.mark.parametrize("edit", [
    lambda g: g.update(radius=.1),
    lambda g: g.update(risk_charge={"measure": "mad", "price": .5}),
])
def test_the_utility_block_refuses_a_radius_or_a_priced_charge(edit):
    from dskit.pipeline.libs.pyomo import TransportActionScore

    program = _kelly_program([_bet_group()])
    edit(program["groups"][0])
    with pytest.raises(ValueError, match="radius 0 and no priced risk charge"):
        TransportActionScore(program, {})


def test_a_program_without_the_utility_block_is_scored_and_solved_as_before():
    """The scorer and the solver add nothing for a plain program: no utility key, the dollar value."""
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    program = {"groups": [_bet_group(capacity=4)], "caps": [{"groups": ["g"], "upper": 10000.}]}
    scored = TransportActionScore(program, {}).value([[2]])
    assert "utility" not in scored and scored["value"] == pytest.approx(2*(100.-.15*500.))
    selection = TransportPortfolioSolve("plain", _kelly_params()).run(None, program)["selection"]
    assert "utility" not in selection and selection["quantities"] == [[4]]


def test_the_lp_screen_is_allowed_under_a_utility_and_drops_only_standalone_losers():
    """With ``lp`` a losing book is screened out before the utility sees it, as with joint rows: a hedge it would have
    bought is lost (the documented restriction); a winner's stake is unchanged by the screen."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    crash = {"id": "m", "weight": .05, "terms": {"a": [-400.], "hedge": [600.]}}
    hedge = {**_bet_group("hedge", p=.5, credit=-20., loss=0., capacity=50), "reserve_rows": [[20.]]}
    program = _kelly_program([_bet_group("a"), hedge], fraction=.5, joint=[{**QUIET, "weight": .95}, crash])
    plain = TransportPortfolioSolve("none", {**_kelly_params(), "group_screen": "none"}).run(None, program)["selection"]
    screened = TransportPortfolioSolve("lp", {**_kelly_params(), "group_screen": "lp"}).run(None, program)["selection"]
    assert plain["quantities"][1][0] > 0, "unscreened, the losing hedge is bought for the crash"
    assert screened["quantities"][1][0] == 0 and screened["certificates"][0]["variables"] < plain["certificates"][0]["variables"]
    assert screened["value"] <= plain["value"], "a restriction, never a gain"
    no_hedge = _kelly_program([_bet_group("a")], fraction=.5, joint=[{**QUIET, "weight": .95}, {**crash, "terms": {"a": [-400.]}}])
    for screen in ("none", "lp"):
        assert TransportPortfolioSolve(screen, {**_kelly_params(), "group_screen": screen}).run(
            None, no_hedge)["selection"]["quantities"] == [screened["quantities"][0]]


def test_a_weak_edge_week_is_not_certified_as_cash_under_a_relative_gap():
    """At a 100-dollar absolute gap a 60-dollar objective certifies cash; at 1 dollar plus 1% the stake is found."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    weak = _bet_group(p=.88, credit=100., loss=500., capacity=30)   # mean 40 a contract
    program = _kelly_program([weak], fraction=.25)
    loose = {"absolute_gap": 100., "relative_gap": 0., "parity_tolerance": 1e-3, "timeout_policy": "return",
             "solver_options": {"threads": 1, "mip_abs_gap": 100., "mip_rel_gap": 0.}}
    tight = {**loose, "absolute_gap": 1., "relative_gap": .01, "solver_options": {"threads": 1, "mip_abs_gap": 1., "mip_rel_gap": .01}}
    exact = max(range(31), key=lambda n: _exact_objective(n, 4., p=.88))
    found = TransportPortfolioSolve("tight", tight).run(None, program)["selection"]
    assert abs(found["quantities"][0][0]-exact) <= 1 and 0 < found["value"] < 100.
    at_loose = TransportPortfolioSolve("loose", loose).run(None, program)["selection"]
    assert at_loose["gap"] <= 100. and at_loose["value"] <= found["value"]
    for fraction in (.25, .5):
        a = TransportPortfolioSolve("f", tight).run(None, _kelly_program([weak], fraction=fraction))["selection"]
        b = TransportPortfolioSolve("f", tight).run(None, _kelly_program([weak], fraction=fraction*2))["selection"]
        assert a["quantities"][0][0] < b["quantities"][0][0], "the fractions stay separated under the tight gap"


def _synthetic_option_week(groups=150, strikes=11, seed=7, pairs=False, edge=1.3):
    """A week shaped like index_options': one group per name, long and short puts and calls per strike, a 13-point grid.

    With ``pairs`` consecutive groups are twins with the same data (the bench gives one of each twin pair no beta).
    """
    import math
    import numpy as np

    rng = np.random.default_rng(seed)
    z = [-3+.5*i for i in range(13)]
    masses = np.diff([0., *(.5*(1+math.erf(v/2**.5)) for v in z[:-1]), 1.])
    masses = (masses/masses.sum()).tolist()
    out = []
    for g in range(groups):
        if pairs and g % 2:
            out.append({**out[-1], "id": f"g{g}"})
            continue
        spot, scale, mult = 100.*math.exp(rng.normal(0., .3)), .05*math.exp(rng.normal(0., .3)), 100.
        grid = [spot*math.exp(v*scale) for v in z]
        implied = [spot*math.exp(v*scale*edge) for v in z]   # the market prices a wider law than the forecast: an edge for shorts
        items = []
        for k in np.linspace(.8, 1.2, strikes):
            strike = round(spot*k, 2)
            for right in ("put", "call"):
                fair = sum(m*max((strike-s) if right == "put" else (s-strike), 0.) for m, s in zip(masses, implied))
                for sign in (1, -1):
                    items.append({"right": right, "strike": strike, "sign": sign,
                                  "price": fair*(1.+.08*sign)+.02*sign})   # buy at the ask, sell at the bid
        credit = [-i["sign"]*i["price"]*mult-.65 for i in items]
        losses = [[-i["sign"]*mult*max((i["strike"]-s) if i["right"] == "put" else (s-i["strike"]), 0.) for i in items]
                  for s in grid]
        reserves = [[-i["sign"]*mult*max((i["strike"]-s) if i["right"] == "put" else (s-i["strike"]), 0.)-c
                     for i, c in zip(items, credit)] for s in [0., *sorted({i["strike"] for i in items})]]
        reserves.append([-c for c in credit])
        physical = {}
        for j, i in enumerate(items):
            physical.setdefault((i["right"], i["strike"]), []).append(j)
        out.append({"id": f"g{g}", "grid": grid, "masses": masses, "radius": 0., "scale": spot, "credit": credit,
                    "losses": losses, "capacity": [10]*len(items), "exclusive": list(physical.values()),
                    "reserve_rows": reserves,
                    "linear_rows": [{"coefficients": [-i["sign"] if i["right"] == "call" else 0. for i in items],
                                     "upper": 0.}], "items": items})
    return out


#: The bench's market-move grid and weights: sixteen moves and the quiet cell, shaped like a Student t over a month.
BENCH_MOVES = {-.15: .006, -.125: .008, -.1: .014, -.075: .025, -.05: .05, -.035: .055, -.02: .07, -.01: .08,
               .01: .08, .02: .07, .035: .055, .05: .05, .075: .025, .1: .014, .125: .008, .15: .006}


def _bench_utility(groups, betas, w0, gamma, n_tangents):
    """The joint scenarios of a bench week: each move's profit deviation per contract, every name at beta times the move."""
    import math

    def loss_at(item, spot):
        return -item["sign"]*100.*max((item["strike"]-spot) if item["right"] == "put" else (spot-item["strike"]), 0.)
    joint = [{"id": "market:0", "weight": 1.-sum(BENCH_MOVES.values()), "terms": {}}]
    for move, weight in BENCH_MOVES.items():
        terms = {}
        for g, beta in zip(groups, betas):
            if beta:
                shocked = g["scale"]*(1.+beta*move)
                terms[g["id"]] = [loss_at(i, g["scale"])-loss_at(i, shocked) for i in g["items"]]
        joint.append({"id": f"market:{move}", "weight": weight, "terms": terms})
    return {"w0": w0, "gamma": gamma, "n_tangents": n_tangents, "core": 2., "wealth_lo": .01*w0,
            "aggregate": {g["id"]: g["id"] for g in groups}, "joint": joint}


def test_kelly_sizing_on_a_realistic_synthetic_week():
    """Model size, time and the f ordering of one Kelly week at index_options' scale; set DSKIT_KELLY_BENCH=<groups>.

    DSKIT_KELLY_ITEMS (strikes per group, items are 4x), DSKIT_KELLY_TANGENTS, DSKIT_KELLY_FRACTIONS (comma list),
    DSKIT_KELLY_SCREEN (none or lp), DSKIT_KELLY_DOLLAR=1 to time the dollar objective on the same week first,
    DSKIT_KELLY_EDGE (the market's implied scale over the forecast's, 1.1: a 10% edge for shorts).
    """
    import os
    import time
    import numpy as np
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    if not os.environ.get("DSKIT_KELLY_BENCH"):
        pytest.skip("set DSKIT_KELLY_BENCH=<groups> to run the sizing benchmark")
    edge = float(os.environ.get("DSKIT_KELLY_EDGE", "1.1"))
    groups = _synthetic_option_week(int(os.environ["DSKIT_KELLY_BENCH"]), int(os.environ.get("DSKIT_KELLY_ITEMS", "11")),
                                    pairs=True, edge=edge)
    n_tangents = int(os.environ.get("DSKIT_KELLY_TANGENTS", "32"))
    w0, rng = 10000., np.random.default_rng(1)
    betas = [0. if g % 2 == 0 else float(rng.normal(1.1, .2)) for g in range(len(groups))]   # even twins: no market
    params = {"absolute_gap": 1., "relative_gap": .01, "parity_tolerance": 1e-3, "timeout_policy": "return",
              "solver_options": {"threads": 1, "time_limit": 900, "mip_abs_gap": 1., "mip_rel_gap": .01},
              "group_screen": os.environ.get("DSKIT_KELLY_SCREEN", "none")}
    plain = [{k: v for k, v in g.items() if k != "items"} for g in groups]
    caps = [{"groups": [g["id"] for g in groups], "upper": .95*w0}]
    lines = []
    if os.environ.get("DSKIT_KELLY_DOLLAR"):
        start = time.perf_counter()
        dollar = TransportPortfolioSolve("dollar", params).run(None, {"groups": plain, "caps": caps})["selection"]
        lines.append(f"dollar objective: run {time.perf_counter()-start:.1f}s "
                     f"{'TIMEOUT' if 'timeout' in dollar else 'optimal'} contracts="
                     f"{sum(sum(q) for q in (dollar.get('candidate') or dollar)['quantities'])}")
    fractions = os.environ.get("DSKIT_KELLY_FRACTIONS", ".25,.5,1")
    for fraction in (float(f) for f in fractions.split(",") if fractions != "none"):
        program = {"groups": plain, "caps": caps,
                   "utility": _bench_utility(groups, betas, w0, 1./fraction, n_tangents)}
        node = TransportPortfolioSolve("bench", params)
        start = time.perf_counter()
        model = node.build_model(program, params)
        built = time.perf_counter()-start
        rows = sum(1 for _ in model.component_data_objects(__import__("pyomo.environ", fromlist=["Constraint"]).Constraint, active=True))
        start = time.perf_counter()
        selection = node.run(None, program)["selection"]
        solved = time.perf_counter()-start
        timed_out = "timeout" in selection
        chosen = (selection["candidate"] or {}) if timed_out else selection
        certificate = (selection["certificates"] if timed_out else chosen["certificates"])[0]
        quantities = chosen.get("quantities", [[0]*len(g["capacity"]) for g in groups])
        stakes = [sum(q) for q in quantities]
        independent, market = stakes[0::2], stakes[1::2]
        reserves = chosen.get("reserves", [0.]*len(groups))
        reserve = sum(reserves)
        lines.append(
            f"f={fraction}: build {built:.1f}s run {solved:.1f}s solver {certificate['seconds']:.1f}s rows={rows} "
            f"variables={certificate['variables']} {'TIMEOUT' if timed_out else certificate['termination']} "
            f"objective={chosen.get('value', float('nan')):.1f} bound={chosen.get('bound') or float('nan'):.1f} "
            f"gap={chosen.get('gap') or float('nan'):.2f} books={sum(1 for s in stakes if s)} contracts={sum(stakes)} "
            f"reserve={reserve:.0f} of cap {caps[0]['upper']:.0f} ({reserve/caps[0]['upper']:.0%}) "
            f"independent twins {sum(independent)} contracts, reserve {sum(reserves[0::2]):.0f} vs market twins {sum(market)} contracts, "
            f"reserve {sum(reserves[1::2]):.0f} (twin pairs where the market twin reserves less: "
            f"{sum(a > b for a, b in zip(reserves[0::2], reserves[1::2]))}, more: {sum(a < b for a, b in zip(reserves[0::2], reserves[1::2]))}) "
            f"wealth_min={chosen.get('utility', {}).get('wealth_min', float('nan')):.0f} "
            f"exact={chosen.get('utility', {}).get('exact', float('nan')):.1f}")
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576.
    print("\nKELLY BENCH groups=%d items/group=%d tangents=%d screen=%s edge=%.2f peak_rss=%.2fGB\n  " % (
        len(groups), len(groups[0]["capacity"]), n_tangents, params["group_screen"], edge, peak)+"\n  ".join(lines))
    assert not any("TIMEOUT" in line for line in lines), "a week did not certify within the time limit"


def _costly_pair_group(key="g"):
    """Items 0 and 1 are a long/short pair at one strike whose round trip costs 2 (holding both only wastes cash);
    item 2 is a profitable short bet (+100 with probability .9, -400 otherwise)."""
    return {"id": key, "grid": [0., 1.], "masses": [.9, .1], "radius": 0., "scale": 1., "credit": [80., -82., 100.],
            "losses": [[0., 0., 0.], [500., -500., 500.]], "capacity": [50, 50, 30], "exclusive": [[0, 1]],
            "reserve_rows": [[-80., 82., -100.], [420., -418., 400.]], "linear_rows": []}


def _pair_incumbent(program, params):
    """A real solve of ``program`` with the costly pair fixed at 3 and 1: a valid incumbent inside the solver's gap.

    Its certificate carries the bound of the real unrestricted solve, as a solver stopped on its gap would.
    """
    from dskit.pipeline.libs.pyomo import SolveRecord, TransportPortfolioSolve

    best = TransportPortfolioSolve("best", params).run(None, program)["selection"]
    assert not all(best["quantities"][0][:2]), "the unrestricted optimum does not hold the pair"
    node = TransportPortfolioSolve("pair", params)
    model = node.build_model(program, params)
    assert node._redundant == {(0, 0)}, "the pair is provably costly: cleaned, not constrained"
    model.x[0, 0].fix(3)
    model.x[0, 1].fix(1)
    solver = node._resolve_solver()
    results = node._solve(solver, model)
    held = node._build_solve_record(solver, model, results, "appsi_highs", 0.)
    bound = max(held.objective, best["model_value"])
    node.solve_record = type(held)(**{**held.to_obj(), "bound": bound, "gap": SolveRecord._gap(held.objective, bound),
                                       "binding": ()})
    return node, model, results, best


@pytest.mark.parametrize("fraction", [.25, 1.])
def test_a_valid_utility_incumbent_holding_a_costly_pair_is_cleaned_not_refused(fraction):
    """The pair is removed and the result accepted. A utility model's ``profit`` reads the stale ``U`` variables, so the
    cleanup's dollar gain cannot equal its change; the check reads the model's own (none) and the audit values the rest."""
    program = _kelly_program([_costly_pair_group()], fraction=fraction, n_tangents=32)
    params = {**_kelly_params(), "absolute_gap": 1000., "solver_options": {"threads": 1, "mip_abs_gap": 1e-6}}
    node, model, results, best = _pair_incumbent(program, params)
    chosen = node.extract(model, results)["selection"]
    cleanup = chosen["canonicalization"]["primary"]
    assert cleanup["removed_contracts"] == 2 and cleanup["profit_gain"] == pytest.approx(2.)
    assert cleanup["pairs"] == [{"group": "g", "pair": [0, 1], "matched_quantity": 1}]
    assert chosen["primary_quantities"][0][:2] == [2, 0] == chosen["quantities"][0][:2]
    assert chosen["utility"]["exact"] > 0 and chosen["value"] <= best["value"]+1e-6


def test_a_utility_cleanup_is_replayed_by_the_recorded_route_and_a_forged_model_value_refuses():
    """The recorded route keeps its gain check, read the same way: a forged ``model_value`` is refused."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _kelly_program([_costly_pair_group()], fraction=.25, n_tangents=32)
    params = {**_kelly_params(), "absolute_gap": 1000., "solver_options": {"threads": 1, "mip_abs_gap": 1e-6}}
    node, model, results, best = _pair_incumbent(program, params)
    selection = node.extract(model, results)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection["certificates"]]
    claimed = {k: v for k, v in selection.items() if k != "certificates"}
    assert TransportPortfolioSolve("replay", params)._recorded(program, claimed, certificates)["quantities"] \
        == selection["quantities"]
    forged = {**claimed, "model_value": claimed["model_value"]+1.}
    with pytest.raises(ValueError, match="recorded primary valuation"):
        TransportPortfolioSolve("replay", params)._recorded(program, forged, certificates)


def _raising_solver(node, monkeypatch):
    class Appsi:
        def solve(self, model):
            raise RuntimeError("appsi: the fixed actions are infeasible")
    monkeypatch.setattr(node, "_resolve_solver", lambda: Appsi())


def test_price_duals_converts_an_appsi_error_only_for_a_utility_program(monkeypatch):
    """A utility program's foreign actions may be unpriceable: that is a typed refusal. A dollar program keeps the
    solver's own RuntimeError, as before the utility objective existed."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    dollar = {"groups": [_bet_group(capacity=4)], "caps": [{"groups": ["g"], "upper": 10000.}]}
    for program, converted in ((_kelly_program([_bet_group(capacity=4)]), True), (dollar, False)):
        node = TransportPortfolioSolve("price", _kelly_params())
        model = node.build_model(program, node.params)
        _raising_solver(node, monkeypatch)
        if converted:
            with pytest.raises(RecordedCheckRefusal) as caught:
                node._price_duals(model)
            assert (caught.value.check, caught.value.category) == ("dual_pricing", "pricing")
        else:
            with pytest.raises(RuntimeError, match="infeasible"):
                node._price_duals(model)

def test_the_core_error_matches_gamma_delta_squared_over_eight_only_for_log_utility():
    """``gamma delta^2 / 8`` per log-wealth spacing is the log-utility error; CRRA with gamma > 1 is worse, not uniform.

    Measured (ADR-0299), 32 knots, core 2, on 10,000: gamma 1 equals the formula (at most 1.0x), gamma 2 is 0.9x to 1.9x
    and gamma 4 is 3.3x to 6.5x it, by how far the range reaches above the core (1.3 to 20 w0).
    """
    import math
    from dskit.pipeline.libs.pyomo import _TangentEnvelope

    delta = 2.*math.log(2.)/31
    ratios = {}
    for gamma in (1., 2., 4.):
        for reach in (1.3, 20.):
            envelope = _TangentEnvelope(10000., gamma, 100., reach*10000., 32, 2.)
            ratios[gamma, reach] = envelope.core_error/(gamma*delta*delta/8.)
    assert ratios[1., 20.] == pytest.approx(1., abs=.02) and ratios[1., 1.3] < 1.
    assert 1.5 < ratios[2., 20.] < 2.5 and .8 < ratios[2., 1.3] < 1.1
    assert 3. < ratios[4., 1.3] < 3.6 and 6. < ratios[4., 20.] < 7.
    assert ratios[4., 20.] > ratios[2., 20.] > ratios[1., 20.], "the error grows faster than gamma"


# --- the utility solve strategy: relax, search the support, certify on the reduced-cost-fixed program (ADR-0299) ------

def _strategy_params(strategy, **extra):
    return {**_kelly_params(), "utility_solve": strategy, "timeout_policy": "return",
            "solver_options": {"mip_abs_gap": 1e-9, "mip_rel_gap": 0., "threads": 1, "time_limit": 60}, **extra}


def test_relax_fix_finds_the_direct_optimum_with_a_bound_valid_for_the_whole_program():
    """Two bets and a losing hedge: the strategy's selection matches the direct solve and its bound covers it."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    crash = {"id": "m", "weight": .05, "terms": {"a": [-250.], "b": [-250.], "hedge": [600.]}}
    hedge = {**_bet_group("hedge", p=.5, credit=-20., loss=0., capacity=50), "reserve_rows": [[20.]]}
    program = _kelly_program([_bet_group("a"), _bet_group("b"), hedge], fraction=.5,
                             joint=[{**QUIET, "weight": .95}, crash])
    direct = TransportPortfolioSolve("direct", _strategy_params("direct")).run(None, program)["selection"]
    fixed = TransportPortfolioSolve("relax", _strategy_params("relax_fix")).run(None, program)["selection"]
    assert "timeout" not in direct and "timeout" not in fixed
    assert fixed["quantities"] == direct["quantities"] and fixed["value"] == pytest.approx(direct["value"])
    assert fixed["certificates"][0]["bound"] >= direct["value"]-1e-6, "the relaxation bound holds for every integer point"
    assert fixed["certificates"][0]["bound"] <= direct["certificates"][0]["bound"]+1e-6, "and is no looser than HiGHS's own"
    assert fixed["certificates"][0]["gap"] == pytest.approx(
        abs(fixed["value"]-fixed["certificates"][0]["bound"])/abs(fixed["value"]))
    assert fixed["certificates"][0]["variables"] == direct["certificates"][0]["variables"], "the model is the same model"
    assert fixed["certificates"][0]["constraints"] == direct["certificates"][0]["constraints"]


def test_relax_fix_reads_reduced_costs_with_the_sign_that_bounds_a_forced_action():
    """For a relaxed action at zero, forcing one contract of it costs at most its reduced cost: the fixing rule's LP fact."""
    from pyomo.environ import value
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _kelly_program([_bet_group("a"), _bet_group("b", p=.5)], fraction=.5)
    node = TransportPortfolioSolve("relax", _strategy_params("relax_fix"))
    model = node.build_model(program, node.params)
    solver = node._resolve_solver()
    bound, stakes, costs = node._relaxation(solver, model, 60)
    assert stakes[1, 0] == 0. and stakes[0, 0] > 0 and costs[1, 0] < 0, "the losing bet is out of the relaxed optimum"
    assert model.x[0, 0].is_integer() and model.x[1, 0].is_integer(), "the domains are restored"
    forced = node.build_model(program, node.params)
    forced.x[1, 0].setlb(1)
    forced_bound, _stakes, _costs = node._relaxation(node._resolve_solver(), forced, 60)
    assert forced_bound <= bound+costs[1, 0]+1e-6, "one forced contract loses at least the reduced cost"


def _hedged_program():
    crash = {"id": "m", "weight": .05, "terms": {"a": [-250.], "b": [-250.], "hedge": [600.]}}
    hedge = {**_bet_group("hedge", p=.5, credit=-20., loss=0., capacity=50), "reserve_rows": [[20.]]}
    return _kelly_program([_bet_group("a"), _bet_group("b"), hedge], fraction=.5, joint=[{**QUIET, "weight": .95}, crash])


def test_a_failed_relaxation_records_a_timeout_with_its_reason_and_never_solves_directly(monkeypatch):
    """The direct solve never finishes on a real week (ADR-0299 speed amendment): a relaxation that fails is a skipped
    week whose certificate names the reason, not a fall back to it. Outside `return` mode the failure is refused."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _kelly_program([_bet_group("a")], fraction=.5)
    solves = []
    monkeypatch.setattr(TransportPortfolioSolve, "_relaxation", lambda self, solver, model, limit: None)
    original = TransportPortfolioSolve._solve_once
    monkeypatch.setattr(TransportPortfolioSolve, "_solve_once",
                        lambda self, *a, **k: solves.append(1) or original(self, *a, **k))
    selection = TransportPortfolioSolve("relax", _strategy_params("relax_fix")).run(None, program)["selection"]
    assert selection["timeout"] == "no_incumbent" and selection["candidate"] is None and not solves
    certificate = selection["certificates"][0]
    assert (certificate["strategy_outcome"], certificate["bound_source"]) == ("relaxation_failed", "none")
    assert certificate["termination"] == "maxTimeLimit" and certificate["objective"] is None
    replayed = TransportPortfolioSolve("replay", _strategy_params("relax_fix"))._recorded(
        program, {k: v for k, v in selection.items() if k != "certificates"}, selection["certificates"])
    assert replayed["timeout"] == "no_incumbent"
    with pytest.raises(ValueError, match="relaxation"):
        TransportPortfolioSolve("raise", {**_strategy_params("relax_fix"), "timeout_policy": "raise"}).run(None, program)


def test_the_certificate_says_how_the_week_was_decided_and_where_its_bound_came_from(monkeypatch):
    """`strategy_outcome` and `bound_source` are explicit (the termination labels stay as they were): certified
    against the relaxation, certified by a solve with reduced-cost fixing, declined, or the direct path. A dollar
    program's certificate has neither field."""
    from dskit.pipeline.libs.pyomo import SolveRecord, TransportPortfolioSolve

    program = _hedged_program()
    seen = {}
    loose = TransportPortfolioSolve("loose", _strategy_params("relax_fix", absolute_gap=1e6)).run(None, program)["selection"]
    seen["loose"] = loose["certificates"][0]
    tight = _strategy_params("relax_fix", absolute_gap=1e-9, relative_gap=0.)
    seen["certified"] = TransportPortfolioSolve("tight", tight).run(None, program)["selection"]["certificates"][0]
    seen["direct"] = TransportPortfolioSolve("direct", _strategy_params("direct")).run(None, program)["selection"]["certificates"][0]
    monkeypatch.setattr(TransportPortfolioSolve, "UTILITY_CERTIFY_ACTIONS", 0)
    declined = TransportPortfolioSolve("declined", tight).run(None, program)["selection"]
    assert declined["timeout"] == "gap"
    seen["declined"] = declined["certificates"][0]
    got = {k: (c["strategy_outcome"], c["bound_source"]) for k, c in seen.items()}
    assert got == {"loose": ("relaxation_certified", "relaxation"), "certified": ("certified", "certification"),
                   "direct": ("direct", "solver"), "declined": ("declined", "relaxation")}, got
    assert seen["declined"]["termination"] == "maxTimeLimit" and seen["loose"]["termination"] == "optimal"
    plain = {"groups": [_bet_group(capacity=4)], "caps": [{"groups": ["g"], "upper": 10000.}]}
    dollar = TransportPortfolioSolve("plain", _strategy_params("relax_fix")).run(None, plain)["selection"]["certificates"][0]
    assert set(dollar) == set(SolveRecord.field_names()), "a dollar certificate is unchanged"


def test_the_support_and_certification_solves_run_with_tight_internal_gaps_not_the_documents(monkeypatch):
    """The document's gap is the acceptance test; the search and the certification solves stop at a stated small gap
    (the support solve at the document's 5% gap stopped early, costing value), and the options are restored."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _hedged_program()
    params = _strategy_params("relax_fix", absolute_gap=1e-9, relative_gap=0.)
    params["solver_options"] = {**params["solver_options"], "mip_rel_gap": .05, "mip_abs_gap": 1.}
    seen, original = [], TransportPortfolioSolve._solve_once

    def spy(self, solver, model, time_limit=None):
        seen.append((solver.options["mip_rel_gap"], solver.options["mip_abs_gap"], "mip_dual_bound" in solver.options))
        return original(self, solver, model, time_limit)
    monkeypatch.setattr(TransportPortfolioSolve, "_solve_once", spy)
    node = TransportPortfolioSolve("gaps", params)
    node.run(None, program)
    assert len(seen) == 2 and seen[1][2] and not seen[0][2], "a support search, then a certification"
    for rel, absolute, _bound in seen:
        assert rel == TransportPortfolioSolve.UTILITY_SEARCH_REL_GAP <= 1e-4
        assert absolute == TransportPortfolioSolve.UTILITY_SEARCH_ABS_GAP <= 1e-6


def test_a_certification_that_returns_no_solution_keeps_the_support_incumbent(monkeypatch):
    """In `return` mode a certification solve that ends with no solution must not discard the incumbent the support
    search found: the week keeps it, bounded by the relaxation."""
    from pyomo.environ import Var
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    program = _hedged_program()
    tight = _strategy_params("relax_fix", absolute_gap=1e-9, relative_gap=0.)
    baseline = TransportPortfolioSolve("base", tight).run(None, program)["selection"]
    original = TransportPortfolioSolve._solve_once

    def empty_certification(self, solver, model, time_limit=None):
        result = original(self, solver, model, time_limit)
        if "mip_dual_bound" in solver.options:   # the certification solve: HiGHS finds nothing in time
            model._transport_no_incumbent = True
            for variable in model.component_data_objects(Var):
                variable.set_value(None)
        return result
    monkeypatch.setattr(TransportPortfolioSolve, "_solve_once", empty_certification)
    kept = TransportPortfolioSolve("kept", tight).run(None, program)["selection"]
    candidate = kept["candidate"] if "timeout" in kept else kept
    assert "timeout" not in kept or kept["timeout"] != "no_incumbent", "the support incumbent is kept"
    assert candidate["quantities"] == baseline["quantities"] and sum(map(sum, candidate["quantities"])) > 0
    assert kept["certificates"][0]["objective"] is not None and kept["certificates"][0]["bound"] is not None


def test_a_dollar_program_ignores_the_utility_solve_strategy_and_a_bad_one_refuses():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    plain = {"groups": [_bet_group(capacity=4)], "caps": [{"groups": ["g"], "upper": 10000.}]}
    for strategy in ("relax_fix", "direct"):
        selection = TransportPortfolioSolve("plain", _strategy_params(strategy)).run(None, plain)["selection"]
        assert selection["quantities"] == [[4]]
    assert TransportPortfolioSolve.validate_params({**_kelly_params(), "utility_solve": "warm"})
    assert not TransportPortfolioSolve.validate_params(_kelly_params()), "absent: the default strategy"


def test_the_relax_fix_certificate_bound_is_the_tightest_valid_one():
    """Nothing fixed: the solver's own bound (never above the relaxation); actions fixed: at least the relaxation
    plus the largest fixed reduced cost, the value a solution holding one of them cannot exceed."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    class Model:
        pass

    def record(own, relaxed, outside):
        model = Model()
        model._transport_bound, model._transport_outside = relaxed, outside
        base = TransportPortfolioSolve._build_solve_record
        from dskit.pipeline.libs.pyomo import SolveRecord
        fake = SolveRecord(solver="appsi_highs", status="ok", termination="optimal", objective=10., bound=own,
                           gap=SolveRecord._gap(10., own), seconds=1., variables=1, constraints=1, binding=())
        import dskit.pipeline.libs.pyomo as module
        original = module.PyomoSolve._build_solve_record
        module.PyomoSolve._build_solve_record = staticmethod(lambda *a: fake)
        try:
            return base(None, model, None, "appsi_highs", 1.)
        finally:
            module.PyomoSolve._build_solve_record = original
    assert record(10.5, 12., None).bound == 10.5, "nothing fixed: the solver bounded the whole program"
    assert record(13., 12., None).bound == 12., "never above the relaxation"
    assert record(10.5, 12., 11.4).bound == 11.4, "a fixed action could reach 11.4: that is the bound"
    assert record(10.5, 12., 10.2).bound == 10.5, "the fixed actions reach less than the solver's own bound"
    assert record(10.5, 12., 10.2).gap == pytest.approx(.05)


def test_a_certification_too_large_to_attempt_stops_at_the_support_incumbent_with_the_relaxation_bound(monkeypatch):
    """Above the action limit the strategy declines the certification solve: the support incumbent is returned under the
    relaxation's bound as a timeout envelope when that gap is uncertified, never as a certified optimum."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    crash = {"id": "m", "weight": .05, "terms": {"a": [-250.], "b": [-250.], "hedge": [600.]}}
    hedge = {**_bet_group("hedge", p=.5, credit=-20., loss=0., capacity=50), "reserve_rows": [[20.]]}
    program = _kelly_program([_bet_group("a"), _bet_group("b"), hedge], fraction=.5,
                             joint=[{**QUIET, "weight": .95}, crash])
    full = TransportPortfolioSolve("full", _strategy_params("relax_fix")).run(None, program)["selection"]
    monkeypatch.setattr(TransportPortfolioSolve, "UTILITY_CERTIFY_ACTIONS", 0)
    tight = _strategy_params("relax_fix", absolute_gap=1e-9, relative_gap=0.)
    declined = TransportPortfolioSolve("declined", tight).run(None, program)["selection"]
    assert "timeout" in declined and declined["timeout"] == "gap", "uncertified at a zero allowance: a gap timeout"
    candidate = declined["candidate"]
    assert declined["certificates"][0]["termination"] == "maxTimeLimit"
    assert declined["certificates"][0]["status"] == "aborted"
    assert candidate["bound"] >= full["value"]-1e-6, "the relaxation bounds the whole program"
    assert candidate["value"] <= full["value"]+1e-6
    loose = _strategy_params("relax_fix", absolute_gap=1e6)
    certified = TransportPortfolioSolve("loose", loose).run(None, program)["selection"]
    assert "timeout" not in certified, "within the allowance the support incumbent is certified against the relaxation"
    assert certified["certificates"][0]["bound"] == pytest.approx(candidate["bound"])


def test_transport_portfolio_group_screen_keep_retains_the_largest_relaxed_values():
    """ADR-0301: of the live groups only ``group_screen_keep`` with the largest standalone LP value enter the model."""
    import copy

    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    groups, _caps = _screen_groups(0.)
    twin = {**copy.deepcopy(groups[0]), "id": "twin", "credit": [2.5, -4.]}   # live, a smaller edge than "live"
    groups = [groups[0], twin, groups[1], groups[2]]
    caps = [{"groups": [g["id"] for g in groups], "upper": 12.}]
    bounds = [TransportPortfolioSolve._group_lp_bound(g) for g in groups]
    assert bounds[0] > bounds[1] > 0 >= max(bounds[2:]), "two live groups, the first the better"
    node = TransportPortfolioSolve("keep", {**_screen_params("lp"), "group_screen_keep": 1})
    out = node.run(None, {"groups": groups, "caps": caps})["selection"]
    assert node._active == [0]
    assert node.last_screen == {"rule": "lp", "candidates": 4, "kept": 1, "screened": 3, "fallback": None, "keep": 1}
    assert out["quantities"][1:] == [[0, 0], [0, 0], [0]] and out["value"] > 0
    both = TransportPortfolioSolve("both", {**_screen_params("lp"), "group_screen_keep": 2})
    both.run(None, {"groups": groups, "caps": caps})
    assert both._active == [0, 1] and both.last_screen["kept"] == 2 and both.last_screen["keep"] == 2
    plain = TransportPortfolioSolve("plain", _screen_params("lp"))
    plain.run(None, {"groups": groups, "caps": caps})
    assert plain._active == [0, 1] and "keep" not in plain.last_screen, "no keep: the screen alone, its record as before"
    screen = node.candidate_screen({"groups": groups, "caps": caps})
    assert screen["active_ids"] == ["live"], "the public screen re-derives the keep"
    for bad in ({"group_screen_keep": 0}, {"group_screen_keep": 1.}, {"group_screen_keep": "1"},
                {"group_screen": "none", "group_screen_keep": 1}):
        assert TransportPortfolioSolve.validate_params({**_screen_params("lp"), **bad})
    assert not TransportPortfolioSolve.validate_params({**_screen_params("lp"), "group_screen_keep": 3})


# --- ADR-0313 I0: the optional per-item linear objective term ``value_adjust`` -----------------------------------

_PINNED_IDENTITY = {  # program_identity at the parent commit, key absent: must never move
    "screen0": "e2ce8b14c30c37188e1abf85364820ed6072b313ada1aa52e4f50fdd6a8b7937",
    "screen03": "8f7203bcf9f928e8491b481e5d5de7fc335ef5bcdee48fbf4b5b6eb7b771f8be",
    "roundtrip": "20222b696cec04a0af0ecece724756836547ea51424da762ec3ff40bb328abdd"}


def _adjust_params(screen="none"):
    return {"absolute_gap": 1e-7, "relative_gap": 0., "parity_tolerance": 1e-5,
            "solver_options": {"mip_abs_gap": 1e-8, "mip_rel_gap": 0., "threads": 1},
            "group_screen": screen}


def _adjust_inputs(radius=0., adjust=None):
    """Two items: e = (0, 1) per contract at radius 0 (item 0 pays 1, loses 2 on the up atom)."""
    group = {"id": "g", "grid": [0., 1.], "masses": [.5, .5], "radius": radius, "scale": 1.,
             "credit": [1., 1.], "losses": [[0., 0.], [2., 0.]], "capacity": [3, 3],
             "exclusive": [], "reserve_rows": [[0., 0.], [1., 0.]], "linear_rows": []}
    if adjust is not None:
        group["value_adjust"] = adjust
    return {"groups": [group], "caps": [{"groups": ["g"], "upper": 100.}]}


def _adjust_solve(inputs, screen="none"):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    return TransportPortfolioSolve("adj", _adjust_params(screen)).run(None, inputs)["selection"]


def _adjust_score(inputs, quantities):
    from dskit.pipeline.libs.pyomo import TransportActionScore
    return TransportActionScore(inputs, {"parity_tolerance": 1e-5}).evaluate(quantities)


def test_value_adjust_absent_identity_is_byte_identical():
    from dskit.pipeline.libs.pyomo import TransportActionScore
    for name, program in (("screen0", dict(zip(("groups", "caps"), _screen_groups(0.)))),
                          ("screen03", dict(zip(("groups", "caps"), _screen_groups(.03)))),
                          ("roundtrip", _roundtrip_portfolio(.08))):
        got = TransportActionScore(program, {"parity_tolerance": 1e-5}).program_identity
        assert got == _PINNED_IDENTITY[name]


def test_value_adjust_zero_list_equals_absent_except_the_key():
    base, zero = _adjust_inputs(), _adjust_inputs(adjust=[0., 0.])
    a, b = _adjust_solve(base), _adjust_solve(zero)
    for key in ("quantities", "value", "group_values", "bound"):
        assert a[key] == b[key]
    assert (_adjust_score(base, a["quantities"])["program_identity"]
            != _adjust_score(zero, a["quantities"])["program_identity"])


@pytest.mark.parametrize("radius", [0., .1])
def test_value_adjust_hand_solved_objective(radius):
    """value = [credit.x - worst(x)] + adj.x; the optimum flips from item 1 to item 0."""
    base = _adjust_solve(_adjust_inputs(radius))
    assert base["quantities"] == [[0, 3]]
    inputs = _adjust_inputs(radius, [.5, -2.])
    chosen = _adjust_solve(inputs)
    assert chosen["quantities"] == [[3, 0]]
    plain = _adjust_score(_adjust_inputs(radius), chosen["quantities"])["group_values"][0]
    assert chosen["group_values"][0] == pytest.approx(plain+1.5)
    assert chosen["value"] == pytest.approx(plain+1.5)
    # the radius premium is untouched: c.x - P(x) with P = worst - nominal
    scored = _adjust_score(inputs, chosen["quantities"])
    assert scored["uncertainty_deductions"] == _adjust_score(_adjust_inputs(radius), chosen["quantities"])["uncertainty_deductions"]
    assert scored["nominal_values"][0] == pytest.approx(
        _adjust_score(_adjust_inputs(radius), chosen["quantities"])["nominal_values"][0]+1.5)
    if radius == 0.:
        assert chosen["value"] == pytest.approx(0.+1.5)


def test_value_adjust_shifts_lp_bound_and_never_screens_out_a_selected_group():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    plain, adj = _adjust_inputs()["groups"][0], _adjust_inputs(adjust=[0., 2.])["groups"][0]
    assert TransportPortfolioSolve._group_lp_bound(adj) == pytest.approx(
        TransportPortfolioSolve._group_lp_bound(plain)+6.)
    # a group worthless on credit alone, live only through the adjust, survives the lp screen
    dead = {"id": "dead", "grid": [0., 1.], "masses": [.5, .5], "radius": 0., "scale": 1.,
            "credit": [-1.], "losses": [[0.], [0.]], "capacity": [2], "exclusive": [],
            "reserve_rows": [[1.]], "linear_rows": [], "value_adjust": [1.5]}
    inputs = {"groups": [dead], "caps": [{"groups": ["dead"], "upper": 10.}]}
    assert TransportPortfolioSolve._group_lp_bound(dead) == pytest.approx(1.)
    screened, full = _adjust_solve(inputs, "lp"), _adjust_solve(inputs, "none")
    assert screened["quantities"] == full["quantities"] == [[2]]
    assert screened["value"] == pytest.approx(1.)


def test_value_adjust_absent_lp_bound_unchanged():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    groups, _ = _screen_groups(.03)
    for g in groups:
        assert TransportPortfolioSolve._group_lp_bound(g) == TransportPortfolioSolve._group_lp_bound(
            {k: v for k, v in g.items() if k != "value_adjust"})


def test_value_adjust_antisymmetric_mirror_leaves_roundtrip_value_unchanged():
    """The mirror rule is the caller's: +adj on one side, -adj on its mirror cancels in a round trip."""
    inputs = _roundtrip_portfolio(0.)
    g = inputs["groups"][0]
    mirrored = json.loads(json.dumps(inputs))
    mirrored["groups"][0]["value_adjust"] = [.7, -.7, 0.]
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve as solver
    credit, effective = g["credit"], solver._effective_credit(mirrored["groups"][0])
    assert effective[0]+effective[1] == pytest.approx(credit[0]+credit[1])
    assert solver._costly_roundtrip(mirrored["groups"][0], 0, 1) == solver._costly_roundtrip(g, 0, 1) is True
    # and the dominated-pair presolve still recognises the costly round trip
    node = _roundtrip_selector()
    assert len(node.build_model(mirrored, node.params).side) == 0
    # a one-sided positive adjust that pays the round trip is NOT dominated: the model keeps the binary
    paying = json.loads(json.dumps(inputs))
    paying["groups"][0]["value_adjust"] = [5., 5., 0.]
    assert len(node.build_model(paying, node.params).side) == 1


@pytest.mark.parametrize("bad", [[1.], [1., 2., 3.], [1., float("nan")], [1., float("inf")], [1., "x"], "ab", 3.,
                                 [[1., 2.]]])
def test_value_adjust_refuses_malformed(bad):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
    with pytest.raises(ValueError, match="invalid value_adjust"):
        TransportPortfolioSolve._checked_program(_adjust_inputs(adjust=bad))


# --- ADR-0313 I0 fix round: every reader of the credit values a group through the one effective-credit owner ------

def _pair_adjust_inputs():
    """A costly pair (0, 1) whose RAW credit sum is +.5 but whose effective sum is -.2 (a non-antisymmetric adjust)."""
    inputs = _roundtrip_portfolio()
    g = inputs["groups"][0]
    g.update(credit=[1., -.5, 1.5], losses=[[0., 0., 0.]]*3, capacity=[3, 3, 3],
             exclusive=[[0, 1]], reserve_rows=[[1., 1., 1.]], linear_rows=[], value_adjust=[-.3, -.4, 0.])
    inputs["caps"][0]["upper"] = 100.
    return inputs


def test_value_adjust_enters_expected_profit_and_the_scenario_range_exactly():
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve as solver

    plain, adjusted = _adjust_inputs()["groups"], _adjust_inputs(adjust=[.5, -2.])["groups"]
    base, moved = solver._expected_profit(plain)[0], solver._expected_profit(adjusted)[0]
    assert list(base) == [0., 1.] and list(moved-base) == [.5, -2.]
    assert solver._scenario_range([base], {}, plain, [0]) == (0., 3.)
    assert solver._scenario_range([moved], {}, adjusted, [0]) == (-3., 1.5)


def test_value_adjust_costly_roundtrip_and_cleanup_gain_read_the_effective_credit():
    from pyomo.environ import value
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve as solver

    inputs = _pair_adjust_inputs()
    g = inputs["groups"][0]
    assert g["credit"][0]+g["credit"][1] > 0 > sum(solver._effective_credit(g)[:2])
    assert solver._costly_roundtrip(g, 0, 1) is True
    raw = json.loads(json.dumps(inputs))
    del raw["groups"][0]["value_adjust"]
    assert solver._costly_roundtrip(raw["groups"][0], 0, 1) is False
    node = _roundtrip_selector()
    assert len(node.build_model(inputs, node.params).side) == 0
    assert len(node.build_model(raw, node.params).side) == 1
    model = node.build_model(inputs, node.params)
    for j, q in enumerate([2, 1, 0]):
        model.x[0, j].set_value(q)
    before = value(model.profit)
    audited = node._incumbent(model)
    cleanup = audited["canonicalization"]
    assert audited["quantities"] == [[1, 0, 0]] and cleanup["removed_contracts"] == 2
    assert cleanup["profit_gain"] == pytest.approx(.2)
    assert value(model.profit)-before == pytest.approx(.2)


def test_value_adjust_cleanup_round_trips_through_derived_and_the_recorded_route():
    from dskit.pipeline.libs.pyomo import SolveRecord, TransportPortfolioSolve as solver

    inputs = _pair_adjust_inputs()
    node = _roundtrip_selector()
    model = node.build_model(inputs, node.params)
    for j, q in enumerate([2, 1, 0]):
        model.x[0, j].set_value(q)
    from pyomo.environ import Constraint, Var, value
    n_var = sum(1 for _ in model.component_data_objects(Var, active=True))
    n_con = sum(1 for _ in model.component_data_objects(Constraint, active=True))
    before = value(model.profit)
    node.solve_record = SolveRecord("appsi_highs", "ok", "optimal", before, .7, SolveRecord._gap(before, .7), .01,
                                    n_var, n_con, ())
    selection = node.extract(model, None)["selection"]
    assert selection["canonicalization"]["primary"]["profit_gain"] == pytest.approx(.2)
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    wire = json.loads(json.dumps([selection, certificates]))
    replay = _roundtrip_selector()._recorded(inputs, *wire)
    assert replay["quantities"] == selection["quantities"]
    assert replay["value"] == pytest.approx(selection["value"])
    derived = solver("derive", _roundtrip_selector().params).derived(
        inputs, solver.actions(selection), certificates)["selection"]
    assert derived["canonicalization"] == selection["canonicalization"]
    assert derived["value"] == pytest.approx(selection["value"])


def test_value_adjust_utility_objective_reads_it_only_through_expected_profit():
    """A Kelly book's adjust shifts the expected wealth, never the dispersion charge or the scenario terms."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve, tangent_utility

    def oracle(n, adjust, w0=10000.):
        mean = .85*100.-.15*400.+adjust
        spread = _point_spread([.85, .15], [100., -400.])
        return w0*tangent_utility([w0+mean*n], w0, 1.)[0][0]-(spread*n)**2/(2.*w0)

    stakes = []
    for adjust in (0., 20.):
        group = _bet_group()
        if adjust:
            group["value_adjust"] = [adjust]
        chosen = TransportPortfolioSolve("kelly", _kelly_params()).run(None, _kelly_program([group]))["selection"]
        stakes.append(chosen["quantities"][0][0])
        assert abs(stakes[-1]-max(range(26), key=lambda n: oracle(n, adjust))) <= 1
    assert stakes[1] > stakes[0]+3


def test_every_credit_reader_in_pyomo_values_a_group_through_the_effective_credit_owner():
    """Sweep: a read of ``"credit"`` is allowed only in the owner, the validator, the tangent window's own book,
    and ``build_model`` (which adds ``_value_adjust`` beside it)."""
    import ast

    source = pathlib.Path(sys.modules["dskit.pipeline.libs.pyomo"].__file__).read_text()
    tree = ast.parse(source)
    found = {}

    def visit(node, stack):
        for child in ast.iter_child_nodes(node):
            inner = stack+((child.name,) if isinstance(child, (ast.FunctionDef, ast.ClassDef)) else ())
            if isinstance(child, ast.Constant) and child.value == "credit":
                found.setdefault(inner[-2:], 0)
                found[inner[-2:]] += 1
            visit(child, inner)

    visit(tree, ())
    allowed = {("_TangentWindow", "_book"), ("_TangentWindow", "_book_value_range"),
               ("TransportPortfolioSolve", "_checked_program"), ("TransportPortfolioSolve", "_effective_credit"),
               ("TransportPortfolioSolve", "build_model")}
    assert set(found) == allowed, set(found)^allowed
    build = next(f for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name == "TransportPortfolioSolve"
                 for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "build_model")
    calls = {n.func.attr for n in ast.walk(build) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_value_adjust" in calls


def test_value_adjust_accepts_numpy_scalars_and_still_refuses_bool():
    import numpy as np
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve as solver

    assert solver._checked_value_adjust([np.float32(.5), np.float64(1.), np.int64(2), 3], 4) == [.5, 1., 2., 3.]
    for bad in ([True, 1.], [np.bool_(True), 1.]):
        with pytest.raises(ValueError, match="invalid value_adjust"):
            solver._checked_value_adjust(bad, 2)

def test_kelly_local_search_calibration_recentres_utility_screen_and_replay(monkeypatch):
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve, tangent_utility

    group = _bet_group(p=.75, capacity=12)
    # Raw mean -25. The mean shift changes it to +35 and leaves the market deviations centered.
    adjusted = {**group, "value_adjust": [60.]}
    joint = [{"id": "down", "weight": .25, "terms": {"g": [-30.]}},
             {"id": "quiet", "weight": .75, "terms": {"g": [10.]}}]
    raw = _kelly_program([group], joint=joint)
    program = _kelly_program([adjusted], joint=joint)
    assert TransportPortfolioSolve._group_lp_bound(raw["groups"][0]) <= 0
    assert TransportPortfolioSolve._group_lp_bound(program["groups"][0]) > 0
    assert sum(row["weight"] * row["terms"]["g"][0] for row in joint) == 0
    params = {**_kelly_params(), "group_screen": "lp", "utility_solve": "relax_fix",
              "timeout_policy": "return",
              "utility_search": {"iterations": 2, "neighbourhood": 1, "node_limit": 50, "seed": 7}}
    monkeypatch.setattr(TransportPortfolioSolve, "UTILITY_SUPPORT_EPS", 1e9)
    monkeypatch.setattr(TransportPortfolioSolve, "UTILITY_CERTIFY_ACTIONS", 0)
    solver = TransportPortfolioSolve("kelly", params)
    envelope = solver.run(None, program)["selection"]
    selection = envelope["candidate"] if "timeout" in envelope else envelope
    count = selection["quantities"][0][0]
    assert count > 0
    spread = _point_spread([.75, .25], [100., -400.])
    oracle = 10000 * sum(row["weight"] * tangent_utility(
        [10000 + (35 + row["terms"]["g"][0]) * count], 10000., 1.)[0][0] for row in joint)
    oracle -= (spread * count) ** 2 / 20000
    scored = TransportActionScore(program, {"parity_tolerance": params["parity_tolerance"]}).evaluate([[count]])
    assert scored["utility"]["exact"] == pytest.approx(oracle)
    assert selection["value"] == pytest.approx(scored["value"])
    assert solver.last_search["value_after"] == pytest.approx(scored["value"])
    saved = {k: v for k, v in envelope.items() if k != "certificates"}
    certificates = [{k: v for k, v in record.items() if k != "binding"} for record in envelope["certificates"]]
    assert solver._recorded(program, saved, certificates) == {**saved, "certificates": certificates}


# -- ADR-0316 Amendment 3: an incumbent whose value check misses, under incumbent_audit "uncertified" ----------------

def _slack_case(audit=None):
    """A loaded one-action W1 incumbent whose dual potentials sit 0.01 under its loss rows (a solver's slack).

    The model then claims 0.01 more than the exact audit: ``model_over_audit`` at ten times the 1e-3 tolerance, the
    shape of the hedged stage-one refusal (2020Q1 ``kelly075_ls_fast_hedged_static_lp``).
    """
    from pyomo.environ import Constraint, Var, value
    from dskit.pipeline.libs.pyomo import SolveRecord, TransportPortfolioSolve

    params = {"absolute_gap": 1., "relative_gap": 0., "parity_tolerance": .001, "timeout_policy": "return",
              "solver_options": {"threads": 1}}
    if audit is not None:
        params["incumbent_audit"] = audit
    group = {"id": "g", "grid": [90., 100., 110.], "masses": [.25, .5, .25], "radius": .01, "scale": 100.,
             "credit": [200.], "losses": [[1000.], [0.], [-1000.]], "capacity": [2], "exclusive": [],
             "reserve_rows": [[800.]], "linear_rows": []}
    program = {"groups": [group], "caps": [{"groups": ["g"], "upper": 10000.}]}
    node = TransportPortfolioSolve("slack", params)
    model = node.build_model(program, node.params)
    model.x[0, 0].set_value(1)
    node._price_duals(model)
    for potential in model.transport_0.potential.values():
        potential.set_value(potential.value - .01)
    objective = value(model.profit)
    counts = [sum(1 for _ in model.component_data_objects(c, active=True)) for c in (Var, Constraint)]
    node.solve_record = SolveRecord("appsi_highs", "ok", "optimal", objective, objective + .5,
                                    SolveRecord._gap(objective, objective + .5), .01, *counts, ())
    return node, model, program


def test_an_incumbent_value_miss_still_refuses_by_default():
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

    node, model, _ = _slack_case()
    with pytest.raises(RecordedCheckRefusal, match="invalid primary dual/primal incumbent value") as caught:
        node.extract(model, None)
    assert caught.value.check == "model_over_audit" and caught.value.ratio == 10.0


def test_incumbent_audit_uncertified_returns_the_audited_book_as_a_timeout_envelope_and_replays_it():
    import json

    node, model, program = _slack_case("uncertified")
    selection = node.extract(model, None)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    assert selection["timeout"] == "incumbent_audit" and "quantities" not in selection
    assert selection["audit"] == {"check": "model_over_audit", "ratio": 10.0}
    candidate = selection["candidate"]
    assert candidate["quantities"] == [[1]] and candidate["value"] == pytest.approx(candidate["model_value"] - .01)
    assert candidate["gap"] == pytest.approx(.51) and candidate["gap"] < node.params["absolute_gap"], \
        "certified by its gap alone, uncertified by its audit"
    recorded = json.loads(json.dumps([selection, certificates]))
    assert node._recorded(program, *recorded) == {**selection, "certificates": certificates}
    # the recorded audit must be the miss this host sizes from the recorded floats
    for forged in ({"check": "model_over_audit", "ratio": 9.0}, {"check": "cleanup_gain", "ratio": 10.0}):
        bad = json.loads(json.dumps(selection))
        bad["audit"] = forged
        with pytest.raises(ValueError, match="contradictory recorded incumbent audit"):
            node._recorded(program, bad, certificates)
    healthy = json.loads(json.dumps(selection))
    healthy["candidate"]["model_value"] = healthy["candidate"]["value"]        # no miss: nothing to be uncertified by
    with pytest.raises(ValueError):
        node._recorded(program, healthy, certificates)
    missing = json.loads(json.dumps(selection))
    del missing["audit"]
    with pytest.raises(ValueError, match="invalid recorded timeout envelope"):
        node._recorded(program, missing, certificates)
    node.params.pop("incumbent_audit")                                           # a raise-policy host refuses it
    with pytest.raises(ValueError, match="invalid recorded timeout envelope"):
        node._recorded(program, selection, certificates)


def test_incumbent_audit_without_a_miss_changes_nothing():
    from pyomo.environ import value
    from dskit.pipeline.libs.pyomo import SolveRecord

    plain, model, _ = _slack_case()
    audited, model2, _ = _slack_case("uncertified")
    for node, m in ((plain, model), (audited, model2)):
        node._price_duals(m)                                                     # tight potentials: no slack
        objective = value(m.profit)
        node.solve_record = SolveRecord("appsi_highs", "ok", "optimal", objective, objective + .5,
                                        SolveRecord._gap(objective, objective + .5), .01,
                                        node.solve_record.variables, node.solve_record.constraints, ())
    assert plain.extract(model, None) == audited.extract(model2, None)
    assert "timeout" not in plain.extract(model, None)["selection"]


@pytest.mark.parametrize("params,problem", [
    ({"incumbent_audit": "uncertified"}, "requires timeout_policy return"),
    ({"incumbent_audit": "lenient", "timeout_policy": "return"}, "incumbent_audit must be"),
    ({"incumbent_audit": True, "timeout_policy": "return"}, "incumbent_audit must be")])
def test_incumbent_audit_is_declared(params, problem):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    base = {"absolute_gap": 1., "relative_gap": 0., "parity_tolerance": .001}
    assert TransportPortfolioSolve.validate_params(base) == []
    assert TransportPortfolioSolve.validate_params({**base, "incumbent_audit": "raise"}) == []
    assert any(problem in p for p in TransportPortfolioSolve.validate_params({**base, **params}))


# -- ADR-0316 Amendment 4: a gap-stopped incumbent whose duals are not its integers' best -------------------------

def _loose_duals(monkeypatch, delta=.3, below=.1):
    """Load every dollar solve's incumbent with its W1 potentials ``delta`` above the best for its integers and its
    bound ``below`` under the integers' exact value.

    The shape HiGHS recorded on 2020Q1 ``kelly075_ls_fast_hedged_static_lp`` week 2020-02-18 (stopped at its
    ``mip_rel_gap``): objective 5,530.98 and bound 5,622.31 for actions worth 5,669.0 (the exact audit and the
    derived route's priced duals agree), a bound 46.7 and an objective 138.0 under them.
    """
    from dataclasses import replace
    from pyomo.environ import value
    from dskit.pipeline.libs.pyomo import SolveRecord, TransportPortfolioSolve

    real_once, real_record = TransportPortfolioSolve._solve_once, TransportPortfolioSolve._build_solve_record

    def once(self, solver, model, time_limit=None):
        result = real_once(self, solver, model, time_limit)
        if self._utility is None and not getattr(model, "_transport_no_incumbent", False):
            model._exact_value = value(model.profit)
            for name in [c.name for c in model.component_objects(descend_into=False) if c.name.startswith("transport_")]:
                for potential in model.component(name).potential.values():
                    potential.set_value(potential.value + delta)
        return result

    def record(solver, model, results, name, seconds):
        out = real_record(solver, model, results, name, seconds)
        exact = getattr(model, "_exact_value", None)
        if exact is None or out.objective is None:
            return out
        return replace(out, bound=exact - below, gap=SolveRecord._gap(out.objective, exact - below))

    monkeypatch.setattr(TransportPortfolioSolve, "_solve_once", once)
    monkeypatch.setattr(TransportPortfolioSolve, "_build_solve_record", staticmethod(record))


def _loose_program():
    params = {"absolute_gap": 1., "relative_gap": 0., "parity_tolerance": .001, "timeout_policy": "return",
              "solver_options": {"threads": 1}}
    group = {"id": "g", "grid": [90., 100., 110.], "masses": [.25, .5, .25], "radius": .01, "scale": 100.,
             "credit": [200.], "losses": [[1000.], [0.], [-1000.]], "capacity": [2], "exclusive": [],
             "reserve_rows": [[800.]], "linear_rows": []}
    return params, {"groups": [group], "caps": [{"groups": ["g"], "upper": 10000.}]}


def test_an_unpriced_incumbent_still_refuses_under_raise(monkeypatch):
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _loose_program()
    _loose_duals(monkeypatch)
    with pytest.raises(RecordedCheckRefusal, match="invalid primary dual/primal incumbent value") as caught:
        TransportPortfolioSolve("raise", params).run(None, program)
    assert (caught.value.check, caught.value.ratio) == ("bound_below_value", 100.0)


def test_an_uncertified_incumbent_is_priced_so_live_recorded_and_derived_agree(monkeypatch):
    """Before the amendment the live stage one recorded the solver's objective (0.3 under the actions' value) and the
    derived route, pricing the same actions, refused ``certificate_objective`` at 300 x the tolerance; now the live
    incumbent is priced as the derived route prices it, the bound below it is the audit, and all three routes agree."""
    import json
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _loose_program()
    audited = {**params, "incumbent_audit": "uncertified"}
    clean = TransportPortfolioSolve("clean", audited).run(None, program)["selection"]
    assert "timeout" not in clean and clean["value"] > 0
    _loose_duals(monkeypatch)
    node = TransportPortfolioSolve("live", audited)
    selection = node.run(None, program)["selection"]
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    saved, certs = json.loads(json.dumps([selection, certificates]))
    # the worker-derived route first: on 04bcdf47 it refused certificate_objective at 300 x the tolerance here
    derived = TransportPortfolioSolve("derived", audited).derived(
        program, TransportPortfolioSolve.actions(saved), certs)["selection"]
    assert {k: v for k, v in derived.items() if k != "certificates"} == saved
    assert selection["timeout"] == "incumbent_audit"
    assert selection["audit"] == {"check": "certificate_bound", "ratio": 100.0}
    candidate = selection["candidate"]
    assert candidate["quantities"] == clean["quantities"]
    assert candidate["value"] == pytest.approx(clean["value"]) == pytest.approx(candidate["model_value"])
    assert certificates[0]["objective"] == pytest.approx(clean["value"]), "the priced value, not the loaded one"
    assert node._recorded(program, saved, certs) == {**saved, "certificates": certs}
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, SolveRecord
    forged = json.loads(json.dumps(certs))
    forged[0]["objective"] -= .3                                  # the unpriced objective still refuses, by name
    forged[0]["gap"] = SolveRecord._gap(forged[0]["objective"], forged[0]["bound"])
    with pytest.raises(RecordedCheckRefusal, match="invalid primary solver certificate") as caught:
        TransportPortfolioSolve("derived", audited).derived(program, TransportPortfolioSolve.actions(saved), forged)
    assert (caught.value.check, caught.value.ratio) == ("certificate_objective", 300.0)
    lowered = json.loads(json.dumps(saved))
    lowered["audit"] = {"check": "bound_below_value", "ratio": 100.0}     # the pre-amendment audit is refused
    with pytest.raises(ValueError, match="contradictory recorded incumbent audit"):
        node._recorded(program, lowered, certs)


def test_a_priced_incumbent_whose_pricing_is_not_optimal_refuses_by_name_and_unfixes(monkeypatch):
    """The extra pricing LP of an uncertified stage one is a refusal, not a crash or a silent unpriced record."""
    from dataclasses import replace
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, SolveRecord, TransportPortfolioSolve

    params, program = _loose_program()
    audited = {**params, "incumbent_audit": "uncertified"}
    real = SolveRecord.from_solve.__func__
    calls = []

    def from_solve(cls, model, results, name, seconds, *args, **kwargs):
        out = real(cls, model, results, name, seconds, *args, **kwargs)
        calls.append(out)
        return replace(out, termination="infeasible") if seconds == 0. else out

    monkeypatch.setattr(SolveRecord, "from_solve", classmethod(from_solve))
    with pytest.raises(RecordedCheckRefusal, match="recorded actions could not be priced") as caught:
        TransportPortfolioSolve("n", audited).run(None, program)
    assert caught.value.check == "dual_pricing" and calls


# -- ADR-0316 Amendment 5: rounded integers a tolerance-sized amount over a cap ------------------------------------

def _over_cap_program(upper=1600.-2e-4, tolerance=.001, audit="uncertified"):
    """``_loose_program``'s group (800 of reserve a contract, two at most) under a cap ``upper``: two contracts are
    2e-4 over the default cap, 0.2 x the parity tolerance, inside the scorer's tolerance and outside HiGHS's."""
    params, program = _loose_program()
    params = {**params, "parity_tolerance": tolerance, "incumbent_audit": audit}
    return params, {**program, "caps": [{"groups": ["g"], "upper": upper}]}


def _on_the_cap(monkeypatch, x=1.99999975):
    """Load every dollar solve's incumbent with its one action at ``x``, within HiGHS's integrality tolerance of 2
    and exactly on the cap (its reserve 800 x ``x``): rounded to 2, the action is over the cap. The shape of 2021Q1
    ``kelly075_ls_fast_hedged_static_lp`` week 2021-03-01, whose priced integers HiGHS found infeasible."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    real_once = TransportPortfolioSolve._solve_once

    def once(self, solver, model, time_limit=None):
        result = real_once(self, solver, model, time_limit)
        if self._utility is None and not getattr(model, "_transport_no_incumbent", False):
            model.x[0, 0].set_value(x)
            model.reserve[0].set_value(800.*x)
        return result

    monkeypatch.setattr(TransportPortfolioSolve, "_solve_once", once)


def _pricing_infeasible(monkeypatch, apart_too=False):
    """Make every pricing solve (the actions fixed) with the action rows active end with appsi's no-solution raise,
    and with them deactivated too when ``apart_too``."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    real = TransportPortfolioSolve._resolve_solver

    def resolve(self):
        solver = real(self)
        inner = solver.solve

        def solve(model, *args, **kwargs):
            if any(v.fixed for v in model.x.values()) and (apart_too or model.rows.active):
                raise RuntimeError(_APPSI_NO_SOLUTION)
            return inner(model, *args, **kwargs)

        solver.solve = solve
        return solver

    monkeypatch.setattr(TransportPortfolioSolve, "_resolve_solver", resolve)


def test_row_excess_is_the_feasibility_checks_own_arithmetic():
    from dskit.pipeline.libs.pyomo import TransportActionScore

    _, program = _over_cap_program()
    scorer = TransportActionScore(program, {"parity_tolerance": .001})
    assert scorer.row_excess([[2]]) == 1600.-(1600.-2e-4)
    assert scorer.row_excess([[1]]) == 800.-(1600.-2e-4)
    assert scorer.evaluate([[2]])["quantities"] == [[2]]             # inside the scorer's tolerance
    with pytest.raises(ValueError, match="in-range nonnegative integers"):
        scorer.row_excess([[3]])


def test_rounded_actions_over_a_cap_are_priced_apart_and_audited_on_every_route(monkeypatch, caplog):
    """ADR-0316 Amendment 5. On dcad5605 the stage one's pricing LP (the rounded actions fixed) raised appsi's
    "no solution can be loaded" and the method failed (2021Q1 week 2021-03-01). Now the actions are priced apart
    from their rows, the scorer accepts them inside its tolerance, and the week is the incumbent_audit envelope with
    check action_rows, which the recorded replay and the derived route reproduce."""
    import logging
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _over_cap_program()
    clean = TransportPortfolioSolve("clean", params).run(None, _over_cap_program(upper=10000.)[1])["selection"]
    assert "timeout" not in clean and clean["quantities"] == [[2]]
    _on_the_cap(monkeypatch)
    node = TransportPortfolioSolve("live", params)
    with caplog.at_level(logging.WARNING):
        selection = node.run(None, program)["selection"]
    assert "priced apart from their action rows" in caplog.text
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    saved, certs = json.loads(json.dumps([selection, certificates]))
    assert selection["timeout"] == "incumbent_audit"
    assert selection["audit"] == {"check": "action_rows", "ratio": .2}
    candidate = selection["candidate"]
    assert candidate["quantities"] == candidate["primary_quantities"] == [[2]]
    assert candidate["value"] == pytest.approx(clean["value"]) == pytest.approx(candidate["model_value"])
    assert certs[0]["objective"] == pytest.approx(clean["value"]), "priced at the rounded actions"
    assert node._recorded(program, saved, certs) == {**saved, "certificates": certs}
    derived = TransportPortfolioSolve("derived", params).derived(
        program, TransportPortfolioSolve.actions(saved), certs)["selection"]
    assert {k: v for k, v in derived.items() if k != "certificates"} == saved


def test_an_action_rows_audit_is_refused_when_forged_or_claimed_inside_the_rows(monkeypatch):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _over_cap_program()
    _on_the_cap(monkeypatch)
    selection = TransportPortfolioSolve("live", params).run(None, program)["selection"]
    certs = json.loads(json.dumps([{k: v for k, v in c.items() if k != "binding"}
                                   for c in selection.pop("certificates")]))
    saved = json.loads(json.dumps(selection))
    forged = {**saved, "audit": {"check": "action_rows", "ratio": .3}}
    with pytest.raises(ValueError, match="contradictory recorded incumbent audit"):
        TransportPortfolioSolve("replay", params)._recorded(program, forged, certs)
    roomy = _over_cap_program(upper=1600.+1.)[1]          # the same actions inside every row: no excess to claim
    with pytest.raises(ValueError, match="contradictory recorded incumbent audit"):
        TransportPortfolioSolve("replay", params)._recorded(roomy, saved, certs)
    with pytest.raises(ValueError, match="invalid recorded timeout envelope"):
        TransportPortfolioSolve("replay", {**params, "incumbent_audit": "raise"})._recorded(program, saved, certs)


def test_actions_over_a_cap_by_more_than_the_tolerance_still_refuse_by_name(monkeypatch):
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _over_cap_program(tolerance=1e-5)      # 2e-4 over is 20 x this tolerance
    _on_the_cap(monkeypatch)
    with pytest.raises(ValueError, match="quantities violate shared reserve cap"):
        TransportPortfolioSolve("live", params).run(None, program)


def test_a_pricing_infeasibility_no_action_row_explains_refuses_by_name(monkeypatch):
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _over_cap_program(upper=10000.)
    _pricing_infeasible(monkeypatch)
    with pytest.raises(RecordedCheckRefusal, match="infeasible within their rows") as caught:
        TransportPortfolioSolve("live", params).run(None, program)
    assert caught.value.check == "dual_pricing"


def test_a_pricing_infeasibility_apart_from_the_rows_refuses_by_name(monkeypatch):
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _over_cap_program()
    _on_the_cap(monkeypatch)
    _pricing_infeasible(monkeypatch, apart_too=True)
    with pytest.raises(RecordedCheckRefusal, match="infeasible apart from their rows") as caught:
        TransportPortfolioSolve("live", params).run(None, program)
    assert caught.value.check == "dual_pricing"


# -- ADR-0316 Amendment 6: the integer-typed pricing raises on rounding alone; the actions are priced as an LP --------

#: The hedged stage one's solver options on the real runs (study.json ``solver.solver_options`` plus
#: ``stage1_time_limit``): ``mip_feasibility_tolerance`` 1e-9 is the absolute check HiGHS's MIP solver misses.
_STAGE1_OPTIONS = {"mip_abs_gap": 1, "mip_feasibility_tolerance": 1e-09, "mip_rel_gap": 0.1, "threads": 1,
                   "time_limit": 300.}


def _integer_form_raises(monkeypatch, rows_only=False):
    """Make every pricing solve whose fixed actions are still INTEGER-typed raise appsi's no-solution words (what
    HiGHS's 'Solve error' becomes), rows on and off (``rows_only``: rows on only); a linear-form solve runs for real.
    Returns the list of ``(form, rows active)`` of every solve, the stage one's included, and the last model seen."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    real = TransportPortfolioSolve._resolve_solver
    seen = {"calls": [], "model": None}

    def resolve(self):
        solver = real(self)
        inner = solver.solve

        def solve(model, *args, **kwargs):
            fixed = [v for v in model.x.values() if v.fixed]
            form = "stage1" if not fixed else "integer" if not fixed[0].is_continuous() else "linear"
            seen["calls"].append((form, model.rows.active))
            seen["model"] = model
            if form == "integer" and (model.rows.active or not rows_only):
                raise RuntimeError(_APPSI_NO_SOLUTION)
            return inner(model, *args, **kwargs)

        solver.solve = solve
        return solver

    monkeypatch.setattr(TransportPortfolioSolve, "_resolve_solver", resolve)
    return seen


def _assert_restored(model):
    """The linear pricing leaves the model as it found it: integer domains back, sides free, rows active."""
    from pyomo.environ import Binary, NonNegativeIntegers

    assert all(v.domain is NonNegativeIntegers and not v.fixed for v in model.x.values())
    assert all(v.domain is Binary and not v.fixed for v in model.side.values())
    assert model.rows.active


def _exclusive_program(upper=10000.):
    """``_over_cap_program``'s group with a second, exclusive action (so the model has a side binary)."""
    params, program = _over_cap_program(upper=upper)
    group = {**program["groups"][0], "credit": [200., -50.], "losses": [[1000., -900.], [0., 10.], [-1000., 950.]],
             "capacity": [2, 2], "exclusive": [[0, 1]], "reserve_rows": [[800., 700.]]}
    return params, {**program, "groups": [group]}


def test_an_integer_pricing_raise_inside_the_rows_is_priced_as_an_lp_on_every_route(monkeypatch, caplog):
    """The 2021Q1 week-8 shape: the stage one's rounded actions are inside every row, yet the pricing solve raises with
    the rows on AND off (HiGHS's MIP solver, 'Solve error'). On e2c1cc7b this refused "infeasible apart from their
    rows"; now the linear form prices them, the week is the ordinary priced incumbent (no action_rows audit), and the
    recorded replay and the derived route reproduce it."""
    import logging
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _exclusive_program()
    clean = TransportPortfolioSolve("clean", params).run(None, program)["selection"]
    assert "timeout" not in clean and clean["value"] > 0
    seen = _integer_form_raises(monkeypatch)
    node = TransportPortfolioSolve("live", params)
    with caplog.at_level(logging.WARNING):
        selection = node.run(None, program)["selection"]
    assert seen["calls"] == [("stage1", True), ("integer", True), ("integer", False), ("linear", True)]
    assert "priced as a linear program (rows on)" in caplog.text
    _assert_restored(seen["model"])
    assert "timeout" not in selection and "audit" not in selection
    certificates = [{k: v for k, v in c.items() if k != "binding"} for c in selection.pop("certificates")]
    clean_certificates = clean.pop("certificates")
    assert selection["quantities"] == clean["quantities"] and selection["value"] == clean["value"]
    assert selection["model_value"] == pytest.approx(clean["model_value"], abs=1e-9)
    assert certificates[0]["objective"] == pytest.approx(clean_certificates[0]["objective"], abs=1e-9)
    saved, certs = json.loads(json.dumps([selection, certificates]))
    assert node._recorded(program, saved, certs) == {**saved, "certificates": certs}
    derived = TransportPortfolioSolve("derived", params).derived(
        program, TransportPortfolioSolve.actions(saved), certs)["selection"]
    assert {k: v for k, v in derived.items() if k != "certificates"} == saved


def test_an_integer_pricing_raise_over_a_cap_is_priced_apart_as_an_lp(monkeypatch):
    """Over a cap by a tolerance-sized amount AND the integer-typed pricing raising off the rows too: the linear form
    with the rows on is infeasible (HiGHS's LP tolerance), with them off it prices, and the week is Amendment 5's
    action_rows envelope, the same as when only the rows-on solve raised."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _over_cap_program()
    _on_the_cap(monkeypatch)
    reference = TransportPortfolioSolve("reference", params).run(None, program)["selection"]
    seen = _integer_form_raises(monkeypatch)
    selection = TransportPortfolioSolve("live", params).run(None, program)["selection"]
    assert seen["calls"][1:] == [("integer", True), ("integer", False), ("linear", True), ("linear", False)]
    assert selection["timeout"] == "incumbent_audit" and selection["audit"] == {"check": "action_rows", "ratio": .2}
    assert selection["candidate"]["quantities"] == reference["candidate"]["quantities"] == [[2]]
    assert selection["candidate"]["value"] == reference["candidate"]["value"]
    assert selection["candidate"]["model_value"] == pytest.approx(reference["candidate"]["model_value"], abs=1e-9)


def test_a_rows_off_price_no_row_explains_is_repriced_as_an_lp(monkeypatch):
    """The integer-typed pricing raises with the rows on only and prices with them off, but no action row is over its
    bound (so the rows did not explain the raise): on e2c1cc7b extract refused "infeasible within their rows"; now
    the linear form prices the actions with their rows and the week is the ordinary priced incumbent."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _exclusive_program()
    clean = TransportPortfolioSolve("clean", params).run(None, program)["selection"]
    seen = _integer_form_raises(monkeypatch, rows_only=True)
    selection = TransportPortfolioSolve("live", params).run(None, program)["selection"]
    assert seen["calls"][1:] == [("integer", True), ("integer", False), ("linear", True)]
    assert "timeout" not in selection and selection["quantities"] == clean["quantities"]
    assert selection["value"] == clean["value"]
    _assert_restored(seen["model"])


def test_every_pricing_form_raising_refuses_by_name_with_highs_statuses(monkeypatch):
    """The double failure persists in the linear form too: refused ``dual_pricing`` as before, now naming HiGHS's model
    status of each of the four attempts (appsi's own words name none), and the model is restored."""
    from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

    params, program = _exclusive_program()
    _pricing_infeasible(monkeypatch, apart_too=True)
    real_linear, models = TransportPortfolioSolve._price_linear, []

    def linear(self, model, *args, **kwargs):
        models.append(model)
        return real_linear(self, model, *args, **kwargs)

    monkeypatch.setattr(TransportPortfolioSolve, "_price_linear", linear)
    with pytest.raises(RecordedCheckRefusal, match="infeasible apart from their rows") as caught:
        TransportPortfolioSolve("live", params).run(None, program)
    assert caught.value.check == "dual_pricing"
    message = str(caught.value)
    assert all(f"{attempt} " in message for attempt in ("rows", "apart", "linear", "linear_apart"))
    assert len(models) == 1 and len(models[0].side) == 1
    _assert_restored(models[0])          # the actions unfixed by _priced_incumbent, everything else by the routes


def _priced_model(groups=1):
    """A built uncertified dollar model (``groups`` copies of ``_exclusive_program``'s group, each with a side) with
    its actions fixed at a feasible book, as :meth:`_price_duals` leaves them before a fallback."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _exclusive_program()
    group = program["groups"][0]
    program = {**program, "groups": [{**group, "id": f"g{n}"} for n in range(groups)],
               "caps": [{"groups": [f"g{n}" for n in range(groups)], "upper": 10000.*groups}]}
    node = TransportPortfolioSolve("n", params)
    model = node.build_model(program, params)
    for (i, j) in model.x:
        model.x[i, j].fix(1 if j == 0 else 0)
    return node, model


def _assert_released(model):
    """The fallbacks' own mutations undone (the actions stay fixed: :meth:`_priced_incumbent` releases those)."""
    from pyomo.environ import Binary, NonNegativeIntegers

    assert all(v.domain is NonNegativeIntegers and v.fixed for v in model.x.values())
    assert all(v.domain is Binary and not v.fixed for v in model.side.values())
    assert model.rows.active


def test_price_apart_restores_the_rows_when_the_solver_cannot_be_resolved(monkeypatch):
    """Review defect: the rows must not stay deactivated when resolving the solver raises (it now precedes the
    deactivation)."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    node, model = _priced_model()

    def resolve(self):
        raise ValueError("solver 'appsi_highs' is registered but not available")

    monkeypatch.setattr(TransportPortfolioSolve, "_resolve_solver", resolve)
    with pytest.raises(ValueError, match="not available"):
        node._price_apart(model, None)
    _assert_released(model)


@pytest.mark.parametrize("where", ["side_fixing", "domains", "resolve", "solve", "apart_resolve"])
def test_price_linear_restores_the_model_whatever_raises_midway(monkeypatch, where):
    """Review defect: a non-solver exception anywhere in :meth:`_price_linear` (while fixing the sides, retyping the
    domains, resolving the solver or solving, rows on or off) leaves no side fixed, no domain retyped, no row
    deactivated."""
    from pyomo.environ import Reals
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    node, model = _priced_model(groups=2)
    real = TransportPortfolioSolve._resolve_solver
    calls = {"n": 0}
    if where == "side_fixing":
        # the first side is fixed, the second side's pair lookup raises
        node._groups = [node._groups[0], {**node._groups[1], "exclusive": []}]
    elif where == "domains":
        # the second variable typed continuous raises
        domain = type(model.x[0, 0]).domain

        def setter(self, value):
            if value is Reals:
                calls["n"] += 1
                if calls["n"] == 2:
                    raise KeyError("domain")
            domain.fset(self, value)

        monkeypatch.setattr(type(model.x[0, 0]), "domain", property(domain.fget, setter))
    else:
        def resolve(self):
            calls["n"] += 1
            if where == "resolve" or (where == "apart_resolve" and not model.rows.active):
                raise ValueError("resolve")
            solver = real(self)
            inner = solver.solve

            def solve(m, *args, **kwargs):
                if where == "solve":
                    raise KeyError("solve")
                if where == "apart_resolve" and m.rows.active:
                    raise RuntimeError(_APPSI_NO_SOLUTION)           # rows-on LP infeasible: go to rows off
                return inner(m, *args, **kwargs)

            solver.solve = solve
            return solver

        monkeypatch.setattr(TransportPortfolioSolve, "_resolve_solver", resolve)
    with pytest.raises((KeyError, ValueError, IndexError)):
        node._price_linear(model, None, [])
    _assert_released(model)


def test_a_pricing_that_succeeds_never_reaches_the_fallbacks(monkeypatch):
    """Guard: a week whose integer-typed pricing solves (every completed week) prices exactly as before, one solve,
    neither Amendment 5's nor Amendment 6's route, so its record is byte-identical. Behavioural, so it passes on
    e2c1cc7b too (``_price_linear`` is patched only where it exists)."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    def never(self, *args, **kwargs):
        raise AssertionError("fallback reached on a week that prices")

    monkeypatch.setattr(TransportPortfolioSolve, "_price_apart", never)
    monkeypatch.setattr(TransportPortfolioSolve, "_price_linear", never, raising=False)
    real = TransportPortfolioSolve._resolve_solver
    forms = []

    def resolve(self):
        solver = real(self)
        inner = solver.solve

        def solve(model, *args, **kwargs):
            fixed = [v for v in model.x.values() if v.fixed]
            forms.append(("stage1" if not fixed else "integer" if not fixed[0].is_continuous() else "linear",
                          model.rows.active))
            return inner(model, *args, **kwargs)

        solver.solve = solve
        return solver

    monkeypatch.setattr(TransportPortfolioSolve, "_resolve_solver", resolve)
    for params, program in (_exclusive_program(), _loose_program()):
        params = {**params, "incumbent_audit": "uncertified"}
        forms.clear()
        out = TransportPortfolioSolve("n", params).run(None, program)["selection"]
        assert "timeout" not in out and out["value"] > 0
        assert forms == [("stage1", True), ("integer", True)], "one pricing solve, the integer-typed one, rows on"


def _large_book_program(scale=1e4, groups=40):
    """A dollar program whose fixed losses fold to row constants of about 2e7 (``scale`` x 2,000 a group): HiGHS 1.15's
    MIP solver ends the integer-typed pricing "Solve error" at the stage one's mip_feasibility_tolerance 1e-9 (its
    final check misses by 1.9e-9, one rounding at that magnitude), rows on and off. The real-solver reproduction of the
    2021Q1 week-8 double raise (probe: scale 1e3 prices, 1e4 to 1e9 raise; the linear form prices at every scale)."""
    params = {"absolute_gap": 1., "relative_gap": .1, "parity_tolerance": .001, "timeout_policy": "return",
              "incumbent_audit": "uncertified", "solver_options": dict(_STAGE1_OPTIONS)}
    program = {"groups": [{"id": f"g{g}", "grid": [90., 100., 110.], "masses": [.25, .5, .25], "radius": .1,
                           "scale": 100., "credit": [200.*scale*(1+.01*g), -150.*scale],
                           "losses": [[1000.*scale*(1+.003*g), -900.*scale], [0., 10.*scale],
                                      [-1000.*scale, 950.*scale*(1+.002*g)]],
                           "capacity": [7, 7], "exclusive": [[0, 1]], "reserve_rows": [[800.*scale, 700.*scale]],
                           "linear_rows": []} for g in range(groups)],
               "caps": [{"groups": [f"g{g}" for g in range(groups)], "upper": 1e15}]}
    return params, program


def test_real_highs_solve_error_on_a_large_book_is_priced_as_an_lp(caplog):
    """No mock: real appsi_highs with the stage one's options. The rounded actions are inside every row; the
    integer-typed pricing raises rows on and off ('Solve error', named in the log), which on e2c1cc7b refused
    "infeasible apart from their rows". Now the linear form prices them at the scorer's own value."""
    import logging
    from pyomo.environ import value
    from dskit.pipeline.libs.pyomo import TransportActionScore, TransportPortfolioSolve

    params, program = _large_book_program()
    node = TransportPortfolioSolve("live", params)
    model = node.build_model(program, params)
    quantities = [[2, 0] for _ in program["groups"]]
    for (i, j) in model.x:
        model.x[i, j].set_value(quantities[i][j] + (1e-6 if j == 0 else 0.))    # an incumbent within 1e-5
    with caplog.at_level(logging.WARNING):
        node._priced_incumbent(model)
    assert "rows Solve error" in caplog.text and "apart Solve error" in caplog.text, caplog.text
    assert "priced as a linear program (rows on)" in caplog.text
    assert not getattr(model, "_transport_priced_apart", False)
    _assert_restored(model)
    scored = TransportActionScore(program, {"parity_tolerance": .001}).evaluate(quantities)
    assert value(model.profit) == pytest.approx(scored["value"], abs=params["parity_tolerance"])


def test_without_uncertified_a_dollar_pricing_infeasibility_still_raises(monkeypatch):
    """Every other dollar program keeps appsi's raise on actions its pricing LP finds infeasible (the derived route)."""
    from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

    params, program = _over_cap_program()
    _on_the_cap(monkeypatch)
    selection = TransportPortfolioSolve("live", params).run(None, program)["selection"]
    certs = json.loads(json.dumps([{k: v for k, v in c.items() if k != "binding"}
                                   for c in selection.pop("certificates")]))
    actions = TransportPortfolioSolve.actions(json.loads(json.dumps(selection)))
    with pytest.raises(RuntimeError, match="no solution can be loaded"):
        TransportPortfolioSolve("raise", {**params, "incumbent_audit": "raise"}).derived(program, actions, certs)


def test_the_scorer_keeps_only_its_checked_copy_and_never_mutates_the_program():
    """Owner 2026-11-16 (memory only): the scorer no longer keeps a second whole-program copy beside the checked one.

    Its values, feasibility and identity equal a scorer given a private deep copy; the caller's program, whose utility
    terms carry ints that the check normalizes to floats in its own copy, is left exactly as it was (types included).
    """
    import copy

    from dskit.pipeline.libs.pyomo import TransportActionScore

    groups = [_bet_group("a"), _bet_group("b", p=.8, credit=90., loss=450., capacity=50)]
    joint = [{"id": "market:0", "weight": .5, "terms": {"a": [3], "b": [-2]}},
             {"id": "market:1", "weight": .5, "terms": {"a": [-3], "b": [2]}}]
    program = _kelly_program(groups, fraction=.5, joint=joint)
    before = copy.deepcopy(program)
    scorer = TransportActionScore(program, {"parity_tolerance": 1e-8})
    oracle = TransportActionScore(copy.deepcopy(program), {"parity_tolerance": 1e-8})
    assert not hasattr(scorer, "program")
    assert program == before and repr(program) == repr(before), "the caller's program is untouched, types included"
    assert scorer.utility["joint"] is not program["utility"]["joint"]
    assert all(type(v) is float for s in scorer.utility["joint"] for row in s["terms"].values() for v in row)
    assert scorer.program_identity == oracle.program_identity
    for q in ([[0], [0]], [[7], [3]], [[20], [0]], [[0], [20]]):
        assert repr(scorer.evaluate(q)) == repr(oracle.evaluate(q))
    assert scorer.check_feasible([[400], [50]]) == oracle.check_feasible([[400], [50]])


# ---------------------------------------------------------------------------
# ADR-0333: weighted_cvar is public, and the one committed fixture that pins the
# Julia recompute (DskitJuMP scenario_outcome, log_envelope) to its Python owners
# ---------------------------------------------------------------------------

#: The fixture the Julia suite reads; this test is the only thing that writes its values.
SCENARIO_PARITY = (pathlib.Path(__file__).parents[2] / "julia" / "DskitJuMP" / "test" / "fixtures"
                   / "scenario_parity.json")

#: The recompute cases: equally weighted scenarios, as DskitJuMP's scenario_outcome weighs
#: them. Case 1 of ADR-0333 at x = 2, an unequal book over two contracts, and a tail level
#: that lands exactly on a cumulative weight (the quantile rule's tie).
_PARITY_CVAR = (
    {"profit": [[20.0, 20.0, 20.0, -40.0]], "base_wealth": [1000.0] * 4, "units": [2], "alpha": 0.75},
    {"profit": [[30.0, -10.0, 5.0, -50.0, 12.0], [-5.0, 8.0, -2.0, 20.0, 1.0]],
     "base_wealth": [1000.0, 1010.0, 990.0, 1005.0, 995.0], "units": [3, 2], "alpha": 0.6},
    {"profit": [[7.0, -3.0, 1.0]], "base_wealth": [500.0, 520.0, 480.0], "units": [4], "alpha": 2 / 3},
)

#: The tangent cases: ADR-0333's knots 0.1, ..., 1.9 and acceptance 8's three points.
_PARITY_ENVELOPE = (
    {"points": [k / 10 for k in range(1, 20)], "w0": 1000.0},
    {"points": [0.5, 1.0, 2.0], "w0": 1000.0},
    {"points": [0.25, 0.8, 1.6], "w0": 1234.5},
)


def _scenario_parity():
    """The fixture's values from the Python owners: ``weighted_cvar`` and ``tangent_utility``.

    To regenerate the committed file (only when an owner's rule changes)::

        python -c "import json; from tests.pipeline_libs.test_pyomo import _scenario_parity, \\
            SCENARIO_PARITY; SCENARIO_PARITY.write_text(json.dumps(_scenario_parity(), indent=1) + '\\n')"
    """
    import numpy as np
    from dskit.pipeline.libs.pyomo import tangent_utility, weighted_cvar

    cvar_cases = []
    for case in _PARITY_CVAR:
        profit, base = np.asarray(case["profit"]), np.asarray(case["base_wealth"])
        n = len(base)
        wealth = base + np.asarray(case["units"], dtype=float) @ profit
        losses = float(np.mean(base)) - wealth
        weights = np.full(n, 1.0 / n)
        cvar, eta = weighted_cvar(losses, weights, case["alpha"])
        cvar_cases.append({**case, "losses": [float(v) for v in losses],
                           "weights": [float(v) for v in weights], "cvar": cvar, "eta": eta})
    envelope_cases = []
    for case in _PARITY_ENVELOPE:
        knots = np.asarray(case["points"]) * case["w0"]
        u, du = tangent_utility(knots, case["w0"], 1.0)
        envelope_cases.append({**case, "intercept": [float(v) for v in u - du * knots],
                               "slope": [float(v) for v in du]})
    return {"notes": "ADR-0333 parity: written from tests/pipeline_libs/test_pyomo.py "
                     "(_scenario_parity); read by julia/DskitJuMP/test/runtests.jl.",
            "cvar": cvar_cases, "envelope": envelope_cases}


def _differences(committed, regenerated, path="fixture"):
    """Every place two JSON values differ (floats beyond 1e-12), as ``(path, committed, regenerated)``."""
    if isinstance(regenerated, dict):
        if not isinstance(committed, dict) or committed.keys() != regenerated.keys():
            return [(path, committed, regenerated)]
        return [d for key in regenerated for d in _differences(committed[key], regenerated[key], f"{path}.{key}")]
    if isinstance(regenerated, list):
        if not isinstance(committed, list) or len(committed) != len(regenerated):
            return [(path, committed, regenerated)]
        return [d for i, (a, b) in enumerate(zip(committed, regenerated))
                for d in _differences(a, b, f"{path}[{i}]")]
    if isinstance(regenerated, float):
        ok = type(committed) in (int, float) and abs(committed - regenerated) <= 1e-12
    else:
        ok = type(committed) is type(regenerated) and committed == regenerated
    return [] if ok else [(path, committed, regenerated)]


def test_weighted_cvar_is_public_and_the_private_name_is_its_alias():
    from dskit.pipeline.libs import pyomo

    assert pyomo._weighted_cvar is pyomo.weighted_cvar
    assert "weighted_cvar" in pyomo.__all__


def test_the_scenario_parity_fixture_is_what_the_python_owners_give():
    """The Julia suite asserts its recompute against this file; here the file is pinned to Python."""
    regenerated = _scenario_parity()
    differences = _differences(json.loads(SCENARIO_PARITY.read_text(encoding="utf-8")), regenerated)
    assert not differences, f"(path, committed, regenerated): {differences!r}"
    first = regenerated["cvar"][0]
    assert first["losses"] == [-40.0, -40.0, -40.0, 80.0] and first["cvar"] == pytest.approx(80.0)
    assert regenerated["envelope"][1]["slope"] == pytest.approx([0.002, 0.001, 0.0005])
