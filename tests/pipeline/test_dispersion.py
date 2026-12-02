"""Weighted implied correlation and the dispersion cost screen (ADR-0340 items 1 and 2).

Every expected number is worked by hand in the comments, never read back from the module under test.
"""

import math

import pytest

from dskit.pipeline.base import ConfigError
from dskit.pipeline.conformance import NodeProbe, conformance_suite
from dskit.pipeline.dispersion import REFUSALS, DispersionCostBreakEven, ImpliedCorrelation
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


# == ADR-0340 item 2: the break-even all-in cost of a declared basket ============================

COST = {**PARAMS, "basket_size": 2, "bid_field": "bid", "ask_field": "ask", "bid_size_field": "bsz",
        "ask_size_field": "asz", "contracts_field": "n", "hedge_shares_field": "hedge", "spot_field": "spot",
        "days_field": "days", "variance_notional_field": "vn", "premium_upper_field": "prem_hi",
        "index_side": "sell", "multiplier": 100, "fee_per_contract": 0.5, "hedge_fee_per_share": 0.01,
        "hedge_half_spread_bps": 10.0, "hedge_borrow_rate": 0.05}


def leg(w, iv, bid=None, ask=None, n=None, hedge=0.0, spot=100.0, size=5, date="d1", exp="e1"):
    row = member(w, iv, date, exp)
    if bid is not None:
        row.update({"bid": bid, "ask": ask, "bsz": size, "asz": size, "n": n, "hedge": hedge, "spot": spot})
    return row


def cost_index(iv=0.25, prem_hi=3.0, vn=100_000.0, days=36.5, date="d1", exp="e1", **quote):
    quote = {"bid": 10.0, "ask": 10.4, "bsz": 5, "asz": 5, "n": 2, "hedge": 100.0, "spot": 200.0, **quote}
    return {**index(iv, date, exp), **quote, "days": days, "vn": vn, "prem_hi": prem_hi}


def cost_members():
    # the basket at K = 2 is the 0.5 and 0.3 names; the 0.2 name carries no quote
    return [leg(0.5, 0.2, 5.0, 5.2, 3, hedge=-50.0, spot=100.0), leg(0.3, 0.3, 2.0, 2.1, 4, hedge=0.0, spot=50.0),
            leg(0.2, 0.5)]


def screen(members, indexes, **overrides):
    return DispersionCostBreakEven("screen", {**COST, **overrides}).run(
        None, {"records": members, "index": indexes})["records"]


def screen_refusal(code, members, indexes, **overrides):
    assert code in REFUSALS
    with pytest.raises(ConfigError, match=code):
        screen(members, indexes, **overrides)


# Hand costs (multiplier 100, fee 0.5 per contract, hedge fee 0.01/share, 10 bps, borrow 5 %, 36.5 days):
#   index : half-spread 0.2*2*100 = 40, fee 1.0, hedge 100*(0.02 + 400*0.001) = 42, long so no borrow
#   name 1: half-spread 0.1*3*100 = 30, fee 1.5, hedge 50*(0.02 + 200*0.001) = 11, borrow 50*100*0.05*0.1 = 25
#   name 2: half-spread 0.05*4*100 = 20, fee 2.0, no hedge
#   total = 83 + 67.5 + 22 = 172.5
# d sigma_I^2 / d rho = 2 sum_{i<j} w_i w_j s_i s_j = 0.056 (the 43/70 case)
# break-even = 172.5 / 100000 / 0.056 / 0.01 = 3.0803571... correlation points
HAND_COST = 172.5
HAND_POINTS = 172.5 / 100_000 / 0.056 / 0.01
# tracking error: v = (0.625, 0.375, 0), d = v - w = (0.125, 0.075, -0.2)
#   own = 0.015625*0.04 + 0.005625*0.09 + 0.04*0.25 = 0.01113125
#   cross = 2*(0.125*0.075*0.06 - 0.125*0.2*0.1 - 0.075*0.2*0.15) = 2*(-0.0041875) = -0.008375
HAND_TE = math.sqrt(0.01113125 - 43 / 70 * 0.008375)


def test_the_screen_reports_cost_break_even_and_tracking_error_by_hand():
    out = screen(cost_members(), [cost_index()])
    assert out == [{"date": "d1", "exp": "e1", "rho": pytest.approx(43 / 70),
                    "all_in_cost": pytest.approx(HAND_COST), "breakeven_correlation_points": pytest.approx(HAND_POINTS),
                    "tracking_error": pytest.approx(HAND_TE), "reject": True}]


