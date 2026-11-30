"""GridCDFMetrics (ADR-0335 Decision 2): the metric and uncertainty layer for grid CDF forecasts.

Every fixture is synthetic and hand-computable. The grid is three knots ``-1, 0, 1`` closed by a tail of one,
so every curve is piecewise linear on ``[-2, 2]``; the uniform curve there has ``F = .25, .5, .75`` at the knots
and closed forms for the grid score, the full CRPS, its moments and its quantiles. Expected values and the
reference variance formulas are restated here independently, never read back from the module under test.
"""

import math

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")

from dskit.pipeline.libs.cdf_metrics import GridCDFMetrics
from dskit.pipeline.stats import student_t_critical

KNOTS = [-1.0, 0.0, 1.0]
UNIFORM = [0.25, 0.5, 0.75]


def config(**overrides):
    base = {
        "grid": {"knots": KNOTS, "score_weights": [1.0, 1.0, 1.0], "tail": 1.0},
        "columns": {"identity": ["key"], "expiry": "expiry", "symbol": "symbol", "quote_date": "quote_date",
                    "quote_month": "month", "horizon": "h", "outcome": "y"},
        "candidates": ["cand"],
        "references": ["ref"],
        "market_reference": "ref",
        "centre": 0.0,
        "tail_levels": {"lower": [0.25], "upper": [0.75]},
        "mass_beyond": 1.0,
        "coverage_levels": [0.5],
        "pit_bins": 4,
        "level": 0.95,
        "max_condition_number": 1e10,
        "bootstrap": {"replicates": 200, "level": 0.95, "seed": 11, "min_finite_share": 0.95},
    }
    base.update(overrides)
    return base


def panel(cells, y):
    """One row per ``(quote_date, horizon, symbol)``; the expiry is the quote date plus the horizon."""
    rows = []
    for i, (date, h, symbol) in enumerate(cells):
        rows.append({"key": f"k{i}", "quote_date": date, "h": h, "symbol": symbol,
                     "expiry": f"{date}+{h}", "month": date[:7], "y": float(y[i])})
    return pd.DataFrame(rows)


def grid_panel(n_dates=4, symbols=("a", "b", "c"), months=("2020-01", "2020-02"), h=5, seed=0):
    rng = np.random.default_rng(seed)
    cells = [(f"{months[d % len(months)]}-{10 + d:02d}", h, s) for d in range(n_dates) for s in symbols]
    return panel(cells, rng.normal(0.0, 0.8, len(cells)))


def uniform_rows(n):
    return np.tile(UNIFORM, (n, 1))


def spread_rows(a):
    """Symmetric curves ``F = a, .5, 1 - a``: second moment ``1/3 + 4a`` about zero."""
    a = np.asarray(a, float)
    return np.column_stack([a, np.full(len(a), 0.5), 1.0 - a])


def entry(table, metric, curve=None, reference=None, component=None, stratum="all", value="all"):
    t = table[(table.metric == metric) & (table.stratum == stratum) & (table.stratum_value == value)]
    t = t[t.curve.isna()] if curve is None else t[t.curve == curve]
    t = t[t.reference.isna()] if reference is None else t[t.reference == reference]
    if component is not None:
        t = t[t.component == component]
    assert len(t) == 1, (metric, curve, reference, component, len(t))
    return t.iloc[0]


def two_way_mean_variance(x, a, b):
    """Cameron-Gelbach-Miller variance of a mean: V_a + V_b - V_ab, each with G/(G-1), restated by hand."""
    x = np.asarray(x, float)
    n = len(x)
    centred = x - x.mean()
    total = 0.0
    for labels, sign in ((a, 1.0), (b, 1.0), (list(zip(a, b)), -1.0)):
        sums = {}
        for label, value in zip(labels, centred):
            sums[label] = sums.get(label, 0.0) + value
        g = len(sums)
        total += sign * g / (g - 1) * sum(s * s for s in sums.values()) / n ** 2
    return total


# ------------------------------------------------------------------------------------------- closed forms


