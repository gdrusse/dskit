"""The builder writes the LaTeX and the Julia of one version 2 declaration from the same tree."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

from dskit.pipeline.formulation import Declaration, load_declaration, validate_formulation
from dskit.pipeline.formulation_build import (
    FormulationBuild, GenerationError, JuliaEmitter, TexEmitter)

ROOT = Path(__file__).resolve().parents[2]
TINY = ROOT / "examples/pipeline/formulation-chain-tiny.json"
TEX_GOLDEN = ROOT / "tests/pipeline/fixtures/formulation-chain-tiny/tex"
JULIA_GOLDEN = ROOT / "julia/DskitChain/test/generated"
SETUP = {"DEPOT": "/home/russell/mnt/mio-ls-runs/julia-depot-claude:/home/russell/.julia"}


def build(declaration=None, sizes=None):
    declaration = declaration or load_declaration(TINY)
    return FormulationBuild(declaration, {"tex": TexEmitter(sizes=sizes), "julia": JuliaEmitter()})


def declaration_with(edit):
    obj = json.loads(TINY.read_text(encoding="utf-8"))
    edit(obj)
    validate_formulation(obj)
    return Declaration(obj)


def tex(name):
    return build().files()["tex"][name]


def test_counts_come_from_the_declared_sizes():
    text = tex("counts.tex")
    assert r"\newcommand{\sizeG}{2}" in text and r"\newcommand{\sizeQ}{3}" in text
    assert r"\newcommand{\countCounters}{8}" in text
    assert r"\newcommand{\countMapValues}{6}" in text
    big = build(sizes={"G": 256, "Q": 11}).files()["tex"]["counts.tex"]
    assert r"\countCounters}{3,072}" in big and r"\countMapValues}{2,816}" in big
    atmost = build(sizes={"G": {"at_most": 256}, "Q": 11}).files()["tex"]["counts.tex"]
    assert r"\countCounters}{at most 3,072}" in atmost


def test_update_order_block():
    text = tex("update-order.tex")
    python, julia = text.index("Python"), text.index("Julia")
    assert python < julia
    labels = re.findall(r"\\item\[(\w+)\.\]", text)
    assert labels == ["1", "2", "6", "7", "3", "4", "5", "5a", "8a", "8", "9", "11"]
    settle = next(line for line in text.splitlines() if line.startswith(r"\item[3.]"))
    assert "P_{o,g}" in settle and r"\Gamma_{g,q}^{(d)}" in settle
    assert r"(a,\allowbreak g,\allowbreak u,\allowbreak w)" in settle  # a long row may wrap
    assert "version" in settle


def test_carried_state_lists_every_symbol():
    text = tex("carried-state.tex")
    assert len(re.findall(r"\\item\[", text)) == 6
    assert "keyed by $(o, g)$" in text and "reason" in text and "weights" in text


def test_boundary_lists_dispositions():
    text = tex("boundary.tex")
    for reason, disposition in (("issued", "issued"), ("no\\_inputs", "held"), ("settles\\_past\\_seal", "dropped")):
        assert re.search(rf"\\texttt{{{re.escape(reason)}}} \({disposition}\)", text), text


def test_map_update_renders_the_assign():
    text = tex("update-5.tex")
    assert r"\Gamma_{g,q}^{(d')} = \frac{A_{g,q}^{(d')} + \zeta\,\theta_{q}}{M_{g}^{(d')} + \zeta}" in text


def test_program_tex_has_one_guard_line():
    text = tex("program.tex")
    assert text.count("checked after the solve") == 1
    assert "floor\\_held" in text and r"\underline{W}" in text
    guard_line = next(line for line in text.splitlines() if "floor\\_held" in line)
    assert "within a relative slack of 1e-09" in guard_line


def julia(name):
    return build().files()["julia"][name]


def test_state_specs_carry_the_retire_rule():
    text = julia("state.jl")
    assert "StateSpec(:M, CarriedRetention, (:g,), Int64, Never())" in text
    pending = next(line for line in text.splitlines() if line.strip().startswith("StateSpec(:pending,"))
    gamma = next(line for line in text.splitlines() if line.strip().startswith("StateSpec(:Gamma,"))
    assert pending.rstrip().endswith("WhenSettled()),") and gamma.rstrip().endswith("WhenNoKey(:pending, 1)),")
    assert text.index("StateSpec(:pending,") < text.index("StateSpec(:Gamma,")


def test_retire_sentences_come_from_the_rule_table():
    text = tex("carried-state.tex")
    gamma = next(line for line in text.splitlines() if line.startswith(r"\item[$\Gamma"))
    pending = next(line for line in text.splitlines() if line.startswith(r"\item[$P"))
    assert "retired when the pending store holds no row of that origin" in gamma
    assert "retired after the cutoff at which it settles" in pending
    for line in text.splitlines():
        if line.startswith((r"\item[$M", r"\item[$A", r"\item[$H", r"\item[$h")):
            assert "retired" not in line, line


def equations(text):
    return re.findall(r"\\begin\{equation\}\n(.*?)\n\\end\{equation\}", text)


def test_settle_update_displays_u_w_and_hmax():
    text = tex("update-3.tex")
    lefts = [line.split(" = ", 1)[0] for line in equations(text)]
    assert lefts == ["u_{j}", "w_{j}", "h_{g}^{(d')}"]
    u, w, h = equations(text)
    assert "a_{j}" in u and "y_{j}" in u and "a_{j}" in w and "u_{j}" in w
    assert r"\max" in h and r"d^{*}_{i} - a_{i}" in h and r"h_{g}^{(d)}" in h
    assert "(a_{j}, g_{j}, u_{j}, w_{j})" in text
    held = [s for s in re.split(r"(?<=\.) ", text) if "held" in s]
    assert len(held) == 1 and "counted" in held[0] and "skipped" in held[0]
    admit = tex("update-5a.tex")
    assert all(word in admit for word in ("issued", "held", "dropped"))


def test_solve_time_steps_declare_their_reads_and_name_the_package_kernels():
    text = julia("steps.jl")
    for spec in ('StepSpec(:centre, "8a", "8a", AtSolve(), Local(), ((:H, :next), (:M, :next), (:hmax, :next)), ())',
                 'StepSpec(:copula, "8", "8", AtSolve(), Local(), ((:H, :next), (:pending, :next)), ())',
                 'StepSpec(:scenarios, "9", "9", AtSolve(), Local(), ((:Gamma, :next), (:pending, :next)), ())',
                 'StepSpec(:solve, "11", "11", AtSolve(), Local(), (), ())'):
        assert spec in text
    for step, kernel in (("centre", "centre!"), ("copula", "refit_copula!"), ("scenarios", "scenarios!"),
                         ("solve", "solve!")):
        assert f"step!(::Val{{:{step}}}, view, tick, env) = DskitChain.{kernel}(view, tick, env)" in text
    assert (JULIA_GOLDEN / "steps.jl").read_text(encoding="utf-8") == text


def test_centre_update_states_the_sample_rule():
    text = tex("update-8a.tex")
    reads = next(line for line in text.splitlines() if line.startswith("It reads"))
    assert "M_{g}" in reads and "h_{g}" in reads
    assert any(r"\lfloor" in line for line in equations(text))
    assert "origin order" in text and "1, 1 + " in text
    assert (TEX_GOLDEN / "update-8a.tex").read_text(encoding="utf-8") == text


def test_boundary_tables_and_limits():
    text = julia("boundary.jl")
    assert text.count("BoundarySpec(") == 4
    for table in (":forecasts", ":settlements", ":sessions", ":offers"):
        assert f"BoundarySpec({table}," in text
    assert ":origin => Int64" in text and ":known_session => Int64" in text and ":quarter => Bool" in text
    assert text.rstrip().endswith("Dict{Symbol,Int}(:K => 4))")


def test_conformance_golden_reads_the_trace():
    text = julia("conformance.jl")
    assert "function conformance_env(entry, settings)" in text
    assert "conformance_failures(run) =" in text and "DskitChain.check_references(run.trace," in text
    assert "run.cases" not in text and "case.actual" not in text
    assert "enumerate(run.ticks)" not in text
    for name in ("M_cut", "A_cut", "M_next", "A_next", "settled_cell", "settled_u", "size_J", "zeta", "theta"):
        assert f"{name} = " in text, name
    assert "settings.theta" in text and "settings.zeta" in text
    assert "WhenNoKey(:pending, 1)" in text


def count_assign(obj, position):
    return next(u for u in obj["updates"] if u["id"] == "count")["assign"][position]


def count_over_origins(obj):
    """Make M's reference count over the origins, a set nothing in a trace can size."""
    count_assign(obj, 0)["value"]["args"][1] = {"count": {"cmp": "=", "args": [{"ref": "o"}, {"ref": "g"}]},
                                                "over": ["o"]}


