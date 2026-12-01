"""Weighted implied correlation (ADR-0340 item 1).

Every expected number is worked by hand in the comments, never read back from the module under test.
"""

import pytest

from dskit.pipeline.base import ConfigError
from dskit.pipeline.conformance import NodeProbe, conformance_suite
from dskit.pipeline.dispersion import REFUSALS, ImpliedCorrelation
from dskit.pipeline.kinds_compute import ComputeFields

PARAMS = {"group_fields": ["date"], "weight_field": "w", "vol_field": "iv", "expiry_field": "exp",
          "correlation_field": "rho"}


def member(w, iv, date="d1", exp="e1"):
    return {"date": date, "w": w, "iv": iv, "exp": exp}


def index(iv, date="d1", exp="e1"):
    return {"date": date, "iv": iv, "exp": exp}


def run(members, indexes, **overrides):
    return ImpliedCorrelation("rho", {**PARAMS, **overrides}).run(None, {"records": members, "index": indexes})


def refusal(code, members, indexes, **overrides):
    with pytest.raises(ConfigError) as caught:
        run(members, indexes, **overrides)
    assert code in REFUSALS
    assert str(caught.value).count(code) >= 1
    return caught.value


# -- hand-worked correlations -------------------------------------------------------------------


def test_two_names_on_equal_weights():
    # sigma_I^2 = 0.27^2 = 0.0729; sum w^2 sigma^2 = 0.25*0.04 + 0.25*0.16 = 0.05
    # 2 w1 w2 s1 s2 = 2 * 0.25 * 0.08 = 0.04; rho = 0.0229 / 0.04 = 0.5725
    assert ImpliedCorrelation.correlation(0.27, [0.5, 0.5], [0.2, 0.4]) == pytest.approx(0.5725)


def test_three_names_on_unequal_weights():
    # sigma_I^2 = 0.0625; own = 0.25*0.04 + 0.09*0.09 + 0.04*0.25 = 0.0281
    # pairs = 0.5*0.3*0.2*0.3 + 0.5*0.2*0.2*0.5 + 0.3*0.2*0.3*0.5 = 0.009 + 0.01 + 0.009 = 0.028, doubled 0.056
    # rho = (0.0625 - 0.0281) / 0.056 = 43/70
    assert ImpliedCorrelation.correlation(0.25, [0.5, 0.3, 0.2], [0.2, 0.3, 0.5]) == pytest.approx(43 / 70)


def test_an_index_vol_equal_to_the_weighted_vol_sum_is_perfect_correlation():
    # sum w sigma = 0.1 + 0.09 + 0.1 = 0.29: the index variance is (sum w sigma)^2, so rho = 1
    assert ImpliedCorrelation.correlation(0.29, [0.5, 0.3, 0.2], [0.2, 0.3, 0.5]) == pytest.approx(1.0)


def test_the_node_returns_one_row_per_group_in_index_order():
    members = [member(0.5, 0.2, "d2"), member(0.5, 0.4, "d2"),
               member(0.5, 0.2), member(0.3, 0.3), member(0.2, 0.5)]
    out = run(members, [index(0.27, "d2"), index(0.25)])
    assert out["records"] == [{"date": "d2", "exp": "e1", "rho": pytest.approx(0.5725)},
                              {"date": "d1", "exp": "e1", "rho": pytest.approx(43 / 70)}]


def test_weights_within_the_declared_tolerance_pass():
    out = run([member(0.5, 0.2), member(0.5005, 0.4)], [index(0.27)], weight_tolerance=0.001)
    assert len(out["records"]) == 1


# -- the equal-weight closed form H6 delegates to ------------------------------------------------