def test_uniform_curve_scores_match_closed_forms():
    frame = panel([("2020-01-10", 5, "a"), ("2020-01-10", 5, "b")], [0.5, -1.5])
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(2), "ref": uniform_rows(2)})
    rows = result.rows
    # Grid twCRPS: trapezoid weights .5, 1, .5 at the knots.
    assert rows["cand.P"].iloc[0] == pytest.approx(0.5 * 0.25 ** 2 + 0.5 ** 2 + 0.5 * 0.25 ** 2)
    # y = -1.5 is below every knot: residuals .75, .5, .25.
    assert rows["cand.P"].iloc[1] == pytest.approx(0.5 * 0.75 ** 2 + 0.25 + 0.5 * 0.25 ** 2)
    # Full CRPS of U(-2, 2): 4 * (t^2 - t + 1/3), t = (y + 2) / 4.
    for i, y in enumerate([0.5, -1.5]):
        t = (y + 2) / 4
        assert rows["cand.D_crps"].iloc[i] == pytest.approx(4 * (t * t - t + 1 / 3))
    assert rows["cand.D_crps"].iloc[0] != pytest.approx(rows["cand.P"].iloc[0])
    assert rows["cand.V_v"].tolist() == pytest.approx([4 / 3, 4 / 3])
    assert rows["cand.V2_qlike"].iloc[0] == pytest.approx(math.log(4 / 3) + 0.25 / (4 / 3))
    assert rows["cand.C_pit"].tolist() == pytest.approx([0.625, 0.125])


def test_second_moment_about_zero_is_not_central_variance():
    # Masses .1, .2, .3, .4 on [-2,-1], [-1,0], [0,1], [1,2]: mean .5, E[x^2] = 4/3, variance 13/12.
    frame = panel([("2020-01-10", 5, "a")], [0.0])
    shifted = np.array([[0.1, 0.3, 0.6]])
    result = GridCDFMetrics(config()).score(frame, {"cand": shifted, "ref": uniform_rows(1)})
    assert result.rows["cand.V_v"].iloc[0] == pytest.approx(4 / 3)
    assert result.rows["cand.V_v"].iloc[0] != pytest.approx(13 / 12)


def test_w_halves_sum_to_p_row_by_row_and_split_the_centre_knot():
    frame = grid_panel(n_dates=6)
    rng = np.random.default_rng(3)
    cand = np.sort(rng.uniform(0.05, 0.95, (len(frame), 3)), axis=1)
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    rows = result.rows
    np.testing.assert_allclose(rows["cand.W_lower"] + rows["cand.W_upper"], rows["cand.P"], rtol=0, atol=1e-14)
    # Uniform, y = .5: the centre knot's residual .5^2 splits .5/.5 by its two adjacent gaps.
    one = GridCDFMetrics(config()).score(panel([("2020-01-10", 5, "a")], [0.5]),
                                         {"cand": uniform_rows(1), "ref": uniform_rows(1)}).rows
    assert one["cand.W_lower"].iloc[0] == pytest.approx(0.5 * 0.25 ** 2 + 0.5 * 0.25)
    assert one["cand.W_upper"].iloc[0] == pytest.approx(0.5 * 0.25 + 0.5 * 0.25 ** 2)


def test_tail_indicators_are_strict_and_coverage_endpoints_inclusive():
    # Uniform: Q(.25) = -1 and Q(.75) = 1 exactly (knots).
    y = [-1.0, 1.0, -1.0000001, 1.0000001]
    frame = panel([("2020-01-10", 5, s) for s in "abcd"], y)
    rows = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(4), "ref": uniform_rows(4)}).rows
    assert rows["cand.T_below_0.25"].tolist() == [0.0, 0.0, 1.0, 0.0]
    assert rows["cand.T_above_0.75"].tolist() == [0.0, 0.0, 0.0, 1.0]
    assert rows["cand.C_cover_0.5"].tolist() == [1.0, 1.0, 0.0, 0.0]


