"""ADR-0332 (unit U6a): the blocked comparison on the full-dimension term and its certification.

Synthetic numbers only. The fixture ``disagreeing_terms.json`` is hand-written and shared
with unit U6b: its primary ``full`` and secondary ``pair`` columns give opposite verdicts.
"""

import json
import math
import pathlib
import re

import pytest

from dskit.pipeline import blocked_comparison as bc
from dskit.pipeline.mean_interval import MIN_INDEPENDENT_UNITS

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "blocked_comparison" / "disagreeing_terms.json"
BLOCKS = {"block_sessions": 20, "gap_sessions": 10, "blocks_per_period": 2, "term": "full"}
LADDER = {"n_boot": 1599, "seed": 7, "alpha_family": 0.05,
          "keys": ["gaussian", "t30", "t10", "t5"], "resolution_factor": 20}


def _fixture():
    return json.loads(FIXTURE.read_text())


def _sums(term, rows=None):
    doc = _fixture()
    blocks = bc.QuarterAlignedBlocks(**{**BLOCKS, "term": term})
    return blocks.unit_sums(rows if rows is not None else doc["rows"], doc["units"])


# 2. Units ------------------------------------------------------------------------------

def test_a_63_session_period_gives_two_gapped_blocks():
    units = bc.QuarterAlignedBlocks(**BLOCKS).plan({"2020Q1": list(range(1, 64))})
    assert list(units.values()) == [tuple(range(1, 21)), tuple(range(31, 51))]


def test_a_45_session_period_gives_one_block():
    units = bc.QuarterAlignedBlocks(**BLOCKS).plan({"2020Q1": list(range(1, 46))})
    assert list(units.values()) == [tuple(range(1, 21))]


def _six_periods():
    return {f"P{p}": list(range(100 * p, 100 * p + 63)) for p in range(1, 7)}


def test_six_periods_give_twelve_units_and_one_block_each_is_refused():
    assert len(bc.QuarterAlignedBlocks(**BLOCKS).plan(_six_periods())) == 12
    one = bc.QuarterAlignedBlocks(**{**BLOCKS, "blocks_per_period": 1}).plan(_six_periods())
    assert len(one) == 6
    sums = {name: 1.0 + 0.1 * i for i, name in enumerate(one)}
    with pytest.raises(ValueError, match=f"fewer than {MIN_INDEPENDENT_UNITS}"):
        bc.BlockedComparison(**LADDER).test(sums, "gaussian")


def test_blocks_refuse_unknown_missing_and_bad_params():
    with pytest.raises(ValueError, match="term"):
        bc.QuarterAlignedBlocks(block_sessions=20, gap_sessions=10, blocks_per_period=2)
    with pytest.raises(ValueError, match="unknown"):
        bc.QuarterAlignedBlocks(**BLOCKS, surprise=1)
    with pytest.raises(ValueError, match="block_sessions"):
        bc.QuarterAlignedBlocks(**{**BLOCKS, "block_sessions": 0})
    with pytest.raises(ValueError, match="gap_sessions"):
        bc.QuarterAlignedBlocks(**{**BLOCKS, "gap_sessions": -1})


def test_a_session_in_two_periods_refuses():
    with pytest.raises(ValueError, match="more than one period"):
        bc.QuarterAlignedBlocks(**BLOCKS).plan({"A": list(range(1, 64)), "B": [5]})


# 3. Resolution --------------------------------------------------------------------------

def test_resolution_needs_1599_boots_for_four_keys_at_005():
    ladder = bc.BlockedComparison(**LADDER)
    assert ladder.resolution_problems() == []
    assert ladder.level == pytest.approx(0.0125)
    with pytest.raises(ValueError, match="n_boot"):
        bc.BlockedComparison(**{**LADDER, "n_boot": 1598})


def test_the_ladder_refuses_unknown_params_and_keys():
    with pytest.raises(ValueError, match="unknown"):
        bc.BlockedComparison(**LADDER, surprise=1)
    with pytest.raises(ValueError, match="keys"):
        bc.BlockedComparison(**{**LADDER, "keys": ["a", "a"]})
    with pytest.raises(ValueError, match="not a declared key"):
        bc.BlockedComparison(**LADDER).test(_sums("full"), "t3")


