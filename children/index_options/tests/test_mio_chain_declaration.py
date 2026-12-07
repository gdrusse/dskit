"""The child's chain declaration, its generated LaTeX and Julia, and its two run configs (ADR-0334 addendum 1, U5b).

Synthetic only: nothing here reads a data file. The generated files are checked byte for byte
by the builder's own `check`; the assertions below are the hand-checkable parts of the build plan.
"""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

from dskit.pipeline.formulation import load_declaration
from dskit.pipeline.formulation_build import FormulationBuild, JuliaEmitter, TexEmitter
from dskit.pipeline.libs.jump import JuliaRun

CHILD = Path(__file__).resolve().parents[1]
ROOT = CHILD.parents[1]
DECLARATION = CHILD / "configs/mio-chain.json"
TEMPLATE = CHILD / "configs/mio-chain-run-template.json"
SYNTHETIC = CHILD / "configs/mio-chain-run-synthetic.json"
ABLATION = CHILD / "configs/mio-chain-run-ablation-synthetic.json"
PLACEBO = CHILD / "configs/mio-chain-run-placebo-synthetic.json"
TEX = CHILD / "docs/explanations/archive/mio-chain-20261130/generated"
JULIA = CHILD / "julia/MioChain/src/generated"
STEP_IDS = ("centre", "copula", "scenarios", "solve")


def run_module(*args):
    return subprocess.run([sys.executable, "-m", *args], cwd=ROOT, capture_output=True, text=True)


def directories(tex=TEX, julia=JULIA):
    return ["--tex", str(tex), "--julia", str(julia)]


def tex(name):
    return (TEX / name).read_text(encoding="utf-8")


def steps_jl():
    return (JULIA / "steps.jl").read_text(encoding="utf-8")


def declared_step(step_id):
    return next(s for s in load_declaration(DECLARATION).updates if s["id"] == step_id)


# --- acceptance 1: valid, and the generated files are the builder's -------------------------------

def test_the_declaration_is_a_valid_formulation():
    result = run_module("dskit.pipeline.formulation", str(DECLARATION))
    assert result.returncode == 0 and "valid formulation" in result.stdout


def test_the_generated_files_match_the_declaration():
    result = run_module("dskit.pipeline.formulation_build", "check", str(DECLARATION), *directories())
    assert result.returncode == 0, result.stderr


def test_one_changed_byte_fails_the_check_naming_the_file(tmp_path):
    tex_copy, julia_copy = tmp_path / "tex", tmp_path / "julia"
    shutil.copytree(TEX, tex_copy)
    shutil.copytree(JULIA, julia_copy)
    target = julia_copy / "steps.jl"
    data = bytearray(target.read_bytes())
    data[-2] = ord("x") if data[-2] != ord("x") else ord("y")
    target.write_bytes(bytes(data))
    result = run_module("dskit.pipeline.formulation_build", "check", str(DECLARATION),
                        *directories(tex_copy, julia_copy))
    assert result.returncode == 1 and "julia/steps.jl" in result.stderr
    assert "tex/" not in result.stderr


def test_every_generated_file_is_written_by_the_build():
    build = FormulationBuild(load_declaration(DECLARATION), {"tex": TexEmitter(), "julia": JuliaEmitter()})
    files = build.files()
    assert sorted(p.name for p in TEX.iterdir()) == sorted(files["tex"])
    assert sorted(p.name for p in JULIA.iterdir()) == sorted(files["julia"])


# --- acceptance 2: the counts -----------------------------------------------------------------------

@pytest.mark.parametrize("macro, text", [
    ("countReturnWindow", "704"), ("countCounters", "at most 3,072"), ("countMapValues", "at most 2,816"),
    ("countCellPairs", "at most 32,640"), ("countJointRecord", "at most 273,920")])
def test_counts_are_macros_of_the_declared_sizes(macro, text):
    assert "\\newcommand{\\" + macro + "}{" + text + "}" in tex("counts.tex")