def count_outcomes(obj):
    """Make A's reference read the outcomes: a given over the settled rows that is no column of them."""
    condition = count_assign(obj, 1)["value"]["args"][1]["count"]["and"][1]
    condition["args"][0] = {"ref": "settled_outcome", "at": ["j"]}


def read_map_at_cut(obj):
    """Make M's reference read a versioned state, which a trace holds no single value of."""
    step = next(u for u in obj["updates"] if u["id"] == "count")
    step["reads"].append({"id": "Gamma", "at": "cut"})
    count_assign(obj, 0)["value"]["args"][0] = {"ref": "Gamma", "at": ["g", "q"], "when": "cut"}


@pytest.mark.parametrize("edit,fragment", [
    (count_outcomes, "'settled_outcome'"),
    (count_over_origins, "'origin'"),
    (read_map_at_cut, "'Gamma'"),
])
def test_a_conformance_input_without_a_source_refuses_generation(edit, fragment):
    with pytest.raises(GenerationError, match=fragment):
        build(declaration_with(edit)).files()


def test_the_builder_widens_every_comparison_a_slack_may_carry():
    from dskit.pipeline import formulation, formulation_build
    assert set(formulation_build._SLACK_SIDE) == set(formulation._SLACK_COMPARISONS)
    assert set(formulation_build._RETIRE_TEXT) == set(formulation._RETIRE_RULES)
    assert set(formulation_build._RETIRE_JULIA) == {None, *formulation._RETIRE_RULES}