@pytest.mark.parametrize("prem_hi, rejected", [(3.0, True), (3.1, False)])
def test_reject_when_the_premium_upper_bound_is_below_break_even(prem_hi, rejected):
    assert screen(cost_members(), [cost_index(prem_hi=prem_hi)])[0]["reject"] is rejected


def test_a_premium_upper_bound_at_break_even_is_not_rejected():
    points = screen(cost_members(), [cost_index()])[0]["breakeven_correlation_points"]
    assert screen(cost_members(), [cost_index(prem_hi=points)])[0]["reject"] is False


def test_the_basket_is_the_top_k_by_weight_whatever_the_input_order():
    reordered = cost_members()[::-1]
    out = screen(reordered, [cost_index()])[0]
    assert out["all_in_cost"] == pytest.approx(HAND_COST)
    assert out["tracking_error"] == pytest.approx(HAND_TE)


def test_a_basket_of_every_name_tracks_the_index_exactly():
    # K = 3 adds name 3: half-spread 0.05*1*100 = 5, fee 0.5, no hedge -> 178
    members = cost_members()
    members[2] = leg(0.2, 0.5, 1.0, 1.1, 1)
    out = screen(members, [cost_index()], basket_size=3)[0]
    assert out["tracking_error"] == 0.0
    assert out["all_in_cost"] == pytest.approx(178.0)


def test_a_buy_index_side_sells_the_members():
    # the index bought, the names sold: the same costs, judged on the other side of each quote
    assert screen(cost_members(), [cost_index()], index_side="buy")[0]["all_in_cost"] == pytest.approx(HAND_COST)
    members = cost_members()
    members[0]["bid"] = 0.0
    screen(members, [cost_index()])          # buying the name needs only its ask
    screen_refusal("quote_invalid", members, [cost_index()], index_side="buy")


@pytest.mark.parametrize("patch", [{"bid": 5.3}, {"asz": 1}, {"ask": None}])
def test_a_basket_quote_that_cannot_fill_is_refused(patch):
    members = cost_members()
    members[0].update(patch)
    screen_refusal("quote_invalid", members, [cost_index()])


def test_an_index_quote_without_a_bid_cannot_be_sold():
    screen_refusal("quote_invalid", cost_members(), [cost_index(bid=0.0)])


def test_a_basket_larger_than_the_members_is_refused():
    screen_refusal("group_incomplete", cost_members(), [cost_index()], basket_size=4)


@pytest.mark.parametrize("where, patch", [
    ("member", {"n": 2.5}), ("member", {"n": 0}), ("member", {"spot": 0.0}),
    ("index", {"days": -1.0}), ("index", {"vn": 0.0}), ("index", {"prem_hi": None}),
    ("index", {"hedge": float("nan")}),
])
def test_an_unusable_leg_or_index_value_is_refused(where, patch):
    members, idx = cost_members(), cost_index()
    (members[0] if where == "member" else idx).update(patch)
    screen_refusal("value_invalid", members, [idx])


def test_an_implied_correlation_without_a_tracking_variance_is_refused():
    # K = 1: d = (0.5, -0.3, -0.2); own = 0.0281, cross = -0.02; sigma_I = 0.4 gives
    # rho = (0.16 - 0.0281) / 0.056 = 2.355..., so TE^2 = 0.0281 - 0.0471 < 0
    screen_refusal("variance_negative", cost_members(), [cost_index(iv=0.4)], basket_size=1)


def test_the_tracking_variance_refusal_sits_exactly_at_zero():
    # K = 1: TE^2 = 0.0281 - 0.02 rho vanishes at rho = 1.405, and rho = (iv^2 - 0.0281) / 0.056
    edge = 0.0281 / 0.02

    def iv_at(rho):
        return (0.0281 + 0.056 * rho) ** 0.5

    screen_refusal("variance_negative", cost_members(), [cost_index(iv=iv_at(edge * (1 + 1e-6)))], basket_size=1)
    inside = screen(cost_members(), [cost_index(iv=iv_at(edge * (1 - 1e-6)))], basket_size=1)
    assert 0.0 <= inside[0]["tracking_error"] < 1e-3


def test_the_implied_correlation_refusals_still_apply():
    members = cost_members()
    members[2]["w"] = 0.3
    screen_refusal("weights_not_one", members, [cost_index()])