def test_the_counts_follow_their_formulas():
    d = load_declaration(DECLARATION)
    assert d.count("return_window") == (22 * 32, False)
    assert d.count("counters") == ((1 + 11) * 256, True)
    assert d.count("map_values") == (11 * 256, True)
    assert d.count("cell_pairs") == (256 * 255 // 2, True)
    assert d.count("joint_record") == (256 * 1070, True)
    sizes = d.sizes()
    assert sizes["N"] == 32 and sizes["C"] == {"at_most": 256} and sizes["Q"] == 11
    assert sizes["Q_market"] == 19 and sizes["E"] == 5 and sizes["Y"] == 3 and sizes["L"] == 22
    assert sizes["scenario"] is None and sizes["contract"] is None and sizes["knot"] is None


# --- acceptance 3: the fragments --------------------------------------------------------------------

def test_update_order_labels():
    labels = re.findall(r"\\item\[(\w+)\.\]", tex("update-order.tex"))
    assert labels[:11] == ["1", "2", "6", "7", "3", "4", "5", "5a", "8a", "8", "9"]
    assert labels == labels[:11] + ["12"]


def test_carried_state_names_the_pending_store_and_both_retire_sentences():
    text = tex("carried-state.tex")
    assert "keyed by $(a, g)$" in text
    assert "A row is retired after the cutoff at which it settles." in text
    assert "retired when the pending store holds no row of that origin" in text
    assert len(re.findall(r"\\item\[", text)) == 6


def test_boundary_lists_four_tables_and_three_reasons():
    text = tex("boundary.tex")
    assert re.findall(r"\\paragraph\{File \\texttt\{(\w+)\}", text) == ["forecasts", "settlements", "sessions", "quotes"]
    for reason, disposition in (("issued", "issued"), ("no\\_inputs", "held"), ("settles\\_past\\_seal", "dropped")):
        assert re.search(rf"\\texttt{{{re.escape(reason)}}} \({disposition}\)", text), reason


def test_program_shows_the_floor_guard_with_its_slack():
    text = tex("program.tex")
    assert "guard \\texttt{floor\\_held}" in text and "relative slack of 1e-09" in text


def test_update_3_shows_u_w_and_hmax():
    text = tex("update-3.tex")
    assert "u_{j} = " in text and "w_{j} = " in text and "h^{\\max}_{g,d'} = \\max" in text


def test_update_8a_states_the_sample_rule():
    text = tex("update-8a.tex")
    assert "\\begin{equation}\nn_{g} = \\left\\lfloor" in text
    assert "origin order" in text and "1, 1 + " in text


# --- acceptance 4: declared reads and kernel refs ---------------------------------------------------

READS = {"centre": [("H", "next"), ("M", "next"), ("hmax", "next")], "copula": [("H", "next"), ("pending", "next")],
         "scenarios": [("Gamma", "next"), ("pending", "next")], "solve": []}
KERNELS = {"centre": "DskitChain.centre!", "copula": "DskitChain.refit_copula!", "scenarios": "DskitChain.scenarios!",
           "solve": "DskitChain.solve!", "settle": "DskitChain.settle!", "count": "DskitChain.count!",
           "map": "DskitChain.remap!", "admit": "DskitChain.admit!"}


def julia_reads(pairs):
    return "(" + "".join(f"(:{i}, :{at}), " for i, at in pairs)[:-2] + ("," if len(pairs) == 1 else "") + ")"


def test_the_declaration_carries_the_solve_time_reads_and_the_kernel_refs():
    d = load_declaration(DECLARATION)
    kernels = {k["id"]: k["ref"] for k in d.kernels}
    labels = {}
    for step in d.updates:
        labels[step["id"]] = step["label"]
        if step["id"] in READS:
            assert [(r["id"], r["at"]) for r in step["reads"]] == READS[step["id"]]
            assert step["writes"] == []
        if step["id"] in KERNELS:
            assert kernels[step["implementation"]["ref"]] == KERNELS[step["id"]]
    assert [labels[i] for i in STEP_IDS] == ["8a", "8", "9", "12"]


def test_the_generated_steps_carry_the_reads_and_call_the_kernels():
    text = steps_jl()
    for step_id, label in zip(STEP_IDS, ("8a", "8", "9", "12")):
        line = next(x for x in text.splitlines() if x.startswith(f"    StepSpec(:{step_id}, "))
        assert f'"{label}", "{label}", AtSolve(), Local(), {julia_reads(READS[step_id]) if READS[step_id] else "()"}, ())' in line
    for step_id, ref in KERNELS.items():
        assert f"step!(::Val{{:{step_id}}}, view, tick, env) = {ref}(view, tick, env)" in text


# --- the declaration's own content ------------------------------------------------------------------

def test_the_joint_record_row_and_the_pending_fields():
    d = load_declaration(DECLARATION)
    state = {s["id"]: s for s in d.state}
    assert [s["id"] for s in d.state] == ["M", "A", "pending", "Gamma", "H", "hmax"]
    assert [f["id"] for f in state["H"]["fields"]] == ["a", "g", "u", "w"]
    assert [f["id"] for f in state["pending"]["fields"]] == ["reason", "weights", "centres", "widths", "level", "scale"]
    assert state["pending"]["key"] == ["a", "g"] and state["pending"]["retire_when"] == {"rule": "settled"}
    assert state["Gamma"]["retire_when"] == {"rule": "no_pending_key", "state": "pending", "axis": "a"}


def test_the_forecast_and_quote_tables_carry_the_childs_fields():
    d = load_declaration(DECLARATION)
    tables = {b["id"]: b for b in d.boundary}
    forecast = [f["id"] for f in tables["forecasts"]["fields"]]
    for field in ("expiry", "settle_date", "calendar_days", "sessions_to_expiry"):
        assert field in forecast
    assert tables["forecasts"]["bounded_date_fields"] == ["origin_date"]
    quotes = {f["id"]: f["type"] for f in tables["quotes"]["fields"]}
    assert quotes == {"session": "int64", "session_date": "date", "cell": "int64", "kind": "string",
                      "strike": "float64", "bid": "float64", "ask": "float64", "bid_size": "int64",
                      "ask_size": "int64", "multiplier": "float64"}
    assert tables["quotes"]["bounded_date_fields"] == ["session_date"]


def test_the_envelope_program_guard_and_range():
    d = load_declaration(DECLARATION)
    envelope = next(o for o in d.objectives if o["id"] == "envelope")
    guard = only(envelope["guards"])
    assert guard["id"] == "floor_held" and guard["slack"] == 1e-9
    assert next(x for x in d.derived if x["id"] == "w0")["range"] == {"min": 0, "min_open": True}
    assert [o["id"] for o in d.objectives] == ["mean", "envelope"]


def only(items):
    (item,) = items
    return item


# --- acceptance 9: the run configs ------------------------------------------------------------------

def config(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", [TEMPLATE, SYNTHETIC, ABLATION, PLACEBO])
def test_both_run_configs_pass_the_launchers_shape_check(path):
    assert JuliaRun(path)._shape_problems() == []


@pytest.mark.parametrize("path", [TEMPLATE, SYNTHETIC, ABLATION, PLACEBO])
def test_both_run_configs_pin_the_declarations_bytes(path):
    assert config(path)["declaration"]["path"] == DECLARATION.name
    assert not [line for line in JuliaRun(path).problems() if line.startswith("declaration")]


@pytest.mark.parametrize("path", [TEMPLATE, SYNTHETIC, ABLATION, PLACEBO])
def test_the_real_data_authorisation_is_null(path):
    boundary = config(path)["boundary"]
    assert "real_data_authorisation" in boundary and boundary["real_data_authorisation"] is None


def test_the_sources_and_the_calendar_start():
    template, synthetic = config(TEMPLATE)["boundary"], config(SYNTHETIC)["boundary"]
    assert synthetic["source"] == "synthetic" and template["source"] == "pipeline"
    assert "calendar_start" in template and template["calendar_start"] is None
    assert synthetic["calendar_start"] == "2019-12-26" and synthetic["read_bound"] == "2020-04-01"
    assert template["read_bound"] is None


def test_the_synthetic_plan_names_module_mio_chain():
    plan = JuliaRun(SYNTHETIC).plan()
    assert re.fullmatch(r"[0-9a-f]{64}", plan["hash"])
    assert "using MioChain; exit(MioChain.main())" in plan["command"]
    assert any(part.endswith("julia/MioChain") for part in plan["command"])


def test_the_synthetic_config_settings():
    doc = config(SYNTHETIC)
    assert doc["julia"]["module"] == "MioChain" and doc["task"] == "chain"
    assert doc["chain"]["cells"] == ["A:1", "B:1"]
    assert doc["chain"]["tables"]["books"] == ["quotes"]
    settings = doc["settings"]
    assert len(settings["thresholds"]) == load_declaration(DECLARATION).sizes()["Q"]
    assert settings["thresholds"] == sorted(settings["thresholds"]) and settings["thresholds"][0] == 0.01
    assert settings["thresholds"][-1] == 0.99 and settings["zeta"] == 2
    program = settings["program"]
    assert program["name"] == "mio_chain_envelope" and program["data_builders"] == ["log_envelope"]
    assert program["outcome"] == "scenario_wealth" and settings["book"]["name"] == "option_book"


def test_the_ablation_config_is_the_synthetic_run_with_its_arms():
    doc, base = config(ABLATION), config(SYNTHETIC)
    arms = doc["settings"].pop("arms")
    assert [a["name"] for a in arms] == ["envelope", "e_cvar", "e_cvar_scaled", "cash", "equal_risk", "greedy"]
    assert [a.get("program") for a in arms[:3]] == ["mio_chain_envelope", "mio_chain_mean", "mio_chain_mean"]
    assert arms[2]["scale_beta"] == 0.04 < base["settings"]["program"]["params"]["beta"]
    assert [a.get("rule") for a in arms[3:]] == ["cash", "equal_risk", "greedy"]
    assert {k: v for k, v in doc.items() if k != "notes"} == {k: v for k, v in base.items() if k != "notes"}


def test_the_placebo_config_is_the_synthetic_run_on_the_pricing_law():
    doc, base = config(PLACEBO), config(SYNTHETIC)
    assert doc["settings"].pop("placebo") == {"standard_errors": 3}
    scenarios = doc["settings"]["scenarios"]
    assert scenarios.pop("source") == "pricing_law" and scenarios.pop("count") == 4000
    base["settings"]["scenarios"].pop("count")
    assert {k: v for k, v in doc.items() if k != "notes"} == {k: v for k, v in base.items() if k != "notes"}


def test_the_template_leaves_the_owner_settings_null():
    doc = config(TEMPLATE)
    s = doc["settings"]
    nulls = [s["zeta"], s["copula"], s["centring"]["alpha"], s["program"]["params"]["alpha"],
             s["program"]["params"]["beta"], s["scenarios"]["count"], s["program"]["data"]["knots"],
             doc["chain"]["cells"], doc["boundary"]["calendar_start"], doc["boundary"]["read_bound"]]
    assert all(value is None for value in nulls)
    assert s["thresholds"] == config(SYNTHETIC)["settings"]["thresholds"]
