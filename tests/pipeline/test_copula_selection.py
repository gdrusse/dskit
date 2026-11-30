"""ADR-0332 (unit U6b): the strength screen, nominating screen, feasibility gate and confirmation ladder.

Synthetic numbers only. Map values are typed by hand from the counter formula
(A + zeta theta) / (M + zeta): the map is never re-implemented in Python.
"""

import hashlib
import json

import pytest

from dskit.pipeline.attempts import AttemptRegistry
from dskit.pipeline.copula_selection import (ConfirmationLadder, FeasibilityGate, NominatingScreen,
                                             StrengthScreen, ThresholdMapDistribution)

THRESHOLDS = (0.25, 0.5, 0.75)
LINEAGE = {"recipe_sha256": "c" * 64, "quarters": ["2020Q1", "2020Q2"],
           "statement": "The recipe was selected with these quarters read; this is development evidence."}
KEYS = ["gaussian", "t30", "t10", "t5"]
FAMILIES = {"gaussian": ("gaussian", "independence"), "t30": ("t30", "gaussian"),
            "t10": ("t10", "gaussian"), "t5": ("t5", "gaussian")}


def row(values, u, origin=10, stamped_at=10):
    return {"origin": origin, "stamped_at": stamped_at, "values": list(values), "u": u}


# 4. Strength screen ---------------------------------------------------------------------------

def test_one_row_scores_by_hand_at_three_zetas():
    screen = StrengthScreen(THRESHOLDS, [0.5, 2, 20])
    two = row((0.25, 4 / 6, 5.5 / 6), 0.45)
    twenty = row((0.25, 13 / 24, 19 / 24), 0.45)
    half = row((1.125 / 4.5, 3.25 / 4.5, 4.375 / 4.5), 0.45)
    assert screen.score([two]) == pytest.approx((0.0625 + 1 / 9 + 1 / 144) / 3)
    assert round(screen.score([two]), 6) == 0.060185
    assert round(screen.score([twenty]), 6) == 0.105324
    assert round(screen.score([half]), 6) == 0.046811
    picked = StrengthScreen(THRESHOLDS, [2, 20]).pick({2: [two], 20: [twenty]})
    assert picked["zeta"] == 2 and set(picked["means"]) == {2, 20}


def test_the_score_is_proper_on_uniform_and_piled_outcomes():
    screen = StrengthScreen(THRESHOLDS, [1])
    identity, piled = (0.25, 0.5, 0.75), (0.0, 1.0, 1.0)
    uniform = [0.125, 0.375, 0.625, 0.875]
    assert round(screen.score([row(identity, u) for u in uniform]), 6) == 0.208333
    assert screen.score([row(piled, u) for u in uniform]) == pytest.approx(1 / 3)
    assert screen.score([row(piled, 0.5) for _ in range(4)]) == 0.0
    assert screen.score([row(identity, 0.5) for _ in range(4)]) == pytest.approx(0.125)


def test_equal_means_pick_the_larger_zeta():
    rows = [row((0.25, 0.5, 0.75), 0.3)]
    assert StrengthScreen(THRESHOLDS, [1, 4]).pick({1: rows, 4: rows})["zeta"] == 4


def test_a_map_stamped_after_its_origin_refuses():
    with pytest.raises(ValueError, match="stamped"):
        StrengthScreen(THRESHOLDS, [1]).score([row((0.25, 0.5, 0.75), 0.3, origin=5, stamped_at=6)])


def test_the_map_has_values_at_its_thresholds_only():
    dist = ThresholdMapDistribution(THRESHOLDS, (0.2, 0.6, 0.9))
    assert dist.cdf(0.5) == 0.6
    with pytest.raises(ValueError, match="0.3"):
        dist.cdf(0.3)


def test_pick_refuses_zetas_off_the_grid():
    rows = [row((0.25, 0.5, 0.75), 0.3)]
    with pytest.raises(ValueError, match="grid"):
        StrengthScreen(THRESHOLDS, [1, 4]).pick({1: rows})
    with pytest.raises(ValueError, match="no row"):
        StrengthScreen(THRESHOLDS, [1]).score([])


# 3 (tier 1 half). Nominating screen -------------------------------------------------------------

CONTEXT = {"window": "2019H2", "epsilon": 1e-6, "band": 10, "block": 20, "gap": 10, "zeta": 2,
           "recipe_sha256": "c" * 64, "term": "full"}