def test_plateau_outcome_is_above_the_left_quantile():
    cfg = config(grid={"knots": [-1.0, 0.0, 1.0, 2.0, 3.0], "score_weights": [1.0] * 5, "tail": 1.0},
                 tail_levels={"lower": [0.25], "upper": [0.95]})
    frame = panel([("2020-01-10", 5, "a")], [1.5])
    plateau = np.array([[0.0, 0.5, 0.95, 0.95, 1.0]])
    rows = GridCDFMetrics(cfg).score(frame, {"cand": plateau, "ref": plateau}).rows
    assert rows["cand.T_above_0.95"].iloc[0] == 1.0


def test_mass_beyond_k_forecast_against_realized():
    frame = panel([("2020-01-10", 5, s) for s in "abc"], [-1.5, 0.0, 1.0])
    rows = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(3), "ref": uniform_rows(3)}).rows
    assert rows["cand.T_mass_below_-1"].tolist() == pytest.approx([0.25] * 3)
    assert rows["cand.T_mass_above_1"].tolist() == pytest.approx([0.25] * 3)
    # Strict: y = 1 is not beyond +1.
    assert rows["realized.T_below_-1"].tolist() == [1.0, 0.0, 0.0]
    assert rows["realized.T_above_1"].tolist() == [0.0, 0.0, 0.0]


def test_brier_wing_and_bias_by_decision_region_scores():
    frame = panel([("2020-01-10", 5, "a"), ("2020-01-10", 5, "b")], [0.5, 0.5])
    contexts = [{"identity": ["k0"], "thresholds": [-2.0, -1.0, 1.0, 2.0], "weights": [0.25] * 4,
                 "intervals": [[-2.0, -1.0], [1.0, 2.0]]},
                {"identity": ["k1"], "thresholds": [], "weights": [], "intervals": []}]
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(2), "ref": uniform_rows(2)},
                                            contexts=contexts)
    rows = result.rows
    # F = 0, .25, .75, 1 at the thresholds against 0, 0, 1, 1: two squared errors of .0625, weight .25 each.
    assert rows["cand.B_brier"].iloc[0] == pytest.approx(0.03125)
    assert rows["cand.B_wing"].iloc[0] == pytest.approx(1 / 48)
    assert np.isnan(rows["cand.B_brier"].iloc[1])
    brier = entry(result.table, "B_brier_mean", "cand")
    assert brier["n_rows"] == 1 and brier["details"]["thresholds"] == 4
    assert brier["details"]["rows_without_context"] == 1


# ------------------------------------------------------------------------------------------- gains, pairing


def test_identical_candidate_and_reference_give_zero_gain_and_zero_difference():
    frame = grid_panel(n_dates=6)
    cand = spread_rows(np.linspace(0.05, 0.3, len(frame)))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": cand.copy()})
    t = result.table
    for metric in ("P_gain", "W_lower_gain", "W_upper_gain", "D_crps_gain", "V2_qlike_diff"):
        e = entry(t, metric, "cand", "ref")
        assert e["value"] == 0.0
        assert e["boot_low"] == 0.0 and e["boot_high"] == 0.0
        assert e["cluster_status"] == "unavailable"


def test_gain_is_ratio_of_sums_not_mean_of_row_gains():
    frame = panel([("2020-01-10", 5, "a"), ("2020-01-10", 5, "b")], [0.5, -1.5])
    shifted = np.array([[0.1, 0.3, 0.6], [0.1, 0.3, 0.6]])
    result = GridCDFMetrics(config()).score(frame, {"cand": shifted, "ref": uniform_rows(2)})
    rows = result.rows
    expected = 100 * (1 - rows["cand.P"].sum() / rows["ref.P"].sum())
    assert entry(result.table, "P_gain", "cand", "ref")["value"] == pytest.approx(expected)
    assert expected != pytest.approx(100 * np.mean(1 - rows["cand.P"] / rows["ref.P"]))


def test_raw_candidate_is_scored_as_another_curve():
    frame = grid_panel()
    cfg = config(candidates=["cand", "raw"])
    raw = np.tile([0.1, 0.3, 0.6], (len(frame), 1))
    result = GridCDFMetrics(cfg).score(frame, {"cand": uniform_rows(len(frame)), "raw": raw,
                                               "ref": uniform_rows(len(frame))})
    assert "raw.P" in result.rows
    entry(result.table, "P_gain", "raw", "ref")