def test_the_equal_weight_expression_is_the_weighted_formula_at_one_over_n():
    # n = 4, vols 0.1..0.4: S1 = 1.0, S2 = 0.30, sigma_I = 0.2
    # rho = (0.04 - 0.30/16) / ((1.0 - 0.30)/16) = 0.02125 / 0.04375 = 17/35
    expr = ImpliedCorrelation.equal_weight_expression(
        {"field": "iv_i"}, {"field": "n"}, {"field": "s1"}, {"field": "s2"})
    row = {"iv_i": 0.2, "n": 4, "s1": 1.0, "s2": 0.30}
    computed = ComputeFields("c", {"fields": {"rho": expr}}).run(None, {"records": [row]})["records"][0]["rho"]
    weighted = ImpliedCorrelation.correlation(0.2, [0.25] * 4, [0.1, 0.2, 0.3, 0.4])
    assert computed == pytest.approx(17 / 35)
    assert weighted == pytest.approx(17 / 35)


# -- refusals -----------------------------------------------------------------------------------


def test_weights_that_do_not_sum_to_one_are_refused():
    refusal("weights_not_one", [member(0.5, 0.2), member(0.4, 0.4)], [index(0.27)])
    with pytest.raises(ConfigError, match="weights_not_one"):
        ImpliedCorrelation.correlation(0.27, [0.5, 0.4], [0.2, 0.4])


@pytest.mark.parametrize("weights, vols", [([1.0], [0.3]), ([0.5, 0.5], [0.0, 0.3])])
def test_a_zero_denominator_is_refused(weights, vols):
    # one name has no pair; a zero vol zeroes every pair it is in
    with pytest.raises(ConfigError, match="zero_denominator"):
        ImpliedCorrelation.correlation(0.3, weights, vols)
    refusal("zero_denominator", [member(w, v) for w, v in zip(weights, vols)], [index(0.3)])


def test_members_on_different_expiries_are_refused():
    refusal("expiry_mismatch", [member(0.5, 0.2), member(0.5, 0.4, exp="e2")], [index(0.27)])


def test_an_index_on_another_expiry_is_refused():
    refusal("expiry_mismatch", [member(0.5, 0.2), member(0.5, 0.4)], [index(0.27, exp="e2")])


@pytest.mark.parametrize("members, indexes", [
    ([member(0.5, 0.2), member(0.5, 0.4)], []),
    ([member(0.5, 0.2), member(0.5, 0.4)], [index(0.27), index(0.27)]),
    ([member(0.5, 0.2), member(0.5, 0.4)], [index(0.27), index(0.27, "d2")]),
])
def test_a_group_without_exactly_one_index_row_and_members_is_refused(members, indexes):
    refusal("group_incomplete", members, indexes)


@pytest.mark.parametrize("bad", [None, "0.2", True, float("nan"), -0.1])
def test_an_unusable_vol_is_refused(bad):
    refusal("value_invalid", [member(0.5, bad), member(0.5, 0.4)], [index(0.27)])
    refusal("value_invalid", [member(0.5, 0.2), member(0.5, 0.4)], [index(bad)])


def test_an_unusable_weight_is_refused():
    refusal("value_invalid", [member(None, 0.2), member(1.0, 0.4)], [index(0.27)])


@pytest.mark.parametrize("params, needle", [
    ({**PARAMS, "extra": 1}, "unknown param"),
    ({k: v for k, v in PARAMS.items() if k != "weight_field"}, "weight_field"),
    ({**PARAMS, "group_fields": []}, "group_fields"),
    ({**PARAMS, "group_fields": ["date", "date"]}, "group_fields"),
    ({**PARAMS, "weight_tolerance": -1}, "weight_tolerance"),
    ({**PARAMS, "weight_tolerance": True}, "weight_tolerance"),
    ({**PARAMS, "correlation_field": "date"}, "correlation_field"),
])
def test_bad_params_are_refused(params, needle):
    problems = ImpliedCorrelation.validate_params(params)
    assert any(needle in p for p in problems), problems


def _probes(tmp_path):
    return {"implied-correlation": NodeProbe(
        params=dict(PARAMS), required=tuple(PARAMS),
        inputs={"records": [member(0.5, 0.2), member(0.5, 0.4)], "index": [index(0.27)]},
        stream_ports=("records", "index"), runnable=True)}


TestImpliedCorrelationConformance = conformance_suite(
    registry=(("implied-correlation", ImpliedCorrelation),), module="dskit.pipeline.dispersion", probes=_probes,
    expected_roles={"implied-correlation": "transform"}, name="TestImpliedCorrelationConformance")