def test_the_screen_nominates_the_higher_mean_and_records_every_attempt(tmp_path):
    registry = AttemptRegistry(tmp_path / "attempts.jsonl")
    screen = NominatingScreen(registry, ["independence", "gaussian"])
    sums = {"independence": {"u1": 0.0, "u2": 0.0}, "gaussian": {"u1": 1.0, "u2": 0.5}}
    settings = {"independence": {"family": "independence"}, "gaussian": {"family": "gaussian"}}
    result = screen.nominate(sums, settings, CONTEXT)
    assert result["nominated"] == "gaussian" and result["ranking"] == ["gaussian", "independence"]
    cells = registry.cells(window="2019H2", term="full")
    assert len(cells) == 2
    assert {c["key"]["settings"]["family"] for c in cells.values()} == {"independence", "gaussian"}
    assert all(set(c["key"]) == set(NominatingScreen.KEY_FIELDS) for c in cells.values())


def test_a_tie_goes_to_the_simpler_candidate(tmp_path):
    screen = NominatingScreen(AttemptRegistry(tmp_path / "a.jsonl"), ["independence", "gaussian"])
    sums = {"independence": {"u1": 1.0}, "gaussian": {"u1": 1.0}}
    settings = {"independence": {}, "gaussian": {}}
    assert screen.nominate(sums, settings, CONTEXT)["nominated"] == "independence"


def test_the_screen_refuses_unequal_units_and_a_missing_context_field(tmp_path):
    screen = NominatingScreen(AttemptRegistry(tmp_path / "a.jsonl"), ["independence", "gaussian"])
    settings = {"independence": {}, "gaussian": {}}
    with pytest.raises(ValueError, match="units"):
        screen.nominate({"independence": {"u1": 0.0}, "gaussian": {"u2": 1.0}}, settings, CONTEXT)
    with pytest.raises(ValueError, match="term"):
        screen.nominate({"independence": {"u1": 0.0}, "gaussian": {"u1": 1.0}}, settings,
                        {k: v for k, v in CONTEXT.items() if k != "term"})


# 1. Feasibility gate ---------------------------------------------------------------------------

def test_the_s_bounds_are_infeasible_naming_the_unit_rule_first():
    result = FeasibilityGate(rho_cert=0.2, phi_cert=0.3, min_power=0.8).decide(0.9811, 0.4992, 0.9)
    assert result["status"] == "infeasible"
    assert result["failing"][0].startswith("unit rule") and len(result["failing"]) == 2
    assert "control kept" in result["outcome"]


def test_small_bounds_and_enough_power_open_the_gate():
    gate = FeasibilityGate(rho_cert=0.2, phi_cert=0.3, min_power=0.8)
    assert gate.decide(0.1, 0.2, 0.85)["status"] == "open"
    low = gate.decide(0.1, 0.2, 0.79)
    assert low["status"] == "infeasible" and low["failing"][0].startswith("power")


def _certification(tmp_path, rho, phi):
    path = tmp_path / "cert.json"
    path.write_text(json.dumps({"rho_cert": rho, "phi_cert": phi, "limit": 290, "rows": []}))
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def test_the_gate_reads_its_certification_by_sha256(tmp_path):
    ref = _certification(tmp_path, 0.2, 0.3)
    block = {"certification": ref, "rho_cert": 0.2, "phi_cert": 0.3, "min_power": 0.8}
    gate = FeasibilityGate.from_config(block, tmp_path)
    assert (gate.rho_cert, gate.phi_cert, gate.min_power) == (0.2, 0.3, 0.8)
    with pytest.raises(ValueError, match="sha256"):
        FeasibilityGate.from_config({**block, "certification": {**ref, "sha256": "0" * 64}}, tmp_path)
    with pytest.raises(ValueError, match="phi_cert"):
        FeasibilityGate.from_config({**block, "phi_cert": 0.4}, tmp_path)


@pytest.mark.parametrize("key", ["rho_cert", "phi_cert", "certification", "min_power"])
def test_a_null_in_the_gate_config_refuses(tmp_path, key):
    block = {"certification": _certification(tmp_path, 0.2, 0.3), "rho_cert": 0.2, "phi_cert": 0.3,
             "min_power": 0.8}
    with pytest.raises(ValueError, match=key):
        FeasibilityGate.from_config({**block, key: None}, tmp_path)


def test_a_certification_with_a_null_value_refuses(tmp_path):
    ref = _certification(tmp_path, None, 0.3)
    with pytest.raises(ValueError, match="rho_cert"):
        FeasibilityGate.from_config({"certification": ref, "rho_cert": 0.2, "phi_cert": 0.3,
                                     "min_power": 0.8}, tmp_path)


# 2. Confirmation ladder ------------------------------------------------------------------------

def _ladder(tmp_path, lineage=LINEAGE):
    return ConfirmationLadder(tmp_path / "ledger.jsonl", "copula-c", KEYS, alpha=0.05, lineage_overlap=lineage,
                              comparisons=FAMILIES, band=10)


def _header(tmp_path):
    rows = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    return [r for r in rows if r["record_kind"] == "fixed_family_header"]


