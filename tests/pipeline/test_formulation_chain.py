"""Contract checks for the version 2 declaration: clock, state, kernels, boundary, updates."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from dskit.pipeline.base import ConfigError
from dskit.pipeline.formulation import load_declaration, validate_formulation

ROOT = Path(__file__).resolve().parents[2]
TINY = ROOT / "examples/pipeline/formulation-chain-tiny.json"
FACILITIES = ROOT / "examples/pipeline/formulation-facilities.json"


@pytest.fixture
def tiny():
    return json.loads(TINY.read_text(encoding="utf-8"))


def step(doc, name):
    return next(u for u in doc["updates"] if u["id"] == name)


def move(doc, name, before=None, after=None):
    """Move one update in the execution order."""
    item = step(doc, name)
    doc["updates"].remove(item)
    anchor = before or after
    index = [u["id"] for u in doc["updates"]].index(anchor)
    doc["updates"].insert(index if before else index + 1, item)


def refused(doc, *fragments):
    with pytest.raises(ConfigError) as caught:
        validate_formulation(doc)
    text = str(caught.value)
    for fragment in fragments:
        assert fragment in text, text


def test_version_one_example_is_unchanged_and_refuses_updates():
    doc = json.loads(FACILITIES.read_text(encoding="utf-8"))
    assert validate_formulation(doc) is None
    doc["updates"] = []
    refused(doc, "$.updates: unknown field")


def test_tiny_validates_and_prints(tiny):
    assert validate_formulation(tiny) is None
    result = subprocess.run([sys.executable, "-m", "dskit.pipeline.formulation", str(TINY)],
                            capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0 and "valid formulation" in result.stdout


ORDER_CASES = {
    "next read before the writer": lambda d: move(d, "map", before="count"),
    "cut read after the writer": lambda d: move(d, "settle", after="admit"),
}


@pytest.mark.parametrize("name", ORDER_CASES)
def test_order_rules(tiny, name):
    ORDER_CASES[name](tiny)
    refused(tiny, "$.updates[", "its writer comes")


def test_python_steps_come_first(tiny):
    move(tiny, "observe", after="settle")
    refused(tiny, "Python steps come first")


def test_write_rules(tiny):
    step(tiny, "count")["writes"].remove("M")
    refused(tiny, "assign target 'M' is not in writes")


def test_python_step_writes_only_boundary(tiny):
    step(tiny, "observe")["writes"] = ["M"]
    refused(tiny, "a python step writes only boundary files")


def test_julia_step_never_writes_boundary(tiny):
    step(tiny, "admit")["writes"].append("forecasts")
    refused(tiny, "never writes a boundary file")


def test_one_writer_per_state(tiny):
    step(tiny, "map")["writes"].append("M")
    refused(tiny, "'M' has two writers")


def test_retention_rules(tiny):
    del state(tiny, "Gamma")["retire_when"]
    refused(tiny, "$.state[3].retire_when: is required")
    tiny["state"][0]["retire_when"] = {"rule": "settled"}
    refused(tiny, "$.state[0].retire_when: unknown field")


def test_keyed_needs_key(tiny):
    del state(tiny, "pending")["key"]
    refused(tiny, "$.state[2].key: is required")


def state(doc, name):
    return next(s for s in doc["state"] if s["id"] == name)


def guard(doc):
    return next(o for o in doc["objectives"] if o["id"] == "envelope")["guards"][0]


def gamma_first(doc):
    gamma = state(doc, "Gamma")
    doc["state"].remove(gamma)
    doc["state"].insert(2, gamma)


#: Revision 1 refusals: each edit of the example and the located fragments it must report.
REVISION_ONE_REFUSALS = {
    "retire_when as text": (
        lambda d: state(d, "Gamma").update(retire_when="every forecast of the origin has settled"),
        "$.state[3].retire_when: expected an object"),
    "no_pending_key on a carried state": (
        lambda d: state(d, "Gamma")["retire_when"].update(state="M"),
        "$.state[3].retire_when.state: 'M' is not a keyed state declared earlier"),
    "axis outside version_by": (
        lambda d: state(d, "Gamma")["retire_when"].update(axis="g"),
        "$.state[3].retire_when.axis: the set of 'g' is 'G', not 'origin'"),
    "versioned before its keyed state": (
        gamma_first, "$.state[2].retire_when.state: 'pending' is not a keyed state declared earlier"),
    "keyed state with no_pending_key": (
        lambda d: state(d, "pending").update(
            retire_when={"rule": "no_pending_key", "state": "pending", "axis": "o"}),
        "$.state[2].retire_when.rule: a keyed state retires by 'settled'"),
    "unknown rule": (
        lambda d: state(d, "pending").update(retire_when={"rule": "later"}),
        "$.state[2].retire_when.rule: expected one of settled, no_pending_key"),
    "negative slack": (
        lambda d: guard(d).update(slack=-1), "$.objectives[1].guards[0].slack: expected a finite number >= 0"),
    "slack on an equality": (
        lambda d: guard(d)["check"].update(cmp="="),
        "$.objectives[1].guards[0].slack: a guard with slack compares with >= or <="),
    "derived range min above max": (
        lambda d: d["derived"][0].update(range={"min": 2, "max": 1}),
        "$.derived[0].range.min: must be no greater than $.derived[0].range.max"),
    "given range min above max": (
        lambda d: d["given"][3].update(range={"min": 2, "max": 1}),
        "$.given[3].range.min: must be no greater than $.given[3].range.max"),
}


@pytest.mark.parametrize("name", REVISION_ONE_REFUSALS)
def test_revision_one_refusals_are_located(tiny, name):
    edit, *fragments = REVISION_ONE_REFUSALS[name]
    assert validate_formulation(tiny) is None
    edit(tiny)
    refused(tiny, *fragments)


def given(doc, name):
    return next(g for g in doc["given"] if g["id"] == name)


#: A column ties a data given over the settled set to one field of the rows a record gains.
COLUMN_REFUSALS = {
    "column of a keyed state": (
        lambda d: given(d, "settled_cell").update(column={"state": "pending", "field": "reason"}),
        "$.given[12].column.state: 'pending' is not an append_only state"),
    "column field not in the record": (
        lambda d: given(d, "settled_cell")["column"].update(field="zz"),
        "$.given[12].column.field: 'zz' is not a field of 'H'"),
    "column of another type": (
        lambda d: given(d, "settled_cell")["column"].update(field="u"),
        "$.given[12].column.field: 'u' is float64, the given is int64"),
    "column on a param": (
        lambda d: given(d, "zeta").update(column={"state": "H", "field": "u"}),
        "$.given[10].column: a column is a data given over one index"),
    "assign to a given that is no column": (
        lambda d: step(d, "settle")["assign"][0]["target"].update(ref="theta"),
        "$.updates[4].assign[0].target.ref: 'theta' is not a state symbol or a column of a written record"),
    "assign to a column of a record the step does not write": (
        lambda d: step(d, "count")["assign"].append(
            {"target": {"ref": "settled_w", "at": ["j"]}, "value": {"num": 0}}),
        "$.updates[5].assign[2].target: assign target 'settled_w' is not in writes"),
}


COLUMN_REFUSALS["a column used before its record's writer"] = (
    lambda d: move(d, "count", before="settle"),
    "$.updates[4].assign[0].value: column 'settled_cell' of 'H' is used before the step that writes 'H'")


@pytest.mark.parametrize("name", COLUMN_REFUSALS)
def test_column_refusals_are_located(tiny, name):
    edit, *fragments = COLUMN_REFUSALS[name]
    edit(tiny)
    refused(tiny, *fragments)


def test_retire_rules_slack_and_ranges_validate_in_the_example(tiny):
    assert state(tiny, "pending")["retire_when"] == {"rule": "settled"}
    assert state(tiny, "Gamma")["retire_when"] == {"rule": "no_pending_key", "state": "pending", "axis": "o"}
    assert guard(tiny)["slack"] == 1e-9
    assert tiny["derived"][0]["range"] == {"min": 0, "min_open": True}
    guard(tiny)["check"]["cmp"] = "<="
    assert validate_formulation(tiny) is None


def test_the_chain_validator_overrides_hooks_never_the_template():
    from dskit.pipeline.formulation import _ChainValidator, _Validator
    assert "_validate" not in _ChainValidator.__dict__
    for hook in ("_check_given", "_check_decisions", "_check_derived", "_check_objective",
                 "_check_constraints", "_check_bound_dependencies"):
        assert hook in _Validator.__dict__ and hook in _ChainValidator.__dict__, hook
    assert (_Validator._VERSION, _ChainValidator._VERSION) == (1, 2)
    assert "objective" in _Validator._ROOT and "objectives" in _ChainValidator._ROOT


def test_limits_are_the_at_most_sizes():
    assert load_declaration(TINY).limits() == {"K": 4}


def test_dispatch_calls_the_handler_of_the_node_kind():
    from dskit.pipeline.formulation import Algebra

    class Handler:
        def on_num(self, node):
            return ("num", node["num"])

        def on_size(self, node):
            return ("size", node["size"])

    assert Algebra.dispatch({"num": 3}, Handler()) == ("num", 3)
    assert Algebra.dispatch({"size": "G"}, Handler()) == ("size", "G")
    with pytest.raises(ValueError, match="not an algebra node"):
        Algebra.dispatch({"neither": 1}, Handler())


def test_objective_names_declared_component(tiny):
    tiny["objectives"][1]["components"] = ["nowhere"]
    refused(tiny, "unknown component 'nowhere'")


def test_count_uses_only_num_size_op(tiny):
    tiny["counts"][0]["value"] = {"ref": "zeta"}
    refused(tiny, "$.counts[0].value", "only num, size and op")


def test_elementwise_refuses_kernel_call(tiny):
    assign = step(tiny, "map")["assign"][0]
    assign["value"] = {"call": "map_values", "args": [{"num": 1}]}
    refused(tiny, "elementwise", "map_values")


def test_at_list_must_match_axes(tiny):
    tiny["constraints"][0]["rhs"]["algebra"]["args"][1]["sum"]["args"][0]["at"] = ["c"]
    refused(tiny, "expected 2 indices")


def reason_values(doc):
    return next(f for f in doc["boundary"][0]["fields"] if f["id"] == "reason")["values"]


def test_bounded_dates_are_date_fields(tiny):
    tiny["boundary"][0]["bounded_date_fields"].append("cell")
    refused(tiny, "bounded_date_fields", "'cell'")


def test_reason_values_need_a_disposition(tiny):
    del reason_values(tiny)[1]["disposition"]
    refused(tiny, "disposition: is required")


@pytest.mark.parametrize("change", ["two", "none"])
def test_exactly_one_issued_value(tiny, change):
    values = reason_values(tiny)
    values[1 if change == "two" else 0]["disposition"] = "issued" if change == "two" else "held"
    refused(tiny, "exactly one issued")


def test_guard_refs_params_of_its_own_program(tiny):
    tiny["objectives"][0]["guards"] = [{
        "id": "bad", "definition": "A guard on another program's param.",
        "check": {"cmp": ">=", "args": [{"outcome": "min_wealth"}, {"ref": "wealth_floor"}]}}]
    refused(tiny, "guards[0]", "wealth_floor")
    tiny["objectives"][0]["guards"][0]["check"]["args"][1] = {"ref": "profit", "at": ["c", "s"]}
    refused(tiny, "guards[0]", "profit")


def test_outcome_only_in_a_guard(tiny):
    tiny["constraints"][3]["rhs"]["algebra"] = {"outcome": "min_wealth"}
    refused(tiny, "outcome", "only in a guard")


def test_state_reference_needs_its_read(tiny):
    step(tiny, "map")["reads"] = [{"id": "M", "at": "next"}]
    refused(tiny, "reads", "'A'")


def test_notes_is_not_a_key(tiny):
    tiny["notes"] = "x"
    refused(tiny, "$.notes: unknown field")


def test_counts_from_sizes():
    decl = load_declaration(TINY)
    assert decl.count("counters") == (8, False)
    assert decl.count("map_values") == (6, False)
    big = decl.count("counters", sizes={"G": 256, "Q": 11})
    assert big == (3072, False)
    assert decl.count("map_values", sizes={"G": 256, "Q": 11}) == (2816, False)
    assert decl.count("counters", sizes={"G": {"at_most": 256}, "Q": 11}) == (3072, True)


def test_program_params():
    decl = load_declaration(TINY)
    assert decl.program_params("mean") == ("alpha", "beta")
    assert decl.program_params("envelope") == ("alpha", "beta", "wealth_floor", "utility_cap")


def test_declaration_is_read_only_and_hashed():
    decl = load_declaration(TINY)
    decl.state[0]["id"] = "changed"
    assert decl.state[0]["id"] == "M"
    other = json.loads(TINY.read_text(encoding="utf-8"))
    other["purpose"] += " x"
    assert load_declaration(TINY).hash != load_declaration_from(other).hash


def load_declaration_from(obj):
    from dskit.pipeline.formulation import Declaration
    validate_formulation(obj)
    return Declaration(obj)


MALFORMED = [
    (("constraints",), None), (("constraints",), "text"), (("decisions", 0), "text"), (("given", 12), None),
    (("sets", 5, "indices"), 7), (("objectives", 1, "components"), 7), (("objectives", 1, "guards"), 7),
    (("updates", 3, "writes", 0), {}), (("updates", 6, "reads", 0, "at"), {}), (("updates", 7, "forall"), None),
    (("updates", 5, "assign", 0, "target", "at"), None), (("boundary", 0, "date_fields"), None),
    (("boundary", 1, "bounded_date_fields", 0), []), (("derived", 0), {}),
    (("objectives", 1, "guards", 0, "check", "args"), None),
]


@pytest.mark.parametrize("path,value", MALFORMED)
def test_a_malformed_declaration_is_reported_never_raised(tiny, path, value):
    parent = tiny
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ConfigError):
        validate_formulation(tiny)