def test_program_julia_carries_the_slack_and_the_derived_range():
    text = julia("program.jl")
    assert "(outcome.min_wealth >= params.wealth_floor - 1e-09 * max(1.0, abs(params.wealth_floor)))" in text
    mean = text.split("struct DeclaredTinyEnvelope")[0]
    assert 'DskitJuMP.refuse("bad_data", "every w0 must be in (0, inf]")' in mean


def test_goldens_match_and_check_names_a_changed_file(tmp_path):
    directories = {"tex": TEX_GOLDEN, "julia": JULIA_GOLDEN}
    assert build().check(directories) == []
    copy = {"tex": tmp_path / "tex", "julia": tmp_path / "julia"}
    shutil.copytree(TEX_GOLDEN, copy["tex"])
    shutil.copytree(JULIA_GOLDEN, copy["julia"])
    target = copy["tex"] / "update-5.tex"
    target.write_bytes(target.read_bytes() + b" ")
    assert build().check(copy) == ["tex/update-5.tex"]
    result = subprocess.run(
        [sys.executable, "-m", "dskit.pipeline.formulation_build", "check", str(TINY),
         "--tex", str(copy["tex"]), "--julia", str(copy["julia"])],
        capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 1 and "update-5.tex" in result.stderr


def test_write_then_check_exits_zero(tmp_path):
    arguments = [str(TINY), "--tex", str(tmp_path / "t"), "--julia", str(tmp_path / "j")]
    for verb in ("write", "check"):
        result = subprocess.run([sys.executable, "-m", "dskit.pipeline.formulation_build", verb, *arguments],
                                capture_output=True, text=True, cwd=ROOT)
        assert result.returncode == 0, result.stderr


def test_header_hash_follows_the_declaration():
    first = build().files()
    other = declaration_with(lambda o: o.update(purpose=o["purpose"] + " More."))
    second = build(other).files()
    assert set(first["tex"]) == set(second["tex"])
    assert all(first[k][n].splitlines()[0] != second[k][n].splitlines()[0]
               for k in first for n in first[k])


def row(obj, name):
    return next(c for c in obj["constraints"] if c["id"] == name)


def test_opaque_program_row_refuses_generation():
    def edit(obj):
        row(obj, "cvar")["rhs"] = {"text": "beta w0", "refs": ["beta", "w0"], "over": []}
    with pytest.raises(GenerationError, match="constraint 'cvar'"):
        build(declaration_with(edit)).files()


def test_nonaffine_program_row_refuses_generation():
    def edit(obj):
        node = {"op": "*", "args": [{"ref": "units", "at": ["c"]}, {"ref": "units", "at": ["c"]}]}
        row(obj, "cap")["lhs"] = {"algebra": {"sum": node, "over": ["c"]}}
    with pytest.raises(GenerationError, match="constraint 'cap'"):
        build(declaration_with(edit)).files()


def test_program_julia_has_two_structs_and_the_guard():
    text = build().files()["julia"]["program.jl"]
    assert text.count("<: DskitJuMP.Program") == 2
    mean, envelope = text.split("struct DeclaredTinyEnvelope")
    assert 'DskitJuMP.param_names(::DeclaredTinyMean) = ("alpha", "beta")' in mean
    assert "check_outcome(::DeclaredTinyMean" not in text
    assert 'DskitJuMP.param_names(::DeclaredTinyEnvelope) = ("alpha", "beta", "wealth_floor", "utility_cap")' in text
    assert "check_outcome(::DeclaredTinyEnvelope" in text and "floor_held" in text
    assert "utility" not in mean.split("DskitJuMP.build!")[1]


@pytest.mark.skipif(shutil.which("julia") is None and not (Path.home() / ".local/bin/julia").exists(),
                    reason="julia is not installed")
def test_generated_julia_loads_and_solves(tmp_path):
    julia = shutil.which("julia") or str(Path.home() / ".local/bin/julia")
    import os
    env = {**os.environ, "JULIA_DEPOT_PATH": SETUP["DEPOT"], "JULIA_PKG_OFFLINE": "true"}
    result = subprocess.run(
        [julia, "--project=julia/DskitJuMP", "julia/DskitChain/test/load_generated.jl"],
        capture_output=True, text=True, cwd=ROOT, env=env, timeout=900)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