def test_missing_candidate_rows_are_counted_not_imputed():
    frame = grid_panel()
    cand = uniform_rows(len(frame))
    cand[0] = np.nan
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    assert result.population["missing"]["cand"] == 1
    assert result.population["scored"] == len(frame) - 1
    assert entry(result.table, "P_mean", "cand")["n_rows"] == len(frame) - 1
    assert not result.rows["scored"].iloc[0]


def test_v1_is_mean_y2_over_mean_v():
    frame = grid_panel(n_dates=6)
    cand = spread_rows(np.linspace(0.05, 0.3, len(frame)))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    y = frame["y"].to_numpy()
    v = 1 / 3 + 4 * np.linspace(0.05, 0.3, len(frame))
    assert entry(result.table, "V1", "cand")["value"] == pytest.approx(np.mean(y * y) / np.mean(v))
    qlike = np.log(v) + y * y / v
    qref = np.log(4 / 3) + y * y / (4 / 3)
    assert entry(result.table, "V2_qlike_diff", "cand", "ref")["value"] == pytest.approx(np.mean(qlike - qref))


# ------------------------------------------------------------------------------------------- uncertainty


def balanced_panel():
    """Three expiries by two symbols, two quote dates per pair, in two months of unequal size."""
    cells, y = [], []
    rng = np.random.default_rng(5)
    for e, date in enumerate(["2020-01-10", "2020-01-17", "2020-02-14"]):
        for h in (5, 6):
            for s in ("a", "b"):
                cells.append((date, h, s))
                y.append(rng.normal())
    frame = panel(cells, y)
    frame["expiry"] = frame["quote_date"]  # three expiries, each crossed with both symbols
    return frame


def test_two_way_cluster_se_matches_hand_calculation_with_intersection():
    frame = balanced_panel()
    rng = np.random.default_rng(9)
    cand = spread_rows(rng.uniform(0.02, 0.4, len(frame)))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    e = entry(result.table, "P_mean", "cand")
    x = result.rows["cand.P"].to_numpy()
    var = two_way_mean_variance(x, frame["expiry"].tolist(), frame["symbol"].tolist())
    assert e["cluster_se"] == pytest.approx(math.sqrt(var))
    assert e["cluster_df"] == 1
    crit = student_t_critical(0.95, 1)
    assert e["cluster_low"] == pytest.approx(x.mean() - crit * math.sqrt(var))
    assert e["n_clusters_intersection"] == 6


def test_gain_delta_se_matches_linearized_brute_force_in_percentage_points():
    frame = balanced_panel()
    rng = np.random.default_rng(10)
    cand = spread_rows(rng.uniform(0.02, 0.4, len(frame)))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    a, b = result.rows["cand.P"].to_numpy(), result.rows["ref.P"].to_numpy()
    ratio = a.mean() / b.mean()
    linear = -100 * (a - ratio * b) / b.mean()  # influence of 100 (1 - mean a / mean b)
    var = two_way_mean_variance(linear, frame["expiry"].tolist(), frame["symbol"].tolist())
    e = entry(result.table, "P_gain", "cand", "ref")
    assert e["value"] == pytest.approx(100 * (1 - ratio))
    assert e["cluster_se"] == pytest.approx(math.sqrt(var), rel=1e-9)
    assert e["se_units"] == "percentage points"


def test_cluster_scarcity_is_unavailable_with_a_reason():
    frame = grid_panel(symbols=("a",))
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame)),
                                                    "ref": uniform_rows(len(frame))})
    e = entry(result.table, "P_mean", "cand")
    assert e["cluster_status"] == "unavailable"
    assert "fewer than two" in e["cluster_reason"]
    assert e["cluster_se"] is None or np.isnan(e["cluster_se"])


