"""The combined MIO document reads its chain text from the declaration (ADR-0334 addendum 1, U5d).

The document `\\input`s every fragment the declaration generates, once each, and carries none of
the stale literals the corrections (a) to (k) replace. Text only: nothing here builds the PDF.
"""

import re
from pathlib import Path

import pytest

CHILD = Path(__file__).resolve().parents[1]
EXPLANATIONS = CHILD / "docs/explanations/archive/mio-chain-20261130"
DOCUMENT = EXPLANATIONS / "mio-forecast-to-scenarios.tex"
GENERATED = EXPLANATIONS / "generated"
INPUT = re.compile(r"\\input\{generated/([^}]+)\}")
STALE = ("3,652", "15,936", "14,608", "all 166 stocks", "the step 1 fields", "with map version d'",
         "1.2 million", "To confirm")


def source():
    return DOCUMENT.read_text(encoding="utf-8")


def fragment(name):
    return (GENERATED / f"{name}.tex").read_text(encoding="utf-8")


def expanded():
    """The document with every generated fragment pasted in at its `\\input`."""
    return INPUT.sub(lambda m: fragment(m.group(1)), source())


def paragraph(text, title):
    """The text from the paragraph headed `title` to the next paragraph or section head."""
    start = text.index(title)
    ends = [i for i in (text.find("\\paragraph{", start + 1), text.find("\\head{", start + 1)) if i > 0]
    return text[start:min(ends) if ends else len(text)]


def test_every_generated_fragment_is_input_exactly_once():
    names = INPUT.findall(source())
    fragments = sorted(p.stem for p in GENERATED.glob("*.tex"))
    assert sorted(names) == fragments


def test_the_counts_are_input_in_the_preamble():
    text = source()
    assert text.index("\\input{generated/counts}") < text.index("\\begin{document}")


@pytest.mark.parametrize("macro", ["\\countReturnWindow", "\\countCounters", "\\countMapValues",
                                   "\\countJointRecord", "\\sizeN", "\\sizeC"])
def test_the_counts_are_macros(macro):
    body = source().split("\\begin{document}", 1)[1]
    assert macro in body


@pytest.mark.parametrize("literal", STALE)
def test_no_stale_literal(literal):
    assert literal not in expanded()


def test_no_hand_written_order_block():
    assert "\\begin{Verbatim}[fontsize=\\footnotesize]\nUPDATE" not in source()


def test_the_order_labels():
    block = paragraph(expanded(), "\\paragraph{Order of one update.}")
    labels = re.findall(r"\\item\[(\w+)\.\]", block)
    assert labels[:11] == ["1", "2", "6", "7", "3", "4", "5", "5a", "8a", "8", "9"]
    assert labels[11:] == ["12"]  # the solve, stage 12


@pytest.mark.parametrize("phrase", [
    "settles with the parameters and the map of its own origin",
    "issued without inputs is held",
    "its outcome is skipped and counted",
    "settles at most once",
])
def test_the_settlement_rules_are_stated(phrase):
    assert phrase in source()


def test_step_8a_states_which_rows_the_sign_test_counts():
    block = paragraph(expanded(), "\\paragraph{Update 8a: centre.}")
    assert "in origin order" in block
    assert "positions 1, 1 + hmax, ..., 1 + (n - 1) hmax" in block


def test_stage_12_states_the_program():
    text = source()
    stage = text[text.index("\\head{Stage 12."):]
    assert stage.index("\\input{generated/program}") < stage.index("\\head{", 1)


def test_the_steps_run_at_solve_cutoffs():
    text = expanded()
    for title in ("Update 8a: centre.", "Update 8: copula.", "Update 9: scenarios."):
        assert "It runs at a cutoff where the book is solved." in paragraph(text, f"\\paragraph{{{title}}}")


def test_the_recipe_is_named_by_its_pinned_hash():
    stage = paragraph(source(), "\\head{Stage 3.")
    assert "b10d67deebb5be51fd2dd7fcf2a5f527c28aa7a84cd39ebc3ecd3a503e9e6bdc" in stage
    assert "pending" in stage


def test_the_decisions_replace_to_confirm():
    text = source()
    decisions = text[text.index("\\head{Decisions taken for the owner"):]
    assert "owner delegated, 29 Nov 2026; recommended option taken" in decisions
    assert len(re.findall(r"\\item(?![a-z])", decisions)) == 8


def test_a_long_row_of_fields_may_break_between_fields():
    line = next(row for row in fragment("update-order").splitlines() if row.startswith("\\item[5a.]"))
    assert "$(reason,\\allowbreak weights,\\allowbreak centres," in line
