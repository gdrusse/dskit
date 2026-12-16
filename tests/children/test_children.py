"""Every incubating child runs its OWN pytest suite — by subprocess, so
a child is exercised exactly as it will live: its own rootward conftest,
its own sys.path bootstrap, nothing borrowed from this suite's process.
A red child fails the dskit suite (ADR-0021).

``_``/``.``-prefixed entries are skipped (the store's foreign-entry
idiom) — which is why ``_skeleton`` is not enumerated here: the pinned
template has its own dedicated coverage in ``test_skeleton.py``.
"""

import os
import subprocess
import sys

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CHILDREN = os.path.join(REPO_ROOT, "children")


def children_dirs():
    """Every enumerable child directory, sorted for a stable order."""
    if not os.path.isdir(CHILDREN):
        return []
    return sorted(
        os.path.join(CHILDREN, entry)
        for entry in os.listdir(CHILDREN)
        if os.path.isdir(os.path.join(CHILDREN, entry))
        and not entry.startswith(("_", "."))
    )


def run_child_suite(child_dir):
    """One child's own pytest from its own directory — the graduation
    posture: nothing on hand but the child and the installed dskit.
    Asserts green, printing the captured output on failure."""
    # timeout: a hung child (network wait, deadlock) must FAIL the dskit
    # suite loudly (TimeoutExpired), never hang it.
    done = subprocess.run(
        [sys.executable, "-m", "pytest", str(child_dir), "-q"],
        capture_output=True,
        text=True,
        cwd=child_dir,
        timeout=600,
    )
    assert done.returncode == 0, (
        f"{os.path.basename(child_dir)}: child suite failed "
        f"(exit {done.returncode})\n"
        f"--- stdout ---\n{done.stdout}\n--- stderr ---\n{done.stderr}"
    )


def test_every_child_ships_tests_and_runs_green():
    children = children_dirs()
    if not children:
        pytest.skip("no incubating children under children/*/")
    for child in children:
        # A child WITHOUT tests is a failure, never a quiet skip — the
        # convention's whole promise is that incubation keeps a child
        # continuously verified against engine evolution.
        assert os.path.isdir(os.path.join(child, "tests")), (
            f"{os.path.basename(child)}: no tests/ directory — a child "
            "must ship tests (ADR-0021)"
        )
        run_child_suite(child)


def test_every_child_has_a_journal_marker():
    """ADR-0056: an uninitialized child refuses acquire/run/live."""
    children = children_dirs()
    if not children:
        pytest.skip("no incubating children under children/*/")
    missing = [
        os.path.basename(child)
        for child in children
        if not os.path.isfile(os.path.join(child, "journal.json"))
    ]
    assert not missing, f"child missing journal.json (run the refresh skill): {missing}"


#: Children older than ADR-0346: each leaves this list the next time it is worked on. Never add to it.
PREDATE_ABSTRACT_RULE = {
    "crypto_trading", "index_options", "intraday_equities", "intraday_poc", "pmquant", "portfolio_policy",
    "statistical_arbitrage", "stock_options",
}


def documentation_problems(child_dir):
    """What a child's abstract and data-structures document lack (ADR-0346), as messages."""
    problems = []
    with open(os.path.join(child_dir, "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    if "\n## Abstract\n" not in readme:
        problems.append("README.md has no '## Abstract' section")
    path = os.path.join(child_dir, "docs", "data-structures.md")
    if not os.path.isfile(path):
        return [*problems, "docs/data-structures.md is missing"]
    with open(path, encoding="utf-8") as fh:
        structures = fh.read()
    if "```" not in structures:
        problems.append("docs/data-structures.md shows no printout")
    for name, text in (("README.md", readme), ("docs/data-structures.md", structures)):
        if "> Template" in text:
            problems.append(f"{name} still carries the template text")
    return problems


def test_every_child_states_an_abstract_and_shows_its_data_structures():
    found = {
        os.path.basename(child): documentation_problems(child)
        for child in children_dirs()
        if os.path.basename(child) not in PREDATE_ABSTRACT_RULE
    }
    assert not {name: problems for name, problems in found.items() if problems}


def test_the_abstract_rule_exempts_only_children_that_exist_and_still_need_it():
    existing = {os.path.basename(child): child for child in children_dirs()}
    assert PREDATE_ABSTRACT_RULE <= set(existing)
    assert [n for n in sorted(PREDATE_ABSTRACT_RULE) if not documentation_problems(existing[n])] == []


def test_the_untouched_skeleton_would_be_refused():
    problems = documentation_problems(os.path.join(CHILDREN, "_skeleton"))
    assert [p for p in problems if "template text" in p] == [
        "README.md still carries the template text", "docs/data-structures.md still carries the template text"]