def test_month_bootstrap_is_paired_reproducible_and_weights_rows_not_months():
    # Month A: one row with y = 0; month B: nine rows with y = 5. Realized share above +1:
    # a whole-month draw gives 0, .9 or 1; bootstrapping month means would give 0, .5 or 1.
    cells = [("2020-01-10", 5, "a")] + [("2020-02-10", 5, f"s{i}") for i in range(9)]
    frame = panel(cells, [0.0] + [5.0] * 9)
    cfg = config(bootstrap={"replicates": 2000, "level": 0.2, "seed": 11, "min_finite_share": 0.95})
    curves = {"cand": uniform_rows(10), "ref": uniform_rows(10)}
    first = GridCDFMetrics(cfg).score(frame, curves).table
    again = GridCDFMetrics(cfg).score(frame, curves).table
    e = entry(first, "T_realized_above_1")
    assert e["boot_low"] == pytest.approx(0.9) and e["boot_high"] == pytest.approx(0.9)
    assert e["n_months"] == 2
    pd.testing.assert_frame_equal(first.drop(columns="details"), again.drop(columns="details"))
    assert e["boot_finite"] == 2000


def test_bootstrap_needs_two_months():
    frame = grid_panel(months=("2020-01",))
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame)),
                                                    "ref": uniform_rows(len(frame))})
    e = entry(result.table, "P_mean", "cand")
    assert e["boot_status"] == "unavailable" and "month" in e["boot_reason"]


def test_bootstrap_depends_on_the_seed():
    frame = grid_panel(n_dates=8, months=("2020-01", "2020-02", "2020-03", "2020-04"))
    rng = np.random.default_rng(1)
    cand = spread_rows(rng.uniform(0.02, 0.4, len(frame)))
    curves = {"cand": cand, "ref": uniform_rows(len(frame))}
    a = entry(GridCDFMetrics(config()).score(frame, curves).table, "P_mean", "cand")
    b = entry(GridCDFMetrics(config(bootstrap={"replicates": 200, "level": 0.95, "seed": 12,
                                               "min_finite_share": 0.95})).score(frame, curves).table,
              "P_mean", "cand")
    assert (a["boot_low"], a["boot_high"]) != (b["boot_low"], b["boot_high"])


# ------------------------------------------------------------------------------------------- ranking, regression


def rank_panel():
    """Date d1 has one horizon with rho +1; date d2 has three horizons each with rho -1 (six names each)."""
    names = ["a", "b", "c", "d", "e", "f"]
    spread = np.array([0.02, 0.06, 0.1, 0.14, 0.18, 0.22])  # v increasing in the name order
    cells, y, a = [], [], []
    for date, horizons, sign in (("2020-01-10", (5,), 1), ("2020-02-10", (5, 6, 7), -1)):
        for h in horizons:
            for i, s in enumerate(names):
                cells.append((date, h, s))
                y.append(math.sqrt(1.0 + (i if sign > 0 else 5 - i)))
                a.append(spread[i])
    return panel(cells, y), spread_rows(a)


def test_r1_averages_horizons_within_date_then_dates():
    frame, cand = rank_panel()
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    e = entry(result.table, "R1_spearman", "cand")
    assert e["value"] == pytest.approx(0.0)  # (1 + mean(-1, -1, -1)) / 2, not (1 - 3) / 4
    assert e["details"]["dates"] == 2 and e["details"]["cross_sections"] == 4
    # The market reference is constant across names: its partial is undefined in every cross-section.
    p = entry(result.table, "R1_partial", "cand")
    assert p["status"] == "unavailable"
    assert p["cluster_status"] == "unavailable" and p["boot_status"] == "unavailable"
    assert p["details"]["excluded_undefined"] == 4 and p["details"]["excluded_sparse"] == 0


def test_r1_refuses_duplicate_name_in_a_cross_section():
    frame, cand = rank_panel()
    frame.loc[1, "symbol"] = "a"
    with pytest.raises(ValueError, match="duplicate"):
        GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})


