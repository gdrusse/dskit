"""Black-76 and the vol-index smile quote model (``option_pricing.py``).

Moved from the index_options child (ADR-0182 tier placement amendment):
the pricing is venue-neutral, so it lives in the core and the child
imports it. The expected values are written out independently of the
class under test.
"""

import copy
import math

import pytest

from dskit.pipeline import option_pricing
from dskit.pipeline.node import ConfigError
from dskit.pipeline.option_pricing import RIGHTS, VolIndexSmileQuotes, black76


def test_option_scenario_reprice_is_available_by_import_path():
    assert hasattr(option_pricing, "OptionScenarioReprice")


SCENARIO_BOOK = {
    "forward": 100.0, "rate": 0.0, "currency": "USD", "year_basis_days": 365,
    "legs": [
        {"name": "long_put", "right": "put", "strike": 90.0, "iv": 0.2,
         "days_to_expiry": 30, "quantity": 1, "multiplier": 100},
        {"name": "short_put", "right": "put", "strike": 95.0, "iv": 0.2,
         "days_to_expiry": 30, "quantity": -1, "multiplier": 100},
        {"name": "short_call", "right": "call", "strike": 105.0, "iv": 0.2,
         "days_to_expiry": 30, "quantity": -1, "multiplier": 100},
        {"name": "long_call", "right": "call", "strike": 110.0, "iv": 0.2,
         "days_to_expiry": 30, "quantity": 1, "multiplier": 100},
    ],
    "scenarios": [
        {"name": "unchanged"},
        {"name": "selloff", "forward_return": -0.1, "iv_shift": 0.1,
         "days_elapsed": 1, "rate_shift": 0.01},
        {"name": "expiry_crash", "forward_return": -0.2, "days_elapsed": 30},
    ],
}


def test_option_scenario_reprice_fully_revalues_each_leg_and_reports_worst_loss():
    out = option_pricing.OptionScenarioReprice("stress", SCENARIO_BOOK).run(None, {})
    report = out["report"].value
    scenarios = {row["name"]: row for row in report["scenarios"]}
    assert report["decision_eligible"] is False
    assert report["pricing"] == "black76_forward"
    assert scenarios["unchanged"]["pnl"] == pytest.approx(0.0)

    base = sum(leg["quantity"] * leg["multiplier"] * black76(
        leg["right"], 100.0, leg["strike"], leg["iv"], 30 / 365)
        for leg in SCENARIO_BOOK["legs"])
    shocked = sum(leg["quantity"] * leg["multiplier"] * black76(
        leg["right"], 90.0, leg["strike"], leg["iv"] + 0.1, 29 / 365,
        rate=0.01) for leg in SCENARIO_BOOK["legs"])
    assert report["base_value"] == pytest.approx(base)
    assert scenarios["selloff"]["value"] == pytest.approx(shocked)
    assert scenarios["selloff"]["pnl"] == pytest.approx(shocked - base)
    assert sum(leg["pnl"] for leg in scenarios["selloff"]["legs"]) == \
        pytest.approx(shocked - base)

    # At expiry this condor's put wing loses $500 in intrinsic value.
    assert scenarios["expiry_crash"]["value"] == pytest.approx(-500.0)
    assert scenarios["expiry_crash"]["pnl"] == pytest.approx(-500.0 - base)
    pnls = [row["pnl"] for row in report["scenarios"]]
    assert out["metrics"]["worst_pnl"] == pytest.approx(min(pnls))
    assert out["metrics"]["worst_loss"] == pytest.approx(max(0.0, -min(pnls)))
    assert report["worst_scenario"] == min(report["scenarios"], key=lambda x: x["pnl"])["name"]


def test_option_scenario_reprice_refuses_unused_inputs():
    node = option_pricing.OptionScenarioReprice("stress", SCENARIO_BOOK)
    assert node.validate_inputs({"ledger": []})
    with pytest.raises(ValueError, match="inputs"):
        node.run(None, {"ledger": []})