# 4. One call ----------------------------------------------------------------------------

def test_the_p_value_and_the_bound_come_from_one_bootstrap_call(monkeypatch):
    calls = []
    real = bc.stats.cluster_bootstrap_t

    def counting(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(bc.stats, "cluster_bootstrap_t", counting)
    result = bc.BlockedComparison(**LADDER).test(_sums("full"), "gaussian")
    assert len(calls) == 1 and calls[0]["alpha"] == 0.025
    assert calls[0]["label"] == "gaussian" and calls[0]["n_boot"] == 1599
    assert set(result) >= {"key", "p_value", "bound", "rejects", "level", "n_units", "mean"}


# 5. The primary term --------------------------------------------------------------------

def test_unit_one_sums_by_the_named_column():
    assert _sums("full")["u01"] == pytest.approx(1.0)
    assert _sums("pair")["u01"] == pytest.approx(-1.0)


def test_full_rejects_and_pair_does_not():
    full = _sums("full")
    assert list(full.values()) == pytest.approx(_fixture()["unit_full_sums"])
    assert sum(full.values()) / len(full) == pytest.approx(1.0) and min(full.values()) > 0
    ladder = bc.BlockedComparison(**LADDER)
    primary = ladder.test(full, "gaussian")
    assert primary["rejects"] and primary["p_value"] <= 0.0125 and primary["bound"] > 0
    secondary = ladder.test(_sums("pair"), "gaussian")
    assert not secondary["rejects"] and secondary["p_value"] >= 0.5 and secondary["bound"] < 0


def test_a_missing_term_column_refuses_by_name():
    rows = [{"origin": r["origin"], "pair": r["pair"]} for r in _fixture()["rows"]]
    with pytest.raises(ValueError, match="'full'"):
        _sums("full", rows)
    with pytest.raises(ValueError, match="'origin'"):
        _sums("full", [{"full": 1.0}])


def test_the_secondary_column_is_never_read():
    rows = [{**r, "pair": math.nan} for r in _fixture()["rows"]]
    assert _sums("full", rows) == _sums("full")


def test_a_non_finite_term_a_duplicate_origin_or_an_empty_unit_refuses():
    rows = _fixture()["rows"]
    with pytest.raises(ValueError, match="finite"):
        _sums("full", [{**rows[0], "full": math.inf}] + rows[1:])
    with pytest.raises(ValueError, match="twice"):
        _sums("full", rows + rows[:1])
    with pytest.raises(ValueError, match="no row"):
        _sums("full", rows[2:])


# 6. Bounds ------------------------------------------------------------------------------

def test_lag_gap_upper_thins_to_floor_n_over_gap_values():
    pattern = [1.0, 0.0, -1.0, 0.0] * 3          # lag-1 autocorrelation exactly 0
    series = [5.0] * 125
    for i, value in enumerate(pattern):
        series[10 * i] = value
    series[120] = 100.0                          # a 13th thinned value would move the estimate
    result = bc.DependenceBounds().lag_gap_upper(series, 10, 0.95)
    assert result["values"] == 12 and result["estimate"] == 0.0
    assert result["upper"] == pytest.approx(math.tanh(1.6448536 / 3), abs=1e-6)
    assert round(result["upper"], 4) == 0.4992


def test_intraclass_upper_at_estimate_zero():
    bounds = bc.DependenceBounds()
    two = bounds.intraclass_upper([(1, 0), (-1, 0)], 0.95)
    six = bounds.intraclass_upper([(1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (-2, 0)], 0.95)
    assert two["estimate"] == 0.0 and round(two["upper"], 4) == 0.9811
    assert six["estimate"] == 0.0 and round(six["upper"], 4) == 0.6501


def test_intraclass_estimate_is_one_for_equal_pairs_and_minus_one_for_swapped():
    bounds = bc.DependenceBounds()
    assert bounds.intraclass_upper([(1, 1), (3, 3), (5, 5)], 0.95)["estimate"] == pytest.approx(1)
    assert bounds.intraclass_upper([(1, 1), (3, 3), (5, 5)], 0.95)["upper"] == 1.0
    assert bounds.intraclass_upper([(1, -1), (-1, 1)], 0.95)["estimate"] == pytest.approx(-1)


def test_bounds_refuse_too_few_values_and_a_bad_conf():
    bounds = bc.DependenceBounds()
    with pytest.raises(ValueError, match="at least 4"):
        bounds.lag_gap_upper([0.0] * 35, 10, 0.95)
    with pytest.raises(ValueError, match="at least 2"):
        bounds.intraclass_upper([(1, 0)], 0.95)
    with pytest.raises(ValueError, match="conf"):
        bounds.intraclass_upper([(1, 0), (-1, 0)], 1.0)


# 7. Certification limit -----------------------------------------------------------------

def test_the_rejection_limit_is_computed():
    limit = bc.BlockedCertification.rejection_limit(20000, 0.0125, 0.995)
    assert limit == 290
    assert 1 - limit / 20000 == pytest.approx(0.9855)
    assert bc.BlockedCertification.rejection_limit(500, 0.05, 0.995) == 37


def test_290_rejections_pass_and_291_fail():
    passes = bc.BlockedCertification.within_limit
    assert passes(290, 20000, 0.0125, 0.995) and not passes(291, 20000, 0.0125, 0.995)


# 8. Certification wiring ----------------------------------------------------------------

CERT = {"replicates": 500, "n_boot": 199, "seed": 11, "level": 0.05, "conf": 0.995,
        "blocks_per_period": 2}


def test_one_row_per_scenario_and_a_calibrated_null():
    cert = bc.BlockedCertification(**CERT)
    result = cert.certify({"phi": [0.0], "rho": [0.0, 0.5], "units": [12]})
    rows = result["rows"]
    assert [(r["phi"], r["rho"], r["units"]) for r in rows] == [(0.0, 0.0, 12), (0.0, 0.5, 12)]
    assert 10 <= rows[0]["rejections"] <= 45
    assert set(result) == {"limit", "rho_cert", "phi_cert", "rows"}
    assert result["limit"] == 37


def test_the_certified_values_are_the_largest_passing_grid_values():
    rows = [{"phi": p, "rho": r, "units": 12, "passes": not (p == 0.4 or (p == 0.2 and r == 0.6))}
            for p in (0.0, 0.2, 0.4) for r in (0.0, 0.3, 0.6)]
    assert bc.BlockedCertification.certified(rows) == {"phi_cert": 0.2, "rho_cert": 0.3}
    assert bc.BlockedCertification.certified([{**r, "passes": False} for r in rows]) == {
        "phi_cert": None, "rho_cert": None}


def test_power_rises_with_the_effect():
    cert = bc.BlockedCertification(**{**CERT, "replicates": 100})
    assert cert.power(2.0, 0.0, 0.0, 12) > cert.power(0.0, 0.0, 0.0, 12)


def test_the_certify_verb_writes_one_json(tmp_path):
    config = tmp_path / "cert.json"
    config.write_text(json.dumps({**CERT, "replicates": 40, "n_boot": 19,
                                  "grid": {"phi": [0.0], "rho": [0.0], "units": [12]}}))
    out = tmp_path / "out.json"
    assert bc._main(["certify", str(config), "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert len(written["rows"]) == 1 and "rho_cert" in written
    assert bc._main(["certify", str(tmp_path / "absent.json"), "--out", str(out)]) == 1


# 9. Purity is covered by tests/pipeline/test_purity.py. 10. The decision-log entry. -----

def test_the_adr_names_full_as_the_primary_term_and_all_seven_answers():
    log = (ROOT / "docs" / "architecture" / "decision-log.md").read_text()
    entry = re.search(r"^## ADR-0332 .*?(?=^## )", log + "\n## ", re.S | re.M).group(0)
    assert "full-dimension held-out log score" in entry
    assert "pairwise score is secondary" in entry
    answers = entry.split("**Owner answers", 1)[1].split("**Decision.**", 1)[0]
    assert [int(n) for n in re.findall(r"^(\d)\. ", answers, re.M)] == list(range(1, 8))