def test_the_ledger_header_with_the_lineage_exists_before_the_first_fit(tmp_path):
    seen = []

    def fit(key):
        if not seen:
            header = _header(tmp_path)
            assert len(header) == 1 and header[0]["lineage_overlap"] == LINEAGE
        seen.append(key)
        return {"gaussian": 0.004, "t30": 0.02, "t10": 0.001, "t5": 0.5}[key]

    results = _ladder(tmp_path).run(fit)
    assert seen == KEYS
    assert [k for k, r in results.items() if r["passes"]] == ["gaussian", "t10"]


def test_a_failing_gaussian_key_tests_no_t_key(tmp_path):
    seen = []

    def fit(key):
        seen.append(key)
        return 0.02

    ladder = _ladder(tmp_path)
    results = ladder.run(fit)
    assert seen == ["gaussian"] and list(results) == ["gaussian"]
    record = ladder.verdict(results, LINEAGE, "full", tmp_path / "verdict.json")
    assert record["outcome"] == "control kept" and record["family"] == record["control"] == "independence"


def test_a_second_run_on_the_same_ledger_refuses(tmp_path):
    _ladder(tmp_path).run(lambda key: 0.5)
    with pytest.raises(ValueError, match="already"):
        _ladder(tmp_path).run(lambda key: 0.5)


@pytest.mark.parametrize("lineage", [None, {**LINEAGE, "statement": ""}, {**LINEAGE, "statement": "  "},
                                     {k: v for k, v in LINEAGE.items() if k != "quarters"}])
def test_a_verdict_without_a_lineage_statement_refuses_and_writes_nothing(tmp_path, lineage):
    ladder = _ladder(tmp_path)
    results = ladder.run(lambda key: 0.001)
    target = tmp_path / "verdict.json"
    with pytest.raises(ValueError, match="lineage_overlap"):
        ladder.verdict(results, lineage, "full", target)
    assert not target.exists()


def test_a_ladder_without_a_lineage_statement_refuses_before_the_ledger(tmp_path):
    with pytest.raises(ValueError, match="lineage_overlap"):
        _ladder(tmp_path, {**LINEAGE, "statement": ""})
    assert not (tmp_path / "ledger.jsonl").exists()


def test_a_passing_verdict_is_worded_as_development_evidence(tmp_path):
    ladder = _ladder(tmp_path)
    results = ladder.run(lambda key: {"gaussian": 0.004, "t30": 0.02, "t10": 0.001, "t5": 0.5}[key])
    target = tmp_path / "verdict.json"
    record = ladder.verdict(results, LINEAGE, "full", target)
    text = target.read_text()
    assert record["outcome"] == "promotion on development evidence"
    assert "promotion on development evidence" in text
    assert "validated" not in text.lower() and "out-of-sample" not in text.lower()
    assert record["family"] == "t10" and record["control"] == "gaussian"
    assert record["term"] == "full" and record["lineage_overlap"] == LINEAGE and record["band"] == 10
    with pytest.raises(ValueError, match="exists"):
        ladder.verdict(results, LINEAGE, "full", target)


def test_a_verdict_with_another_lineage_than_the_ledger_refuses(tmp_path):
    ladder = _ladder(tmp_path)
    results = ladder.run(lambda key: 0.5)
    with pytest.raises(ValueError, match="ledger"):
        ladder.verdict(results, {**LINEAGE, "quarters": ["2020Q1"]}, "full", tmp_path / "v.json")


def _verdict_for(tmp_path, ps):
    ladder = _ladder(tmp_path)
    results = ladder.run(lambda key: ps[key])
    return results, ladder.verdict(results, LINEAGE, "full", tmp_path / "verdict.json")


def test_when_only_the_gate_passes_the_gate_candidate_is_promoted_against_independence(tmp_path):
    results, record = _verdict_for(tmp_path, {"gaussian": 0.004, "t30": 0.5, "t10": 0.5, "t5": 0.5})
    assert [k for k, r in results.items() if r["passes"]] == ["gaussian"]
    assert record["outcome"] == "promotion on development evidence"
    assert record["family"] == "gaussian" and record["control"] == "independence"


def test_with_two_passing_t_keys_the_smaller_p_is_promoted_not_the_first(tmp_path):
    results, record = _verdict_for(tmp_path, {"gaussian": 0.004, "t30": 0.01, "t10": 0.001, "t5": 0.5})
    assert [k for k, r in results.items() if r["passes"]] == ["gaussian", "t30", "t10"]
    assert record["family"] == "t10" and record["control"] == "gaussian"


def test_a_tie_in_p_between_passing_t_keys_is_resolved_by_key_order(tmp_path):
    results, record = _verdict_for(tmp_path, {"gaussian": 0.004, "t30": 0.001, "t10": 0.001, "t5": 0.5})
    assert results["t30"]["passes"] and results["t10"]["passes"]
    assert record["family"] == "t30"