@pytest.mark.parametrize("params, needle", [
    ({**COST, "basket_size": 0}, "basket_size"),
    ({**COST, "basket_size": True}, "basket_size"),
    ({**COST, "index_side": "short"}, "index_side"),
    ({**COST, "multiplier": 0}, "multiplier"),
    ({**COST, "fee_per_contract": -0.1}, "fee_per_contract"),
    ({**COST, "hedge_borrow_rate": 1.0}, "hedge_borrow_rate"),
    ({k: v for k, v in COST.items() if k != "hedge_fee_per_share"}, "hedge_fee_per_share"),
    ({k: v for k, v in COST.items() if k != "spot_field"}, "spot_field"),
    ({**COST, "correlation_field": "reject"}, "correlation_field"),
    ({**COST, "group_fields": ["all_in_cost"]}, "all_in_cost"),
    ({**COST, "extra": 1}, "unknown param"),
])
def test_bad_screen_params_are_refused(params, needle):
    problems = DispersionCostBreakEven.validate_params(params)
    assert any(needle in p for p in problems), problems


def _cost_probes(tmp_path):
    return {"dispersion-cost": NodeProbe(
        params=dict(COST), required=tuple(COST),
        inputs={"records": cost_members(), "index": [cost_index()]},
        stream_ports=("records", "index"), runnable=True)}


TestDispersionCostConformance = conformance_suite(
    registry=(("dispersion-cost", DispersionCostBreakEven),), module="dskit.pipeline.dispersion",
    probes=_cost_probes, expected_roles={"dispersion-cost": "transform"}, name="TestDispersionCostConformance")


# == deferred review items (F1-F4) ===============================================================


def test_a_row_missing_a_group_column_is_refused_not_matched():
    # F1: members and index both lacking "date" used to key to (None,) and match as one group
    refusal("group_incomplete", [{"w": 0.5, "iv": 0.2, "exp": "e1"}, {"w": 0.5, "iv": 0.4, "exp": "e1"}],
            [{"iv": 0.27, "exp": "e1"}])
    refusal("group_incomplete", [member(0.5, 0.2), {"w": 0.5, "iv": 0.4, "exp": "e1"}], [index(0.27)])


def test_a_negative_weight_is_refused():
    # F2: [1.5, -0.5] sums to one but flips the sign of the denominator
    with pytest.raises(ConfigError, match="value_invalid"):
        ImpliedCorrelation.correlation(0.27, [1.5, -0.5], [0.2, 0.4])
    refusal("value_invalid", [member(1.5, 0.2), member(-0.5, 0.4)], [index(0.27)])


def test_the_default_weight_tolerance_is_one_in_a_billion():
    # F3: 5e-10 off passes, 2e-9 off is refused, with no tolerance declared
    assert ImpliedCorrelation.correlation(0.27, [0.5, 0.5 + 5e-10], [0.2, 0.4]) == pytest.approx(0.5725)
    with pytest.raises(ConfigError, match="weights_not_one"):
        ImpliedCorrelation.correlation(0.27, [0.5, 0.5 + 2e-9], [0.2, 0.4])
    # an explicit tolerance still widens the bound just past the default
    assert ImpliedCorrelation.correlation(0.27, [0.5, 0.5 + 2e-9], [0.2, 0.4], weight_tolerance=1e-8)


def test_equal_weights_at_the_basket_boundary_keep_input_order():
    # F4: three names at 0.4 / 0.3 / 0.3, K = 2: the 0.3 tie at the boundary resolves to the first by input order
    first = [leg(0.4, 0.2, 5.0, 5.2, 3), leg(0.3, 0.3, 2.0, 2.1, 4), leg(0.3, 0.5)]
    swapped = [first[0], first[2], first[1]]
    node = DispersionCostBreakEven("screen", COST)
    assert set(node._basket(first)) == {0, 1}
    assert set(node._basket(swapped)) == {0, 1}   # the unquoted 0.3 name is now first in order and is the pick
    with pytest.raises(ConfigError, match="contracts must be an int"):   # the unquoted name is costed
        screen(swapped, [cost_index()])


def test_a_nonnumeric_weight_cannot_reach_the_basket_sort():
    # F4: NaN and None are refused by the implied correlation before the basket sorts weights
    refusal("value_invalid", [member(float("nan"), 0.2), member(1.0, 0.4)], [index(0.27)])
    with pytest.raises(ConfigError, match="value_invalid"):
        screen([leg(float("nan"), 0.2, 5.0, 5.2, 3), leg(1.0, 0.4, 2.0, 2.1, 4)], [cost_index()], basket_size=1)
