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
    assert "P_{o,g}" in settle and r"\Gamma_{g,q}^{(d)}" in settle and "(a, g, u, w)" in settle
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