def test_r2_recovers_known_coefficients_and_refuses_collinear_design():
    frame = grid_panel(n_dates=10, symbols=("a", "b", "c", "d"), months=("2020-01", "2020-02", "2020-03"))
    rng = np.random.default_rng(2)
    ac, am = rng.uniform(0.02, 0.4, len(frame)), rng.uniform(0.02, 0.4, len(frame))
    vc, vm = 1 / 3 + 4 * ac, 1 / 3 + 4 * am
    frame["y"] = np.sqrt(1.0 + 2.0 * vc + 3.0 * vm)
    result = GridCDFMetrics(config()).score(frame, {"cand": spread_rows(ac), "ref": spread_rows(am)})
    e = entry(result.table, "R2_weight", "cand")
    assert e["value"] == pytest.approx(2.0, abs=1e-8)
    assert e["details"]["market_weight"] == pytest.approx(3.0, abs=1e-8)
    assert e["details"]["intercept"] == pytest.approx(1.0, abs=1e-8)
    assert len(e["details"]["month_covariance"]) == 2
    same = GridCDFMetrics(config()).score(frame, {"cand": spread_rows(am), "ref": spread_rows(am)})
    c = entry(same.table, "R2_weight", "cand")
    assert c["status"] == "unavailable" and c["reason"]
    assert c["value"] is None or np.isnan(c["value"])


def test_v3_uses_the_clustered_slope_owner():
    frame = grid_panel(n_dates=8, symbols=("a", "b", "c"))
    rng = np.random.default_rng(4)
    a = rng.uniform(0.02, 0.4, len(frame))
    v = 1 / 3 + 4 * a
    frame["y"] = np.sqrt(0.5 + 1.5 * v)
    result = GridCDFMetrics(config()).score(frame, {"cand": spread_rows(a), "ref": uniform_rows(len(frame))})
    e = entry(result.table, "V3_slope", "cand")
    assert e["value"] == pytest.approx(1.5)
    assert e["cluster_method"].startswith("clustered_calibration_slope")


def test_berkowitz_groups_by_symbol_and_horizon_and_counts_boundary_pits():
    frame = grid_panel(n_dates=8, symbols=("a", "b"))
    frame.loc[0, "y"] = 3.0  # beyond the closure: PIT exactly one
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame)),
                                                    "ref": uniform_rows(len(frame))})
    e = entry(result.table, "C_berkowitz_mean_lr", "cand")
    assert e["details"]["sequences"] == 2
    assert e["details"]["undefined"] == {"boundary_pit": 1}
    assert e["details"]["boundary_pits"] == 1


def test_pit_histogram_bins():
    frame = panel([("2020-01-10", 5, s) for s in "abcd"], [-1.5, -0.5, 0.5, 1.5])
    result = GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(4), "ref": uniform_rows(4)})
    for b in range(4):
        assert entry(result.table, "C_pit_histogram", "cand", component=str(b))["value"] == pytest.approx(0.25)


def test_jackknife_on_rank_aggregate_matches_hand_deletions():
    from dskit.pipeline.ordering import spearman

    frame, cand = rank_panel()
    rng = np.random.default_rng(0)
    frame["y"] = rng.uniform(0.5, 2.0, len(frame))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    e = entry(result.table, "R1_spearman", "cand")
    assert e["cluster_method"].startswith("delete-one-cluster jackknife")
    data = frame.assign(v=result.rows["cand.V_v"], y2=frame["y"] ** 2)

    def r1(part):
        dates = {}
        for (date, _), cell in part.groupby(["quote_date", "h"]):
            if len(cell) >= 5:
                dates.setdefault(date, []).append(spearman(cell["v"].tolist(), cell["y2"].tolist()))
        return np.mean([np.mean(rhos) for rhos in dates.values()])

    assert e["value"] == pytest.approx(r1(data))
    parts = []
    for labels in (data["expiry"], data["symbol"], data["expiry"] + "|" + data["symbol"]):
        theta = np.array([r1(data[labels != g]) for g in sorted(set(labels))])
        g = len(theta)
        parts.append((g - 1) / g * ((theta - theta.mean()) ** 2).sum())
    variance = parts[0] + parts[1] - parts[2]
    assert e["cluster_se"] == pytest.approx(math.sqrt(variance))
    assert e["cluster_df"] == 3