def test_option_scenario_reprice_refuses_an_overflowing_portfolio_total():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e307
    params["legs"] = [
        {"name": f"call_{i}", "right": "call", "strike": 1e307, "iv": 1.0,
         "days_to_expiry": 30, "quantity": 1, "multiplier": 80}
        for i in range(3)]
    with pytest.raises(ConfigError, match="portfolio"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_a_horizon_after_any_leg_expires():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"][0]["days_to_expiry"] = 1
    params["scenarios"] = [{"name": "later", "days_elapsed": 2,
                            "forward_return": 0.1}]
    with pytest.raises(ConfigError, match="days_elapsed.*expiry"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_integer_position_beyond_exact_float_range():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e-200
    params["legs"] = [
        {"name": "tiny_call", "right": "call", "strike": 1e-200,
         "iv": 0.2, "days_to_expiry": 30, "quantity": 10 ** 200,
         "multiplier": 10 ** 200}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="quantity"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_unrepresentable_integer_forward():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 10 ** 400
    with pytest.raises(ConfigError, match="forward"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_integer_multiplier_that_would_round():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"][0]["multiplier"] = 2 ** 53 + 1
    with pytest.raises(ConfigError, match="multiplier"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_labels_the_declared_currency():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["currency"] = "EUR"
    report = option_pricing.OptionScenarioReprice("stress", params).run(None, {})["report"].value
    assert report["currency"] == "EUR"
    assert report["metrics"]["base_value"] == pytest.approx(report["base_value"])


def test_option_scenario_reprice_refuses_volatility_outside_safe_envelope():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "call", "right": "call", "strike": 100.0, "iv": 0.2,
                       "days_to_expiry": 365, "quantity": 1, "multiplier": 100}]
    params["scenarios"] = [{"name": "very_high_vol", "iv_shift": 1e155}]
    with pytest.raises(ConfigError, match="volatility.*envelope"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_near_zero_volatility():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 99.99999999999999
    params["legs"] = [{"name": "call", "right": "call", "strike": 100.0, "iv": 1e-16,
                       "days_to_expiry": 365, "quantity": 1, "multiplier": 1e17}]
    params["scenarios"] = [{"name": "expiry", "days_elapsed": 365}]
    with pytest.raises(ConfigError, match="volatility.*envelope"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_discount_outside_safe_envelope():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["rate"] = 750.0
    params["legs"] = [{"name": "call", "right": "call", "strike": 100.0, "iv": 0.2,
                       "days_to_expiry": 365, "quantity": 1,
                       "multiplier": 100}]
    params["scenarios"] = [{"name": "expiry", "days_elapsed": 365}]
    with pytest.raises(ConfigError, match="discount.*envelope"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("forward,strike,iv,rate,match", [
    (100.0, 1.0, 1e-308, 0.0, "volatility.*envelope"),
    (1e-300, 1e-300, 0.2, -750.0, "discount.*envelope"),
    (100.0, 100.09004051215274, 9e-5, 0.0, "volatility.*envelope"),
])
def test_option_scenario_reprice_refuses_float_unsafe_extremes(
        forward, strike, iv, rate, match):
    params = copy.deepcopy(SCENARIO_BOOK)
    params.update(forward=forward, rate=rate)
    params["legs"] = [{"name": "call", "right": "call", "strike": strike,
                       "iv": iv, "days_to_expiry": 365,
                       "quantity": 1, "multiplier": 1}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match=match):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_forward_shock_rounded_to_zero():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["scenarios"] = [{"name": "tiny", "forward_return": 1e-16}]
    with pytest.raises(ConfigError, match="forward_return.*rounded away"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("shock,match", [
    ({"iv_shift": 1e-18}, "iv_shift.*rounded away"),
    ({"rate_shift": 1e-20}, "rate_shift.*rounded away"),
])
def test_option_scenario_reprice_refuses_shift_rounded_to_zero(shock, match):
    params = copy.deepcopy(SCENARIO_BOOK)
    params["rate"] = 0.01
    params["scenarios"] = [{"name": "tiny", **shock}]
    with pytest.raises(ConfigError, match=match):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_nonfinite_exposure_before_mark_multiplication():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e-300
    params["legs"] = [{"name": "call", "right": "call", "strike": 1e-300,
                       "iv": 0.2, "days_to_expiry": 365,
                       "quantity": 10 ** 9, "multiplier": 1e300}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="exposure"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_subnormal_mark_before_position_scaling():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e-307
    params["legs"] = [{"name": "call", "right": "call", "strike": 1e-307,
                       "iv": 0.2, "days_to_expiry": 365,
                       "quantity": 1, "multiplier": 1e307}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="model price.*normal range"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_subnormal_forward():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e-320
    params["legs"] = [{"name": "put", "right": "put", "strike": 5e-322,
                       "iv": 1.0, "days_to_expiry": 365,
                       "quantity": 1, "multiplier": 1e307}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="forward.*normal range"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_subnormal_expiry_intrinsic_mark():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["forward"] = 1e-307
    params["legs"] = [{"name": "call", "right": "call", "strike": 9.9e-308,
                       "iv": 3.0, "days_to_expiry": 365,
                       "quantity": 1, "multiplier": 1e307}]
    params["scenarios"] = [{"name": "expiry", "days_elapsed": 365}]
    with pytest.raises(ConfigError, match="expiry model price.*normal range"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("iv_shift", [-0.2, -0.3])
def test_option_scenario_reprice_expiry_ignores_irrelevant_iv_shift(iv_shift):
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "call", "right": "call", "strike": 100,
                       "iv": 0.2, "days_to_expiry": 30,
                       "quantity": 1, "multiplier": 100}]
    params["scenarios"] = [{"name": "expiry", "days_elapsed": 30,
                            "iv_shift": iv_shift}]
    report = option_pricing.OptionScenarioReprice("stress", params).run(None, {})["report"].value
    assert report["scenarios"][0]["legs"][0]["scenario_mark"] == 0
    assert report["scenarios"][0]["pnl"] == pytest.approx(-report["base_value"])


def test_option_scenario_reprice_refuses_rate_shift_rounded_in_discount_factor():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "call", "right": "call", "strike": 100,
                       "iv": 0.2, "days_to_expiry": 30,
                       "quantity": 1, "multiplier": 100}]
    params["scenarios"] = [{"name": "tiny", "rate_shift": 1e-16}]
    with pytest.raises(ConfigError, match="rate_shift.*rounded away"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("right,strike,iv,rate,expected", [
    # Independent 100-digit normal-CDF/Black-76 reference values at the
    # numeric envelope's volatility, moneyness and discount boundaries.
    ("call", 100.0, 1e-4, 0.0, 0.0039894228023520675),
    ("put", 100.0, 3.0, 0.0, 86.63855974622839),
    ("call", 100 * math.exp(3 * 0.2), 0.2, 0.0, 0.010272529426060342),
    ("call", 100.0, 0.2, -10.0, 175453.29909272136),
    ("call", 100.0, 0.2, 10.0, 0.00036163620299375836),
])
def test_option_scenario_reprice_matches_high_precision_boundary_values(
        right, strike, iv, rate, expected):
    params = copy.deepcopy(SCENARIO_BOOK)
    params["rate"] = rate
    params["legs"] = [{"name": "edge", "right": right, "strike": strike,
                       "iv": iv, "days_to_expiry": 365,
                       "quantity": 1, "multiplier": 1}]
    params["scenarios"] = [{"name": "unchanged"}]
    report = option_pricing.OptionScenarioReprice("stress", params).run(None, {})["report"].value
    assert report["base_value"] == pytest.approx(expected, rel=2e-8)
    assert report["scenarios"][0]["pnl"] == 0


@pytest.mark.parametrize("shock,forward,iv,days,rate", [
    ({"forward_return": 0.05}, 105, 0.2, 30, 0.01),
    ({"iv_shift": 0.05}, 100, 0.25, 30, 0.01),
    ({"days_elapsed": 1}, 100, 0.2, 29, 0.01),
    ({"rate_shift": 0.02}, 100, 0.2, 30, 0.03),
])
def test_option_scenario_reprice_applies_each_shock_separately(
        shock, forward, iv, days, rate):
    params = copy.deepcopy(SCENARIO_BOOK)
    params["rate"] = 0.01
    params["legs"] = [{"name": "short_put", "right": "put", "strike": 95,
                       "iv": 0.2, "days_to_expiry": 30,
                       "quantity": -2, "multiplier": 100}]
    params["scenarios"] = [{"name": "factor", **shock}]
    report = option_pricing.OptionScenarioReprice("stress", params).run(None, {})["report"].value
    row = report["scenarios"][0]
    baseline_mark = black76("put", 100, 95, 0.2, 30 / 365, rate=0.01)
    shocked_mark = black76("put", forward, 95, iv, days / 365, rate=rate)
    assert row["value"] == pytest.approx(-200 * shocked_mark)
    assert row["pnl"] == pytest.approx(-200 * (shocked_mark - baseline_mark))
    assert row["legs"][0]["pnl"] == pytest.approx(row["pnl"])


def test_option_scenario_reprice_refuses_gross_value_above_numeric_envelope():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "call", "right": "call", "strike": 100,
                       "iv": 0.2, "days_to_expiry": 365,
                       "quantity": 10 ** 9, "multiplier": 100}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="portfolio gross value.*envelope"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_refuses_shocked_gross_value_above_numeric_envelope():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "call", "right": "call", "strike": 100,
                       "iv": 0.2, "days_to_expiry": 365,
                       "quantity": 10 ** 6, "multiplier": 100}]
    params["scenarios"] = [{"name": "rally", "forward_return": 0.5}]
    with pytest.raises(ConfigError, match=r"scenarios\[0\] portfolio gross value.*envelope"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("change,match", [
    (lambda p: p.update(forward=0), "forward"),
    (lambda p: p.pop("currency"), "currency"),
    (lambda p: p.update(currency="US dollars"), "currency"),
    (lambda p: p.update(year_basis_days=0), "year_basis_days"),
    (lambda p: p.update(typo=1), "unknown"),
    (lambda p: p.update(legs=[]), "legs"),
    (lambda p: p["legs"][0].update(quantity=True), "quantity"),
    (lambda p: p["legs"][0].update(iv=0), "iv"),
    (lambda p: p["legs"][0].update(strke=90), "unknown"),
    (lambda p: p["legs"][1].update(name="long_put"), "duplicate"),
    (lambda p: p.update(scenarios=[]), "scenarios"),
    (lambda p: p["scenarios"][1].update(forward_return=-1), "forward_return"),
    (lambda p: p["scenarios"][1].update(iv_shift=-0.2), "iv_shift"),
    (lambda p: p["scenarios"][1].update(days_elapsed=-1), "days_elapsed"),
    (lambda p: p["scenarios"][1].update(rate_shift=float("inf")), "rate_shift"),
    (lambda p: p["scenarios"][1].update(forward_retrun=0.1), "unknown"),
    (lambda p: p["scenarios"][2].update(name="selloff"), "duplicate"),
    (lambda p: p["scenarios"][0].update(notes=42), "notes"),
])
def test_option_scenario_reprice_refuses_invalid_json_knobs(change, match):
    params = copy.deepcopy(SCENARIO_BOOK)
    change(params)
    with pytest.raises(ConfigError, match=match):
        option_pricing.OptionScenarioReprice("stress", params)

@pytest.mark.parametrize("right,strike,quantity,reference", [
    ("call", 125.0, 1, 0.00007360156437444373),
    ("put", 80.0, -1, 0.00005888125149955498),
])
def test_option_scenario_reprice_stable_tail_is_explicit_and_prices_both_rights(
        right, strike, quantity, reference):
    """High-precision Black-76 references at |z|=3.8917, outside legacy."""
    params = copy.deepcopy(SCENARIO_BOOK)
    params["legs"] = [{"name": "tail", "right": right, "strike": strike,
                       "iv": 0.2, "days_to_expiry": 30,
                       "quantity": quantity, "multiplier": 100}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="standardized moneyness"):
        option_pricing.OptionScenarioReprice("stress", params)
    params["numeric_policy"] = "stable_tail_v1"
    report = option_pricing.OptionScenarioReprice("stress", params).run(None, {})["report"].value
    assert report["numeric_policy"] == "stable_tail_v1"
    assert report["base_value"] == pytest.approx(quantity * 100 * reference, rel=1e-8)
    assert report["scenarios"][0]["pnl"] == 0.0


def test_option_scenario_reprice_stable_tail_refuses_outside_range_and_underflow():
    params = copy.deepcopy(SCENARIO_BOOK)
    params["numeric_policy"] = "stable_tail_v1"
    params["legs"] = [{"name": "far_put", "right": "put", "strike": 1.0,
                       "iv": 0.5, "days_to_expiry": 4,
                       "quantity": -40, "multiplier": 100}]
    params["forward"] = 4.45
    params["scenarios"] = [{"name": "riot_shock", "forward_return": 0.1,
                            "iv_shift": -0.05, "days_elapsed": 1}]
    with pytest.raises(ConfigError, match="stable-tail.*range"):
        option_pricing.OptionScenarioReprice("stress", params)

    params["forward"] = 1e-200
    params["legs"] = [{"name": "unrepresentable", "right": "call",
                       "strike": 1e-200 * math.exp(6), "iv": 0.2,
                       "days_to_expiry": 365, "quantity": 1,
                       "multiplier": 1}]
    params["scenarios"] = [{"name": "unchanged"}]
    with pytest.raises(ConfigError, match="model price"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_stable_tail_refuses_unresolved_dollar_scale():
    """A representable tail can lose dollars after a huge position multiplier."""
    params = {
        "forward": 1e6, "rate": 0.0, "currency": "USD",
        "year_basis_days": 365, "numeric_policy": "stable_tail_v1",
        "legs": [{"name": "large_tail", "right": "call",
                  "strike": 1003696.8164316323, "iv": 1e-4,
                  "days_to_expiry": 365, "quantity": 1,
                  "multiplier": 1e306}],
        "scenarios": [{"name": "unchanged"}],
    }
    # 120-digit reference full value: $626,396,658.2815887. The unguarded
    # binary64 erfc subtraction gives $626,396,673.6048335.
    with pytest.raises(ConfigError, match="stable-tail.*dollar error"):
        option_pricing.OptionScenarioReprice("stress", params)


@pytest.mark.parametrize("forward,log_ratio,multiplier", [
    (1e150, 110.7, 1e181),
    (1e308, 110.99, 1e24),
])
def test_option_scenario_reprice_stable_tail_refuses_subnormal_cdf_probability(
        forward, log_ratio, multiplier):
    """A vanished wing term can hide millions after a large multiplier."""
    params = {
        "forward": forward, "rate": 0.0, "currency": "USD",
        "year_basis_days": 365, "numeric_policy": "stable_tail_v1",
        "legs": [{"name": "far_put", "right": "put",
                  "strike": forward / math.exp(log_ratio), "iv": 3.0,
                  "days_to_expiry": 365, "quantity": 1,
                  "multiplier": multiplier}],
        "scenarios": [{"name": "unchanged"}],
    }
    # The unguarded erfc path misses a subnormal or vanished CDF term
    # while its final mark and gross book value appear valid.
    with pytest.raises(ConfigError, match="stable-tail.*normal.*probability"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_stable_tail_refuses_boundary_budget_bypass():
    """At z~3, log(F)-log(K) and log(F/K) straddle the old branch."""
    params = {
        "forward": 1.2531488658419908e149, "rate": 0.0, "currency": "USD",
        "year_basis_days": 365, "numeric_policy": "stable_tail_v1",
        "legs": [{"name": "boundary_put", "right": "put",
                  "strike": 1.2527729775682982e149, "iv": 1e-4,
                  "days_to_expiry": 365, "quantity": 1,
                  "multiplier": 2.0884482066094767e-133}],
        "scenarios": [{"name": "unchanged"}],
    }
    # A 160-digit independent reference is $1,000,000,000.0059262;
    # the legacy branch accepts a mark $0.27924 lower with no error budget.
    with pytest.raises(ConfigError, match="stable-tail.*dollar error"):
        option_pricing.OptionScenarioReprice("stress", params)


def test_option_scenario_reprice_numeric_policy_identity_and_unknown_refusal():
    from pathlib import Path
    import json

    from dskit.pipeline.document import PipelineDocument

    path = Path(__file__).parents[2] / "children/index_options/configs/run-option-scenario-stress.json"
    source = json.loads(path.read_text())
    original_hash = PipelineDocument.from_obj(source).hash
    assert original_hash == "ae6534afe4bbe52cf534d12efa882952a5beec2a11d74ed3aaf39fae652f2d95"
    opted = copy.deepcopy(source)
    opted["pipeline"]["scenario_stress"]["params"]["numeric_policy"] = "stable_tail_v1"
    assert PipelineDocument.from_obj(opted).hash != original_hash

    implicit = option_pricing.OptionScenarioReprice("stress", SCENARIO_BOOK).run(None, {})["report"].value
    explicit_legacy = copy.deepcopy(SCENARIO_BOOK)
    explicit_legacy["numeric_policy"] = "legacy"
    assert option_pricing.OptionScenarioReprice("stress", explicit_legacy).run(
        None, {})["report"].value == implicit

    params = copy.deepcopy(SCENARIO_BOOK)
    params["numeric_policy"] = "other"
    with pytest.raises(ConfigError, match="numeric_policy"):
        option_pricing.OptionScenarioReprice("stress", params)


YEARS = 21 / 252

#: (atm_ratio, put_skew_per_z, call_skew_per_z, smile_curvature).
SMILE = (0.8, 0.2, -0.05, 0.04)
#: (iv_floor, iv_ceiling, half_spread_min, half_spread_frac, rate).
REST = (0.05, 2.0, 0.05, 0.03, 0.0)
#: The 2026-09-23 calibration (module docstring), with the 2.0 ceiling.
CALIBRATED = (0.794, 0.176, -0.064, 0.045, 0.05, 2.0, 0.20, 0.005, 0.0)


def _smile_iv(z, level=20.0, atm_ratio=0.8, put=0.2, call=-0.05, curvature=0.04):
    """The smile written out independently of ``VolIndexSmileQuotes``."""
    wing = put * -z if z < 0 else call * z
    return level / 100 * (atm_ratio + wing + curvature * z ** 2)


def _strike(z, forward=1000.0, level=20.0, years=YEARS):
    return forward * math.exp(z * level / 100 * math.sqrt(years))


# -- black76 ----------------------------------------------------------------------------


def test_black76_known_value_and_put_call_parity():
    # ATM, F=K=100, vol 20%, 1y: 100 * (2 N(0.1) - 1)
    assert black76("call", 100.0, 100.0, 0.2, 1.0) == pytest.approx(7.965567, abs=1e-6)
    for strike in (80.0, 100.0, 125.0):
        call = black76("call", 100.0, strike, 0.3, 0.5, rate=0.04)
        put = black76("put", 100.0, strike, 0.3, 0.5, rate=0.04)
        assert call - put == pytest.approx(math.exp(-0.02) * (100.0 - strike))


def test_black76_monotonicity_and_refusals():
    assert RIGHTS == ("put", "call")
    calls = [black76("call", 100.0, k, 0.2, YEARS) for k in (90, 95, 100, 105, 110)]
    puts = [black76("put", 100.0, k, 0.2, YEARS) for k in (90, 95, 100, 105, 110)]
    assert calls == sorted(calls, reverse=True) and puts == sorted(puts)
    assert black76("put", 100.0, 95.0, 0.3, YEARS) > black76("put", 100.0, 95.0, 0.2, YEARS)
    for args in (("fwd", 100.0, 100.0, 0.2, 1.0), ("call", 0.0, 100.0, 0.2, 1.0),
                 ("call", 100.0, 100.0, 0.0, 1.0), ("call", 100.0, 100.0, 0.2, -1.0),
                 ("call", 100.0, float("nan"), 0.2, 1.0)):
        with pytest.raises(ValueError):
            black76(*args)
    with pytest.raises(ValueError, match="rate"):
        black76("call", 100.0, 100.0, 0.2, 1.0, rate=float("inf"))


# -- black76_delta (ADR-0193) ------------------------------------------------------------

#: One refused argument tuple per rule black76 enforces; the delta shares every one.
REFUSED = [
    ("fwd", 100.0, 100.0, 0.2, 1.0), ("call", 0.0, 100.0, 0.2, 1.0),
    ("call", 100.0, 0.0, 0.2, 1.0), ("call", 100.0, 100.0, 0.0, 1.0),
    ("call", 100.0, 100.0, 0.2, -1.0), ("call", 100.0, float("nan"), 0.2, 1.0),
    ("put", float("inf"), 100.0, 0.2, 1.0), ("put", 100.0, 100.0, True, 1.0),
    ("put", 100.0, 100.0, 0.2, None),
]


def test_black76_delta_known_values():
    # ATM, F=K=100, vol 20%, 1y: d1 = 0.1, N(0.1) = 0.539828; the put is N(0.1) - 1
    assert option_pricing.black76_delta("call", 100.0, 100.0, 0.2, 1.0) == pytest.approx(
        0.539828, abs=1e-6)
    assert option_pricing.black76_delta("put", 100.0, 100.0, 0.2, 1.0) == pytest.approx(
        -0.460172, abs=1e-6)
    # a discounted delta carries DF = exp(-rate * years) = exp(-0.02)
    assert option_pricing.black76_delta("call", 100.0, 100.0, 0.2, 0.5, rate=0.04) == \
        pytest.approx(math.exp(-0.02) * 0.5 * (1 + math.erf(0.1 * math.sqrt(0.5) / 2 ** 0.5)),
                      abs=1e-9)
    assert "black76_delta" in option_pricing.__all__


@pytest.mark.parametrize("right", RIGHTS)
@pytest.mark.parametrize("moneyness", [0.7, 0.9, 1.0, 1.1, 1.4])
@pytest.mark.parametrize("rate", [0.0, 0.04])
def test_black76_delta_is_the_forward_derivative_of_black76(right, moneyness, rate):
    forward, vol, years = 100.0, 0.25, 0.4
    strike = forward * moneyness
    step = 1e-4 * forward
    central = (black76(right, forward + step, strike, vol, years, rate)
               - black76(right, forward - step, strike, vol, years, rate)) / (2 * step)
    assert option_pricing.black76_delta(right, forward, strike, vol, years, rate) == \
        pytest.approx(central, abs=1e-7)


@pytest.mark.parametrize("rate", [0.0, 0.03, -0.01])
def test_black76_delta_put_call_relation_is_the_discount_factor(rate):
    for strike in (60.0, 100.0, 140.0):
        call = option_pricing.black76_delta("call", 100.0, strike, 0.3, 0.75, rate)
        put = option_pricing.black76_delta("put", 100.0, strike, 0.3, 0.75, rate)
        assert call - put == pytest.approx(math.exp(-rate * 0.75), abs=1e-12)
        assert 0.0 <= call <= 1.0 and -1.0 <= put <= 0.0


@pytest.mark.parametrize("args", REFUSED)
def test_black76_delta_refuses_what_black76_refuses_with_the_same_message(args):
    with pytest.raises(ValueError) as price:
        black76(*args)
    with pytest.raises(ValueError) as delta:
        option_pricing.black76_delta(*args)
    assert str(delta.value) == str(price.value)
    with pytest.raises(ValueError, match="rate"):
        option_pricing.black76_delta("call", 100.0, 100.0, 0.2, 1.0, rate=float("inf"))
    with pytest.raises(ValueError, match="rate"):
        black76("call", 100.0, 100.0, 0.2, 1.0, rate=float("nan"))


# -- VolIndexSmileQuotes ----------------------------------------------------------------


def test_atm_iv_is_atm_ratio_times_level():
    quotes = VolIndexSmileQuotes(*SMILE, *REST)
    assert quotes.iv(1000.0, 1000.0, 20.0, YEARS) == pytest.approx(0.8 * 0.20)
    assert quotes.iv(5000.0, 5000.0, 35.0, 0.25) == pytest.approx(0.8 * 0.35)


def test_put_wing_rises_with_depth():
    quotes = VolIndexSmileQuotes(*SMILE, *REST)
    zs = (-0.5, -1.0, -2.0, -3.0)
    ivs = [quotes.iv(1000.0, _strike(z), 20.0, YEARS) for z in zs]
    assert ivs == pytest.approx([_smile_iv(z) for z in zs])
    assert ivs == sorted(ivs) and ivs[0] > quotes.iv(1000.0, 1000.0, 20.0, YEARS)
    # z = -2: 0.2 * (0.8 + 0.4 + 0.16) = 0.272
    assert ivs[2] == pytest.approx(0.272)


def test_call_wing_follows_call_skew_and_curvature():
    zs = (0.5, 1.0, 2.0, 3.0)
    dipping = VolIndexSmileQuotes(0.8, 0.2, -0.05, 0.001, *REST)
    ivs = [dipping.iv(1000.0, _strike(z), 20.0, YEARS) for z in zs]
    assert ivs == pytest.approx([_smile_iv(z, curvature=0.001) for z in zs])
    assert ivs == sorted(ivs, reverse=True)  # the slope wins over this range: dips
    curved = VolIndexSmileQuotes(*SMILE, *REST)
    ivs = [curved.iv(1000.0, _strike(z), 20.0, YEARS) for z in zs]
    assert ivs == pytest.approx([_smile_iv(z) for z in zs])
    # the quadratic lifts the far wing back above ATM: z = 3 -> 0.2 * (0.8 - 0.15 + 0.36)
    assert ivs[-1] == pytest.approx(0.202)
    assert ivs[-1] > curved.iv(1000.0, 1000.0, 20.0, YEARS)
    flat = VolIndexSmileQuotes(1.0, 0.2, 0.0, 0.0, *REST)
    assert flat.iv(1000.0, _strike(2.0), 20.0, YEARS) == pytest.approx(0.2)


def test_floor_applies_to_a_low_level():
    # a positive smile still sits under the floor when the index is low
    quotes = VolIndexSmileQuotes(0.1, 0, 0, 0, 0.3, 2.0, 0, 0, 0)
    assert quotes.iv(1000.0, 1000.0, 20.0, YEARS) == 0.3


def test_ceiling_clamps_a_deep_short_dated_wing():
    """Level 15, one calendar day: the calibrated smile is unbounded in z_K."""
    quotes = VolIndexSmileQuotes(*CALIBRATED)
    day = 1 / 365
    # 10% OTM: z_K = ln(0.9) / (0.15 sqrt(1/365)) ~ -13.42 -> ~169% IV, under 2.0
    z10 = math.log(0.9) / (0.15 * math.sqrt(day))
    unclamped = 0.15 * (0.794 + 0.176 * -z10 + 0.045 * z10 ** 2)
    assert unclamped == pytest.approx(1.6889, abs=1e-4)
    assert quotes.iv(5000.0, 4500.0, 15.0, day) == pytest.approx(unclamped)
    # a tighter ceiling clamps that same leg
    tight = VolIndexSmileQuotes(*CALIBRATED[:5], 1.0, *CALIBRATED[6:])
    assert tight.iv(5000.0, 4500.0, 15.0, day) == 1.0
    # 15% OTM: ~356% before the clamp; the configs' 2.0 ceiling decides
    assert quotes.iv(5000.0, 4250.0, 15.0, day) == 2.0
    bid, mid, ask = quotes.quote("put", 5000.0, 4250.0, 15.0, day)
    assert mid == pytest.approx(black76("put", 5000.0, 4250.0, 2.0, day))


def test_spread():
    quotes = VolIndexSmileQuotes(*SMILE, *REST)
    bid, mid, ask = quotes.quote("put", 1000.0, 950.0, 20.0, YEARS)
    z = math.log(950 / 1000) / (0.2 * math.sqrt(YEARS))
    assert mid == pytest.approx(black76("put", 1000.0, 950.0, _smile_iv(z), YEARS))
    assert ask - mid == pytest.approx(max(0.05, 0.03 * mid)) == pytest.approx(mid - bid)
    far_bid, far_mid, far_ask = quotes.quote("call", 1000.0, 1400.0, 20.0, YEARS)
    assert far_bid == 0.0 and far_ask == pytest.approx(far_mid + 0.05)


def test_a_quote_pair_is_exactly_the_put_quote_then_the_call_quote():
    # One smiled IV and one (d1, d2, discount) serve both rights; each side must equal the single
    # quote bit for bit, floor and ceiling clamps and a nonzero rate included.
    for knobs in ((*SMILE, *REST), CALIBRATED, (0.1, 0, 0, 0, 0.3, 2.0, 0, 0, 0.04),
                  (0.794, 0.176, -0.064, 0.045, 0.05, 0.25, 0.20, 0.005, -0.01)):
        quotes = VolIndexSmileQuotes(*knobs)
        for forward, strike, level, years in ((1000.0, 1000.0, 20.0, YEARS), (5000.0, 4500.0, 15.0, 1 / 365),
                                              (100.0, 131.0, 35.0, 0.5), (100.0, 61.5, 80.0, 2.0),
                                              (250.0, 249.0, 9.5, 7 / 365)):
            assert quotes.quote_pair(forward, strike, level, years) == (
                quotes.quote("put", forward, strike, level, years),
                quotes.quote("call", forward, strike, level, years))


@pytest.mark.parametrize("args", [(1000.0, 1000.0, 0.0, YEARS), (1000.0, 1000.0, None, YEARS),
                                  (-1.0, 1000.0, 20.0, YEARS), (1000.0, float("inf"), 20.0, YEARS)])
def test_a_quote_pair_refuses_as_the_put_quote_does(args):
    quotes = VolIndexSmileQuotes(*SMILE, *REST)
    with pytest.raises(ValueError) as single:
        quotes.quote("put", *args)
    with pytest.raises(ValueError) as pair:
        quotes.quote_pair(*args)
    assert (type(pair.value), str(pair.value)) == (type(single.value), str(single.value))


def test_level_must_be_positive():
    quotes = VolIndexSmileQuotes(*SMILE, *REST)
    for level in (0.0, -5.0, float("nan"), None):
        with pytest.raises(ValueError, match="level"):
            quotes.iv(1000.0, 1000.0, level, YEARS)


@pytest.mark.parametrize("knobs", [
    (0.8, -0.1, 0.0, 0.0, *REST), (0.8, 0.1, 0.0, 0.0, 0.0, *REST[1:]),
    (0.8, 0.1, 0.0, 0.0, 0.05, 2.0, -1, 0.03, 0.0), (0.8, 0.1, 0.0, 0.0, 0.05, 2.0, 0.05, 1.0, 0.0),
    (0.8, 0.1, 0.0, 0.0, 0.05, 2.0, 0.05, 0.03, float("inf")),
    (0.8, True, 0.0, 0.0, *REST),
    (0.0, 0.1, 0.0, 0.0, *REST), (-0.8, 0.1, 0.0, 0.0, *REST),
    (float("nan"), 0.1, 0.0, 0.0, *REST),
    (0.8, 0.1, float("inf"), 0.0, *REST),
    (0.8, 0.1, "-0.1", 0.0, *REST),
    (0.8, 0.1, 0.0, -0.01, *REST),
    (0.8, 0.1, 0.0, float("nan"), *REST),
    (0.8, 0.1, 0.0, 0.0, 0.05, 0.0, 0.05, 0.03, 0.0),   # ceiling not positive
    (0.8, 0.1, 0.0, 0.0, 0.05, 0.05, 0.05, 0.03, 0.0),  # ceiling == floor
    (0.8, 0.1, 0.0, 0.0, 0.5, 0.4, 0.05, 0.03, 0.0),    # ceiling below floor
])
def test_knob_refusal(knobs):
    assert VolIndexSmileQuotes.problems(*knobs)
    with pytest.raises(ValueError):
        VolIndexSmileQuotes(*knobs)


@pytest.mark.parametrize("smile, wing", [
    ((0.8, 0.2, -1.0, 0.0), "call"),     # a straight negative call wing: unbounded
    ((0.8, 0.2, -0.05, 0.0), "call"),    # however shallow, with no curvature
    ((0.5, 0.2, -0.5, 0.1), "call"),     # minimum 0.5 - 0.25/0.4 = -0.125 at z = 2.5
    ((0.5, 0.2, -0.2, 0.02), "call"),    # minimum exactly 0: still refused
])
def test_a_smile_that_dips_to_zero_before_the_floor_refuses(smile, wing):
    problems = VolIndexSmileQuotes.problems(*smile, *REST)
    assert problems and f"the {wing} wing" in problems[0]
    with pytest.raises(ValueError, match="floor never masks"):
        VolIndexSmileQuotes(*smile, *REST)


def test_the_calibrated_smile_stays_positive():
    assert VolIndexSmileQuotes.problems(*CALIBRATED) == []
    # the call wing's minimum: 0.794 - 0.064^2 / (4 * 0.045) ~ 0.771 at z ~ 0.71
    quotes = VolIndexSmileQuotes(*CALIBRATED)
    z_min = 0.064 / (2 * 0.045)
    iv = quotes.iv(1000.0, _strike(z_min, level=20.0), 20.0, YEARS)
    assert iv == pytest.approx(0.2 * (0.794 - 0.064 ** 2 / (4 * 0.045)))


def test_knobs_list_the_constructor_order():
    quotes = VolIndexSmileQuotes(*CALIBRATED)
    assert tuple(getattr(quotes, k) for k in VolIndexSmileQuotes.KNOBS) == CALIBRATED


# -- black76_implied_vol (ADR-0265 node 2) -----------------------------------------------


@pytest.mark.parametrize("right", RIGHTS)
@pytest.mark.parametrize("strike", [70.0, 95.0, 100.0, 105.0, 140.0])
@pytest.mark.parametrize("vol, years, rate", [(0.05, 0.5, 0.0), (0.3, 1 / 12, 0.0),
                                              (0.8, 2.0, 0.03), (2.5, 1 / 52, 0.0)])
def test_implied_vol_inverts_black76(right, strike, vol, years, rate):
    price = black76(right, 100.0, strike, vol, years, rate)
    intrinsic = max(0.0, (100.0 - strike) if right == "call" else (strike - 100.0)) * math.exp(-rate * years)
    if price - intrinsic < 1e-4:
        pytest.skip("a price with no time value carries no vol information")
    got = option_pricing.black76_implied_vol(right, price, 100.0, strike, years, rate)
    assert got == pytest.approx(vol, rel=1e-5)


@pytest.mark.parametrize("right, price", [
    ("call", 0.0), ("put", 0.0),          # no time value: no vol reproduces it
    ("call", 100.0), ("put", 110.0),      # at the upper bound (F for a call, K for a put)
    ("call", 5.0), ("put", 5.0),          # below intrinsic for the in-the-money side (strike 90 / 110)
])
def test_implied_vol_is_none_where_no_vol_prices_it(right, price):
    strike = 90.0 if right == "call" else 110.0
    assert option_pricing.black76_implied_vol(right, price, 100.0, strike, 0.25) is None


def test_implied_vol_is_none_outside_the_declared_bracket():
    price = black76("call", 100.0, 100.0, 0.5, 0.25)
    assert option_pricing.black76_implied_vol("call", price, 100.0, 100.0, 0.25,
                                              vol_max=0.4) is None
    assert option_pricing.black76_implied_vol("call", price, 100.0, 100.0, 0.25,
                                              vol_min=0.6, vol_max=2.0) is None


@pytest.mark.parametrize("bad", [
    {"right": "straddle"}, {"price": float("nan")}, {"price": -1.0}, {"forward": 0.0},
    {"strike": -1.0}, {"years": 0.0}, {"vol_min": 0.0}, {"vol_max": 1e-5},
])
def test_implied_vol_refuses_a_malformed_input(bad):
    args = {"right": "call", "price": 5.0, "forward": 100.0, "strike": 100.0, "years": 0.25,
            "vol_min": 1e-4, "vol_max": 5.0}
    args.update(bad)
    with pytest.raises(ValueError):
        option_pricing.black76_implied_vol(**args)


def test_implied_vol_is_exported():
    assert "black76_implied_vol" in option_pricing.__all__

def test_black76_vega_matches_central_price_difference():
    """The reusable vega sizes ATM paired structures in volatility units."""
    from dskit.pipeline.option_pricing import black76, black76_vega

    eps = 1e-5
    expected = (black76("call", 120.0, 118.0, 0.3 + eps, 30 / 365)
                - black76("call", 120.0, 118.0, 0.3 - eps, 30 / 365)) / (2 * eps)
    assert black76_vega("call", 120.0, 118.0, 0.3, 30 / 365) == pytest.approx(expected, rel=1e-8)
    assert black76_vega("put", 120.0, 118.0, 0.3, 30 / 365) == pytest.approx(expected, rel=1e-8)


# ADR-0310: Black-76 gamma and theta, checked against central differences of black76.
GREEK_CASES = [(0.7, 0.4), (1.0, 0.4), (1.3, 0.4), (0.97, 7 / 365), (1.0, 7 / 365),
               (1.04, 7 / 365)]


@pytest.mark.parametrize("right", RIGHTS)
@pytest.mark.parametrize("moneyness,years", GREEK_CASES)
@pytest.mark.parametrize("rate", [0.0, 0.04])
def test_black76_gamma_is_the_second_forward_difference(right, moneyness, years, rate):
    forward, vol = 100.0, 0.25
    strike = forward * moneyness
    step = 1e-3 * forward
    central = (black76(right, forward + step, strike, vol, years, rate)
               - 2 * black76(right, forward, strike, vol, years, rate)
               + black76(right, forward - step, strike, vol, years, rate)) / step ** 2
    assert option_pricing.black76_gamma(right, forward, strike, vol, years, rate) == \
        pytest.approx(central, rel=1e-3, abs=1e-6)


@pytest.mark.parametrize("right", RIGHTS)
@pytest.mark.parametrize("moneyness,years", GREEK_CASES)
@pytest.mark.parametrize("rate", [0.0, 0.04])
def test_black76_theta_is_minus_the_derivative_in_years_to_expiry(right, moneyness, years, rate):
    forward, vol = 100.0, 0.25
    strike = forward * moneyness
    step = years * 1e-4
    central = -(black76(right, forward, strike, vol, years + step, rate)
                - black76(right, forward, strike, vol, years - step, rate)) / (2 * step)
    assert option_pricing.black76_theta(right, forward, strike, vol, years, rate) == \
        pytest.approx(central, rel=1e-5, abs=1e-6)


def test_black76_gamma_is_equal_for_call_and_put_and_positive():
    for strike in (80.0, 100.0, 125.0):
        call = option_pricing.black76_gamma("call", 100.0, strike, 0.3, 0.2, 0.03)
        put = option_pricing.black76_gamma("put", 100.0, strike, 0.3, 0.2, 0.03)
        assert call == put and call > 0


def test_black76_gamma_theta_known_atm_value():
    # F=K=100, vol 0.2, 1y, rate 0: d1 = 0.1, pdf(0.1) = 0.396953
    assert option_pricing.black76_gamma("call", 100.0, 100.0, 0.2, 1.0) == pytest.approx(
        0.396953 / (100.0 * 0.2), abs=1e-6)
    assert option_pricing.black76_theta("call", 100.0, 100.0, 0.2, 1.0) == pytest.approx(
        -100.0 * 0.396953 * 0.2 / 2, abs=1e-5)


@pytest.mark.parametrize("args", REFUSED)
@pytest.mark.parametrize("name", ["black76_gamma", "black76_theta"])
def test_black76_gamma_theta_refuse_what_black76_refuses(name, args):
    with pytest.raises(ValueError) as price:
        black76(*args)
    with pytest.raises(ValueError) as greek:
        getattr(option_pricing, name)(*args)
    assert str(greek.value) == str(price.value)


def test_black76_gamma_theta_are_exported():
    assert {"black76_gamma", "black76_theta"} <= set(option_pricing.__all__)