def test_berkowitz_value_is_the_owner_statistic_per_sequence():
    from dskit.pipeline.distribution_scores import BerkowitzTest

    frame = grid_panel(n_dates=8, symbols=("a", "b"), seed=7)
    rng = np.random.default_rng(8)
    cand = spread_rows(rng.uniform(0.02, 0.4, len(frame)))
    result = GridCDFMetrics(config()).score(frame, {"cand": cand, "ref": uniform_rows(len(frame))})
    data = frame.assign(pit=result.rows["cand.C_pit"]).sort_values("quote_date")  # chronological per symbol
    stats = [BerkowitzTest().evaluate(data.loc[data["symbol"] == s, "pit"].tolist())["statistic"]
             for s in ("a", "b")]
    e = entry(result.table, "C_berkowitz_mean_lr", "cand")
    assert e["value"] == pytest.approx(np.mean(stats))
    assert e["boot_status"] == "unavailable" and "lag pairs" in e["boot_reason"]


# ------------------------------------------------------------------------------------------- strata


def test_metrics_by_declared_strata():
    frame = grid_panel(n_dates=6)
    frame["bucket"] = np.where(frame["symbol"] == "a", "one", "two")
    result = GridCDFMetrics(config(strata=["bucket"])).score(frame, {"cand": uniform_rows(len(frame)),
                                                                     "ref": uniform_rows(len(frame))})
    one = entry(result.table, "P_mean", "cand", stratum="bucket", value="one")
    assert one["n_rows"] == int((frame["bucket"] == "one").sum())
    assert one["value"] == pytest.approx(result.rows.loc[frame["bucket"] == "one", "cand.P"].mean())


# ------------------------------------------------------------------------------------------- refusals


def test_refusals():
    frame = grid_panel()
    good = {"cand": uniform_rows(len(frame)), "ref": uniform_rows(len(frame))}
    with pytest.raises(ValueError, match="unknown"):
        GridCDFMetrics(config(typo=1))
    with pytest.raises(ValueError, match="tail"):
        GridCDFMetrics(config(grid={"knots": KNOTS, "score_weights": [1.0] * 3, "tail": 0.0}))
    with pytest.raises(ValueError, match="centre"):
        GridCDFMetrics(config(centre=0.5))
    dup = frame.copy()
    dup.loc[1, "key"] = dup.loc[0, "key"]
    with pytest.raises(ValueError, match="duplicate"):
        GridCDFMetrics(config()).score(dup, good)
    bad = uniform_rows(len(frame))
    bad[2] = [0.6, 0.5, 0.75]
    with pytest.raises(ValueError, match="monotone"):
        GridCDFMetrics(config()).score(frame, {"cand": bad, "ref": uniform_rows(len(frame))})
    nan_y = frame.copy()
    nan_y.loc[0, "y"] = np.nan
    with pytest.raises(ValueError, match="outcome"):
        GridCDFMetrics(config()).score(nan_y, good)
    with pytest.raises(ValueError, match="shape"):
        GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame) - 1),
                                               "ref": uniform_rows(len(frame))})
    with pytest.raises(ValueError, match="missing"):
        GridCDFMetrics(config()).score(frame.drop(columns="month"), good)
    ref_gap = uniform_rows(len(frame))
    ref_gap[0] = np.nan
    with pytest.raises(ValueError, match="reference"):
        GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame)), "ref": ref_gap})
    with pytest.raises(ValueError, match="curve"):
        GridCDFMetrics(config()).score(frame, {"cand": uniform_rows(len(frame))})
    contexts = [{"identity": ["wrong"], "thresholds": [], "weights": []} for _ in range(len(frame))]
    with pytest.raises(ValueError, match="context identity"):
        GridCDFMetrics(config()).score(frame, good, contexts=contexts)
    with pytest.raises(ValueError, match="market_reference"):
        GridCDFMetrics(config(market_reference="cand"))
    with pytest.raises(ValueError, match="bootstrap"):
        GridCDFMetrics(config(bootstrap={"replicates": 200, "seed": 11}))
