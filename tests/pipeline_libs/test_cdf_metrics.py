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
    assert e["boot_reason"].startswith("unavailable by construction")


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


# ------------------------------------------------------------------------------------------- jackknife scale


def wide_panel(n_dates, n_symbols, horizons=(5, 6, 7, 8, 9), seed=0):
    """One row per (quote date, horizon, symbol); expiry = date + horizon, months of ~21 dates."""
    rng = np.random.default_rng(seed)
    rows = []
    for d in range(n_dates):
        date = f"2020-{1 + d // 21:02d}-{1 + d % 21:02d}"
        for h in horizons:
            for s in range(n_symbols):
                rows.append({"key": f"{d}-{h}-{s}", "quote_date": date, "h": h, "symbol": f"s{s}",
                             "expiry": f"e{d + h}", "month": date[:7], "y": float(rng.normal(0, 0.8))})
    frame = pd.DataFrame(rows)
    a = rng.uniform(0.02, 0.4, len(frame))
    return frame, spread_rows(a), spread_rows(rng.uniform(0.02, 0.4, len(frame)))


def r1_estimators(frame, cand, ref, control):
    from dskit.pipeline.libs.cdf_metrics import _CrossSectionEstimator, _Scope, _State

    cfg = config()
    state = _State(cfg, frame, {"cand": cand, "ref": ref}, None)
    scope = _Scope(state, np.arange(len(state.y)), "all", "all")
    v = state.per_curve["cand"]["V_v"]
    market = state.per_curve["ref"]["V_v"] if control else None
    return state, scope, _CrossSectionEstimator(state, scope, v, market), v, market


@pytest.mark.parametrize("control", [False, True])
def test_r1_batched_deletions_equal_rebuilding_without_the_cluster(control):
    from dskit.pipeline.libs.cdf_metrics import _CrossSectionEstimator, _Scope

    frame, cand, ref = wide_panel(n_dates=6, n_symbols=7, horizons=(5, 6))
    frame.loc[frame.index % 5 == 0, "expiry"] = "shared"  # an expiry spanning several cross-sections
    state, scope, estimator, v, market = r1_estimators(frame, cand, ref, control)
    for codes in scope.codes()[:3]:
        groups = [scope.rows[codes == g] for g in range(int(codes.max() + 1))]
        fast = estimator.deletions(groups)
        slow = []
        for rows in groups:
            kept = _Scope(state, np.setdiff1d(scope.rows, rows), "all", "all")
            slow.append(_CrossSectionEstimator(state, kept, v, market).value() if len(kept.rows) else math.nan)
        np.testing.assert_array_equal(np.asarray(fast), np.asarray(slow))


def test_r1_jackknife_scales_to_twenty_thousand_rows():
    import time

    from dskit.pipeline.libs.cdf_metrics import _Jackknife

    frame, cand, ref = wide_panel(n_dates=125, n_symbols=32)  # 20,000 rows, 625 cross-sections
    assert len(frame) == 20_000
    elapsed = {}
    for control in (False, True):
        _, scope, estimator, _, _ = r1_estimators(frame, cand, ref, control)
        start = time.perf_counter()
        interval = _Jackknife.interval(estimator, scope, 0.95)
        elapsed[control] = time.perf_counter() - start
        assert interval["status"] == "ok"
    print(f"R1 jackknife on 20,000 rows: plain {elapsed[False]:.2f} s, partial {elapsed[True]:.2f} s")
    assert sum(elapsed.values()) < 30.0


#: Shapes of one cross-section's values; ``non_finite`` puts NaN or +-inf in v, y^2 and the control.
RANK_SHAPES = ("random", "ties", "const_v", "const_y2", "const_control", "control_is_v", "control_reversed",
               "control_tracks_y2", "signed_zeros", "non_finite")


def rank_edge_cells(seed):
    """One cross-section per (shape, size), dates of one to three horizons, in shuffled order.

    Returns the frame, ``y2`` (non-finite where the shape says, so it is set on the state after scoring), ``v``
    and the control, all aligned with the frame rows.
    """
    from dskit.pipeline.ordering import USABLE_NAMES

    rng = np.random.default_rng(seed)
    sizes = (1, 2, 3, USABLE_NAMES - 1, USABLE_NAMES, USABLE_NAMES + 1, 8, 13, 21)
    shapes = [(kind, n) for kind in RANK_SHAPES for n in sizes]
    shapes = [shapes[i] for i in rng.permutation(len(shapes))]
    rows, y2, v, control = [], [], [], []
    date, h = 0, 5
    for kind, n in shapes:
        if h > 7 or rng.uniform() < 0.5:
            date, h = date + 1, 5
        names = rng.choice(21, n, replace=False)
        a, y, c = rng.uniform(0.1, 1.0, n), rng.normal(0.0, 1.0, n), rng.uniform(0.1, 1.0, n)
        if kind == "ties":
            a, y, c = 0.5 + 0.25 * rng.integers(0, 3, n), rng.choice([-1.0, 0.0, 1.0, 2.0], n), \
                0.5 + 0.5 * rng.integers(0, 2, n)
        elif kind == "const_v":
            a = np.full(n, 0.7)
        elif kind == "const_y2":
            y = rng.choice([-0.9, 0.9], n)
        elif kind == "const_control":
            c = np.full(n, 0.3)
        elif kind == "control_is_v":
            c = a.copy()
        elif kind == "control_reversed":
            c = 2.0 - a
        elif kind == "control_tracks_y2":
            c = 3.0 * y * y + 0.1
        elif kind == "signed_zeros":
            a, c = rng.choice([-0.0, 0.0, 0.5], n), rng.choice([-0.0, 0.0, 1.0], n)
        square = y * y
        if kind == "non_finite":
            for values in (a, square, c):
                values[rng.choice(n, min(n, int(rng.integers(1, 3))), replace=False)] = \
                    rng.choice([np.nan, np.inf, -np.inf])
        for i in range(n):
            rows.append({"key": f"{date}-{h}-{names[i]}", "quote_date": f"d{date:03d}", "h": h,
                         "symbol": f"s{names[i]:02d}", "expiry": f"e{(date + h) % 4}", "month": f"m{date // 10}",
                         "y": float(y[i])})
        y2.append(square)
        v.append(a)
        control.append(c)
        h += 1
    return pd.DataFrame(rows), np.concatenate(y2), np.concatenate(v), np.concatenate(control)


def rank_estimator(frame, y2, v, control, rows=None):
    """``(state, estimator)`` over ``rows`` (default all) with ``y2`` set on the state."""
    from dskit.pipeline.libs.cdf_metrics import _CrossSectionEstimator, _Scope, _State

    state = _State(config(), frame, {"cand": uniform_rows(len(frame)), "ref": uniform_rows(len(frame))}, None)
    state.y2 = y2
    rows = np.arange(len(frame)) if rows is None else rows
    return state, _CrossSectionEstimator(state, _Scope(state, rows, "all", "all"), v, control)


def owner_cells(frame, y2, v, control, kept=None):
    """``{(date, horizon): (rows, rho)}`` from cross_section_by_stamp on each cell's kept rows (NaN: skipped)."""
    from dskit.pipeline.ordering import USABLE_NAMES, cross_section_by_stamp

    data = frame.assign(y2=y2, v=v, c=control if control is not None else 0.0)
    if kept is not None:
        data = data[kept]
    out = {}
    for (date, h), cell in data.groupby(["quote_date", "h"]):
        found = cross_section_by_stamp([0] * len(cell), cell["symbol"].tolist(), cell["y2"].tolist(),
                                       cell["v"].tolist(), min_names=USABLE_NAMES,
                                       control=None if control is None else cell["c"].tolist())
        out[(date, h)] = (len(cell), found["rho"][0] if found["rho"] else math.nan)
    return out


def owner_r1(cells):
    """Mean of the defined cross-sections within each date, then over the dates that have one."""
    dates = {}
    for (date, _), (_, rho) in sorted(cells.items()):
        if math.isfinite(rho):
            dates.setdefault(date, []).append(rho)
    return float(np.mean([sum(r) / len(r) for r in dates.values()])) if dates else math.nan


@pytest.mark.parametrize("control", [False, True])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_r1_cross_sections_equal_the_owner(seed, control):
    """Per cross-section rho is cross_section_by_stamp's to 1e-9, NaN exactly where it skips; so is the aggregate."""
    from dskit.pipeline.ordering import USABLE_NAMES

    frame, y2, v, c = rank_edge_cells(seed)
    c = c if control else None
    expected = owner_cells(frame, y2, v, c)
    rhos = [rho for _, rho in expected.values()]
    assert sum(math.isfinite(r) for r in rhos) > 10 and sum(math.isnan(r) for r in rhos) > 10
    for (date, h), (_, rho) in expected.items():
        rows = np.flatnonzero((frame["quote_date"] == date).to_numpy() & (frame["h"] == h).to_numpy())
        one = rank_estimator(frame, y2, v, c, rows)[1]
        np.testing.assert_allclose(one.value(), rho, rtol=1e-9, atol=0, err_msg=f"{date} h={h}")
    _, estimator = rank_estimator(frame, y2, v, c)
    np.testing.assert_allclose(estimator.value(), owner_r1(expected), rtol=1e-9, atol=0)
    details = estimator.details()
    sparse = sum(n < USABLE_NAMES for n, _ in expected.values())
    assert details["cross_sections"] == sum(math.isfinite(r) for r in rhos)
    assert details["cross_sections_seen"] == len(expected)
    assert details["excluded_sparse"] == sparse
    assert details["excluded_undefined"] == len(expected) - sparse - details["cross_sections"]
    assert details["dates"] == len({date for (date, _), (_, r) in expected.items() if math.isfinite(r)})


def rank_deletion_groups(frame, y2, v, c, rng):
    """Deletions of every shape: single rows, several rows of one cell, repeats, non-finite rows, whole cells
    and dates, a cell brought to and just below the minimum names, nothing, and everything."""
    from dskit.pipeline.ordering import USABLE_NAMES

    n = len(frame)
    cell = frame["quote_date"] + "|" + frame["h"].astype(str)
    sizes = cell.map(cell.value_counts())
    groups = [rng.choice(n, 1) for _ in range(6)] + [rng.choice(n, k) for k in (2, 5, 40)]  # with repeats
    wide = cell[sizes >= USABLE_NAMES + 2].iloc[0]
    members = np.flatnonzero(cell == wide)
    groups += [members[:2], members[:2].repeat(3), members[: len(members) - USABLE_NAMES + 1],
               members[: len(members) - USABLE_NAMES], members]
    bad = ~(np.isfinite(y2) & np.isfinite(v) & (np.isfinite(c) if c is not None else True))
    groups += [np.flatnonzero(bad)[:3], np.flatnonzero(frame["quote_date"] == frame["quote_date"].iloc[0]),
               np.flatnonzero(frame["symbol"] == "s03"), np.array([], dtype=int), np.arange(n)]
    return groups


@pytest.mark.parametrize("control", [False, True])
@pytest.mark.parametrize("seed, batch", [(0, None), (1, None), (2, None), (0, 1), (1, 37)])
def test_r1_deletions_equal_the_owner_on_the_remaining_rows(seed, batch, control, monkeypatch):
    """Batched deletions, a repeat of them, and ``delete`` alone equal the owner over what each leaves.

    A small ``batch`` splits the layout over many passes, one cross-section per pass at the extreme.
    """
    if batch is not None:
        monkeypatch.setattr("dskit.pipeline.libs.cdf_metrics._CROSS_SECTION_BATCH", batch)
    frame, y2, v, c = rank_edge_cells(seed)
    c = c if control else None
    _, estimator = rank_estimator(frame, y2, v, c)
    groups = rank_deletion_groups(frame, y2, v, c, np.random.default_rng(seed + 100))
    fast = estimator.deletions(groups)
    slow = []
    for rows in groups:
        kept = np.ones(len(frame), dtype=bool)
        kept[rows] = False
        slow.append(owner_r1(owner_cells(frame, y2, v, c, kept)))
    np.testing.assert_allclose(np.asarray(fast, dtype=float), np.asarray(slow, dtype=float), rtol=1e-9, atol=0)
    np.testing.assert_array_equal(estimator.deletions(groups), fast)
    np.testing.assert_array_equal([estimator.delete(rows) for rows in groups[:4]], fast[:4])
    assert math.isnan(fast[-1]) and fast[-2] == estimator.value()


@pytest.mark.parametrize("n", [280, 288, 289, 300])
def test_r1_partial_at_the_owner_spread_floor_equals_the_owner(n):
    """One adjacent swap between v and the control and another between y^2 and the control leave a residual
    spread of about 576/n^6, which crosses the owner's floor near n = 288: the owner decides both sides."""
    a = np.arange(n, dtype=float)
    c = a.copy()
    c[[10, 11]] = c[[11, 10]]
    square = c.copy()
    square[[100, 101]] = square[[101, 100]]
    frame = pd.DataFrame({"key": [f"k{i}" for i in range(n)], "quote_date": "2020-01-02", "h": 5,
                          "symbol": [f"s{i:03d}" for i in range(n)], "expiry": "e1", "month": "2020-01",
                          "y": np.sqrt(square)})
    expected = owner_cells(frame, square, 1.0 + a, 1.0 + c)
    _, estimator = rank_estimator(frame, square, 1.0 + a, 1.0 + c)
    np.testing.assert_allclose(estimator.value(), owner_r1(expected), rtol=1e-9, atol=0)
    groups = [np.array([0]), np.array([10]), np.array([n - 1])]
    slow = []
    for rows in groups:
        kept = np.ones(n, dtype=bool)
        kept[rows] = False
        slow.append(owner_r1(owner_cells(frame, square, 1.0 + a, 1.0 + c, kept)))
    np.testing.assert_allclose(estimator.deletions(groups), slow, rtol=1e-9, atol=0)
    assert math.isfinite(owner_r1(expected)) == (n < 289)


def test_r1_owner_spread_band_holds_the_owner_floor_with_room():
    """Partials near the owner's floor go to the owner: the band must contain the floor well inside it."""
    from dskit.pipeline import ordering
    from dskit.pipeline.libs.cdf_metrics import _CROSS_SECTION_OWNER_SPREAD

    assert 0.0 <= ordering._PARTIAL_EPS and 1e3 * ordering._PARTIAL_EPS <= _CROSS_SECTION_OWNER_SPREAD < 1.0


@pytest.mark.parametrize("seed", [0, 1])
def test_r1_owner_route_equals_the_batched_route(seed, monkeypatch):
    """With every partial routed to the owner (band above any spread), value and deletions are unchanged."""
    frame, y2, v, c = rank_edge_cells(seed)
    groups = rank_deletion_groups(frame, y2, v, c, np.random.default_rng(seed + 100))
    _, batched = rank_estimator(frame, y2, v, c)
    monkeypatch.setattr("dskit.pipeline.libs.cdf_metrics._CROSS_SECTION_OWNER_SPREAD", 2.0)
    _, owner = rank_estimator(frame, y2, v, c)
    np.testing.assert_allclose(owner.value(), batched.value(), rtol=1e-9, atol=0)
    np.testing.assert_allclose(owner.deletions(groups), batched.deletions(groups), rtol=1e-9, atol=0)


@pytest.mark.parametrize("outside", ["past_the_last", "between", "negative"])
def test_r1_deletion_of_a_row_outside_the_scope_is_refused(outside):
    """A deletion naming a state row the scope does not hold is refused, never read as some other row."""
    frame, y2, v, c = rank_edge_cells(0)
    rows = np.arange(0, len(frame) - 1, 2)  # every other row; the last state row is outside
    _, estimator = rank_estimator(frame, y2, v, c, rows)
    row = {"past_the_last": len(frame) - 1, "between": 1, "negative": -1}[outside]
    with pytest.raises(ValueError, match="outside the estimator's scope"):
        estimator.deletions([rows[:1], np.array([rows[2], row])])
    assert math.isfinite(estimator.delete(rows[:1]))


def production_panel(n_dates, n_symbols, seed=0):
    """Weekly expiries quoted 1 to 30 sessions ahead, about 2% of rows missing: some six cross-sections a date."""
    rng = np.random.default_rng(seed)
    day = np.arange(n_dates)
    expiries = np.arange(0, n_dates + 31, 5)
    on, listed = np.nonzero((expiries[None, :] > day[:, None]) & (expiries[None, :] <= day[:, None] + 30))
    cell = np.repeat(np.arange(len(on)), n_symbols)
    symbol = np.tile(np.arange(n_symbols), len(on))
    keep = rng.uniform(size=len(cell)) > 0.02
    cell, symbol = cell[keep], symbol[keep]
    date, expiry = on[cell], expiries[listed[cell]]
    frame = pd.DataFrame({"key": np.arange(len(cell)).astype(str), "quote_date": pd.Series(date).map("d{:05d}".format),
                          "h": expiry - date, "symbol": pd.Series(symbol).map("s{:02d}".format),
                          "expiry": pd.Series(expiry).map("e{:05d}".format),
                          "month": pd.Series(date // 21).map("m{:04d}".format), "y": rng.normal(0.0, 0.8, len(cell))})
    a = rng.uniform(0.02, 0.4, len(frame))
    return frame, spread_rows(a), spread_rows(np.clip(a + rng.normal(0.0, 0.05, len(a)), 0.02, 0.4))


def test_r1_jackknife_scales_to_a_production_shaped_panel():
    """About 188,000 rows, 6,000 cross-sections of 32 names, 205 expiries and 6,560 intersection clusters."""
    import time

    from dskit.pipeline.libs.cdf_metrics import _CrossSectionEstimator, _Jackknife, _Scope, _State

    frame, cand, ref = production_panel(n_dates=1000, n_symbols=32)
    state = _State(config(), frame, {"cand": cand, "ref": ref}, None)
    scope = _Scope(state, np.arange(len(state.y)), "all", "all")
    assert len(scope.rows) > 180_000
    elapsed = {}
    for control in (None, state.per_curve["ref"]["V_v"]):
        start = time.perf_counter()
        estimator = _CrossSectionEstimator(state, scope, state.per_curve["cand"]["V_v"], control)
        interval = _Jackknife.interval(estimator, scope, 0.95)
        elapsed[control is None] = time.perf_counter() - start
        assert interval["status"] == "ok"
    print(f"R1 jackknife on {len(scope.rows):,} rows: plain {elapsed[True]:.2f} s, partial {elapsed[False]:.2f} s")
    assert sum(elapsed.values()) < 15.0


def berkowitz_estimator(frame, cand, ref):
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator, _Scope, _State

    state = _State(config(), frame, {"cand": cand, "ref": ref}, None)
    scope = _Scope(state, np.arange(len(state.y)), "all", "all")
    pit = state.per_curve["cand"]["C_pit"]
    return state, scope, _BerkowitzEstimator(state, scope, pit), pit


def test_berkowitz_deletions_equal_rebuilding_without_the_cluster():
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator, _Scope

    frame, cand, ref = wide_panel(n_dates=12, n_symbols=4, horizons=(5, 6))
    state, scope, estimator, pit = berkowitz_estimator(frame, cand, ref)
    for codes in scope.codes()[:3]:
        groups = [scope.rows[codes == g] for g in range(int(codes.max() + 1))]
        fast = estimator.deletions(groups)
        slow = [_BerkowitzEstimator(state, _Scope(state, np.setdiff1d(scope.rows, rows), "all", "all"),
                                    pit).value() for rows in groups]
        np.testing.assert_allclose(fast, slow, rtol=1e-9, atol=1e-9, equal_nan=True)


def test_berkowitz_jackknife_scales_to_twenty_thousand_rows():
    import time

    from dskit.pipeline.libs.cdf_metrics import _Jackknife

    frame, cand, ref = wide_panel(n_dates=125, n_symbols=32)
    _, scope, estimator, _ = berkowitz_estimator(frame, cand, ref)
    start = time.perf_counter()
    interval = _Jackknife.interval(estimator, scope, 0.95)
    elapsed = time.perf_counter() - start
    print(f"Berkowitz jackknife on 20,000 rows: {elapsed:.2f} s")
    assert interval["status"] == "ok" and elapsed < 60.0


def sequence_frame(outcomes):
    """One (symbol, horizon) sequence per array of outcomes, one row per quote date, horizons 5 and 6 alternating.

    Under the uniform curve the PIT is ``(y + 2) / 4`` inside the closure and exactly 0 or 1 beyond it.
    """
    rows = []
    for s, values in enumerate(outcomes):
        symbol, h = f"s{s // 2:03d}", 5 + s % 2
        for d, y in enumerate(values):
            rows.append({"key": f"{s}-{d}", "quote_date": f"d{d:05d}", "h": h, "symbol": symbol,
                         "expiry": f"e{d + h}", "month": f"m{d // 21:04d}", "y": float(y)})
    return pd.DataFrame(rows)


def edge_outcomes(seed):
    """Random sequences mixed with every case the owner refuses or nearly refuses, in shuffled order."""
    rng = np.random.default_rng(seed)
    out = [rng.uniform(-1.9, 1.9, int(rng.integers(5, 40))) for _ in range(12)]
    out += [rng.uniform(-1.9, 1.9, k) for k in (1, 2, 3, 4)]  # below and at MIN_PITS
    for where in (0, 7, -1):  # one PIT of exactly 0 or 1, first, inside, last
        y = rng.uniform(-1.9, 1.9, 15)
        y[where] = rng.choice([-3.0, 3.0])
        out.append(y)
    out += [np.full(10, 0.3), np.zeros(6), np.full(4, -1.2)]  # constant PITs: sxx <= 0
    out += [np.tile([0.7, -0.4], 6), np.tile([1.1, -0.9], 2), np.r_[np.tile([0.2, -1.5], 2), 0.2]]  # exact AR(1)
    out += [0.3 + scale * rng.standard_normal(20) for scale in (1e-12, 1e-7, 1e-4, 1e-2)]  # nearly constant
    return [out[i] for i in rng.permutation(len(out))]


def owner_sequence(u):
    """``(statistic, reason)`` of one chronological PIT sequence, restated from BerkowitzTest by hand."""
    from dskit.pipeline.distribution_scores import BerkowitzTest

    u = [float(v) for v in u]
    if any(v <= 0.0 or v >= 1.0 for v in u):
        return math.nan, "boundary_pit"
    if len(u) < BerkowitzTest.MIN_PITS:
        return math.nan, "too_few_pits"
    stat = BerkowitzTest().evaluate(u)["statistic"]
    return (math.nan, "degenerate_fit") if stat is None else (stat, None)


def owner_sequences(frame, pit, kept=None):
    """The owner's result per (symbol, horizon) sequence of the kept rows, in the estimator's sequence order."""
    data = frame.assign(pit=pit) if kept is None else frame.assign(pit=pit)[kept]
    return [owner_sequence(part.sort_values("quote_date")["pit"]) for _, part in data.groupby(["symbol", "h"])]


def owner_mean(results):
    values = [s for s, reason in results if reason is None]
    return sum(values) / len(values) if values else math.nan


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_berkowitz_sequences_equal_the_owner_test(seed):
    """Per sequence the statistic is BerkowitzTest's to 1e-9 and the reason is the owner's, in sequence order."""
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator, _Scope

    frame = sequence_frame(edge_outcomes(seed))
    state, scope, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    expected = owner_sequences(frame, pit)
    assert {reason for _, reason in expected} == {None, "boundary_pit", "too_few_pits", "degenerate_fit"}
    for (_, part), (stat, reason) in zip(frame.groupby(["symbol", "h"]), expected):
        one = _BerkowitzEstimator(state, _Scope(state, part.index.to_numpy(), "all", "all"), pit)
        assert one.details()["undefined"] == ({} if reason is None else {reason: 1})
        if reason is None:
            assert one.value() == pytest.approx(stat, rel=1e-9, abs=1e-9)
        else:
            assert math.isnan(one.value())
    first_seen = {}
    for _, reason in expected:
        if reason is not None:
            first_seen[reason] = first_seen.get(reason, 0) + 1
    details = estimator.details()
    assert list(details["undefined"].items()) == list(first_seen.items())
    assert details["sequences"] == len(expected)
    assert details["defined"] == sum(reason is None for _, reason in expected)
    assert details["boundary_pits"] == int(((pit <= 0.0) | (pit >= 1.0)).sum())
    assert estimator.value() == pytest.approx(owner_mean(expected), rel=1e-9)


@pytest.mark.parametrize("seed, batch", [(0, None), (1, None), (0, 1), (1, 37)])
def test_berkowitz_deletions_equal_the_owner_test_on_the_remaining_rows(seed, batch, monkeypatch):
    """Batched deletions, and ``delete`` alone, equal the owner's mean over what each deletion leaves.

    A small ``batch`` splits the deletions over many passes, one sequence per pass at the extreme.
    """
    if batch is not None:
        monkeypatch.setattr("dskit.pipeline.libs.cdf_metrics._BERKOWITZ_BATCH", batch)
    frame = sequence_frame(edge_outcomes(seed))
    state, scope, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    rng = np.random.default_rng(seed + 100)
    boundary = np.flatnonzero((pit <= 0.0) | (pit >= 1.0))
    groups = [rng.choice(len(frame), k, replace=False) for k in (1, 1, 2, 5, 25, len(frame) // 2)]
    groups += [boundary[:1], boundary, np.flatnonzero(frame["symbol"] == "s000"), np.array([], dtype=int),
               np.arange(len(frame))]
    fast = estimator.deletions(groups)
    slow = []
    for rows in groups:
        kept = np.ones(len(frame), dtype=bool)
        kept[rows] = False
        slow.append(owner_mean(owner_sequences(frame, pit, kept)))
    np.testing.assert_allclose(np.asarray(fast, dtype=float), np.asarray(slow, dtype=float), rtol=1e-9)
    assert [estimator.delete(rows) for rows in groups[:3]] == fast[:3]


def single_sequence(outcomes):
    """The estimator over one sequence of outcomes, and the owner's ``(statistic, reason)`` for it."""
    frame = sequence_frame([outcomes])
    _, _, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    return estimator, owner_sequence(pit)


@pytest.mark.parametrize("outcomes", [[0.1, 3.0], [3.0, -0.4], [-3.0, 0.2, 0.9]])
def test_berkowitz_boundary_pit_outranks_too_few_pits(outcomes):
    """A sequence shorter than MIN_PITS that holds a PIT of exactly 0 or 1 is a boundary_pit, as the owner says."""
    estimator, (_, reason) = single_sequence(outcomes)
    assert reason == "boundary_pit"
    assert estimator.details()["undefined"] == {"boundary_pit": 1}


@pytest.mark.parametrize("ratio, intercept, n", [(0.5, 0.0, 12), (0.9, 0.0, 6), (-0.8, 0.1, 12), (0.3, 0.1, 30),
                                                 (0.75, 0.0, 12)])
def test_berkowitz_exact_ar1_chain_equals_the_owner(ratio, intercept, n):
    """z_t = intercept + ratio z_{t-1} fits with only rounding left; the near-zero residual goes to the owner."""
    from statistics import NormalDist

    z = [1.0]
    for _ in range(n - 1):
        z.append(intercept + ratio * z[-1])
    estimator, (stat, reason) = single_sequence([4.0 * NormalDist().cdf(v) - 2.0 for v in z])
    if reason is None:
        assert estimator.value() == pytest.approx(stat, rel=1e-9)
    else:
        assert math.isnan(estimator.value()) and estimator.details()["undefined"] == {reason: 1}


@pytest.mark.parametrize("spread", [1e-3, 1e-2])
def test_berkowitz_long_nearly_constant_sequence_equals_the_owner(spread):
    """3,000 PITs at z near 5: the owner decides the tighter one, the batch computes the other under cancellation."""
    from statistics import NormalDist

    z = 5.0 + spread * np.random.default_rng(3).standard_normal(3000)
    estimator, (stat, reason) = single_sequence([4.0 * NormalDist().cdf(v) - 2.0 for v in z])
    assert reason is None
    assert estimator.value() == pytest.approx(stat, rel=1e-9)


def test_berkowitz_jackknife_scales_to_long_sequences():
    """Sixteen sequences of 1,000 quote dates: every expiry deletion re-tests all sixteen, each 1,000 long."""
    import time

    from dskit.pipeline.libs.cdf_metrics import _Jackknife

    rng = np.random.default_rng(0)
    frame = sequence_frame([rng.uniform(-1.8, 1.8, 1000) for _ in range(16)])
    _, scope, estimator, _ = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    start = time.perf_counter()
    interval = _Jackknife.interval(estimator, scope, 0.95)
    elapsed = time.perf_counter() - start
    print(f"Berkowitz jackknife on 16 sequences of 1,000 dates: {elapsed:.2f} s")
    assert interval["status"] == "ok" and elapsed < 15.0


# =========================================================================================== eligibility layer
#
# Stage fixtures: four scored units, each its own regime, quote months inside units. Outcomes stay inside
# (-0.1, 0.1), strictly between the knots -1 and 1, so a symmetric curve F = a, .5, 1 - a scores exactly
# P = a^2 + 1/4 on every row: the sign of every paired gain is set by the a's alone.

UNITS = ["u1", "u2", "u3", "u4"]
REGIMES = ["r1", "r2", "r3", "r4"]
REQUIRED = ["neutral", "mkt", "base"]
FLOORS = {"min_share_of_base_rows": 0.5, "min_roster_share": 0.5}


def stage_panel(months_per_unit=2, dates_per_month=2, symbols=("a", "b", "c"), seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for u, unit in enumerate(UNITS):
        for m in range(months_per_unit):
            month = f"202{u}-{m + 1:02d}"
            for d in range(dates_per_month):
                date = f"{month}-{10 + d:02d}"
                for s in symbols:
                    rows.append({"key": f"{date}-{s}", "quote_date": date, "h": 5, "symbol": s,
                                 "expiry": f"{date}+5", "month": month, "y": float(rng.uniform(-0.1, 0.1)),
                                 "unit": unit, "regime": REGIMES[u]})
    return pd.DataFrame(rows)


def by_unit(frame, values):
    """Curves F = a, .5, 1 - a with ``a`` from a per-unit list (P = a^2 + 1/4 on every row)."""
    a = frame["unit"].map(dict(zip(UNITS, values))).to_numpy(float)
    return spread_rows(a)


def pattern(frame, signs):
    """A reference the a = .2 candidate beats ('+', a = .3), loses to ('-', a = .1) or ties ('0') per unit."""
    return by_unit(frame, [{"+": 0.3, "-": 0.1, "0": 0.2}[s] for s in signs])


def stage_config(**overrides):
    metrics = config(market_reference="neutral")
    metrics.pop("candidates")
    metrics.pop("references")
    base = {
        "metrics": metrics,
        "references": {"required": list(REQUIRED), "optional": ["recal"]},
        "units": {"unit_column": "unit", "regime_column": "regime"},
        "gates": [],
        "skill_gate": {"score": "P", "references": list(REQUIRED), "min_units": 3},
        "eligibility_gate": {"score": "P", "references": REQUIRED + ["recal"], "min_units": 3,
                             "min_regimes": 3, "reading": "joint"},
        "primary": {"metric": "P_gain", "reference": "neutral"},
        "selection": {"rule": "one_standard_error", "min_eligible": 1},
        "null": {"draws": 200, "seed": 11},
    }
    base.update(overrides)
    return base


def stage_inventory(**available):
    full = {name: list(UNITS) for name in REQUIRED + ["recal"]}
    full.update(available)
    return ReferenceInventory(units=UNITS, regimes=REGIMES, required=REQUIRED, optional=["recal"],
                              available=full)


def keys_of(frame, curve=None):
    keep = np.ones(len(frame), bool) if curve is None else np.isfinite(curve).all(axis=1)
    return [(k,) for k, ok in zip(frame["key"], keep) if ok]


def run_stage(frame, curves, info, cfg=None, inventory=None, roster_names=None, floors=FLOORS):
    inventory = inventory or stage_inventory()
    names = roster_names or list(info)
    roster = ComparisonRoster(floors).freeze(keys_of(frame), {n: keys_of(frame, curves[n]) for n in names},
                                             inventory)
    scored = {k: v for k, v in curves.items() if k in info or k not in names}  # coverage-ineligible: not scored
    return StageEvaluation(cfg or stage_config()).evaluate(roster, roster.digest, frame, scored, info)


def all_beaten(frame, **extra):
    curves = {name: pattern(frame, "++++") for name in REQUIRED + ["recal"]}
    curves.update(extra)
    return curves


from dskit.pipeline.libs.cdf_metrics import (  # noqa: E402
    ComparisonRoster,
    GateSet,
    ReferenceInventory,
    StageEvaluation,
)


# ------------------------------------------------------------------------------------------- D1 roster


def test_coverage_floor_is_inclusive_and_an_ineligible_candidate_never_shrinks_the_roster():
    base = [(f"k{i}",) for i in range(10)]
    roster = ComparisonRoster(FLOORS).freeze(
        base, {"at_floor": base[:5], "below": base[:4], "wide": base}, stage_inventory())
    coverage = {c["candidate"]: c for c in roster.coverage}
    assert coverage["at_floor"]["share"] == 0.5 and coverage["at_floor"]["eligible"]
    assert coverage["below"]["share"] == 0.4 and not coverage["below"]["eligible"]
    assert roster.eligible == ("at_floor", "wide")
    assert set(roster.keys) == set(base[:5])  # not base[:4]: the ineligible one left the intersection
    assert roster.share == 0.5 and roster.status == "ok"


def test_roster_hash_is_stable_under_row_order_and_changes_with_a_row():
    base = [(f"k{i}",) for i in range(10)]
    floors = ComparisonRoster(FLOORS)
    one = floors.freeze(base, {"a": base[:6], "b": base[2:]}, stage_inventory())
    two = floors.freeze(base[::-1], {"b": base[2:][::-1], "a": base[5::-1]}, stage_inventory())
    assert one.roster_hash == two.roster_hash and one.digest == two.digest
    moved = floors.freeze(base, {"a": base[:5] + base[6:7], "b": base[2:]}, stage_inventory())
    assert moved.roster_hash != one.roster_hash
    other_inventory = floors.freeze(base, {"a": base[:6], "b": base[2:]}, stage_inventory(recal=["u1"]))
    assert other_inventory.roster_hash == one.roster_hash
    assert other_inventory.inventory_hash != one.inventory_hash and other_inventory.digest != one.digest


def test_intersection_below_the_floor_stops_for_the_owner_without_a_ranking():
    frame = stage_panel()
    n = len(frame)
    cand = by_unit(frame, [0.2] * 4)
    left, right = cand.copy(), cand.copy()
    left[int(0.6 * n):] = np.nan
    right[: int(0.4 * n)] = np.nan
    curves = all_beaten(frame, left=left, right=right)
    result = run_stage(frame, curves, {"left": {"inputs": 1, "identifier": 1},
                                       "right": {"inputs": 1, "identifier": 2}})
    assert result.roster.share < 0.5
    assert result.status == "stopped_for_owner" and "roster" in result.reason
    assert result.metrics is None and result.selection is None
    board = result.leaderboard.set_index("candidate")
    assert board["selection"].to_dict() == {"left": "not_scored", "right": "not_scored"}
    assert board.loc["left", "coverage_share"] == int(0.6 * n) / n and board.loc["left", "identifier"] is None


def test_scoring_refuses_a_row_outside_the_roster_and_a_mismatched_hash():
    frame = stage_panel()
    cand = by_unit(frame, [0.2] * 4)
    curves = all_beaten(frame, cand=cand)
    info = {"cand": {"inputs": 1, "identifier": 1}}
    roster = ComparisonRoster(FLOORS).freeze(keys_of(frame)[:-1], {"cand": keys_of(frame)}, stage_inventory())
    evaluation = StageEvaluation(stage_config())
    with pytest.raises(ValueError, match="outside the frozen roster"):
        evaluation.evaluate(roster, roster.digest, frame, curves, info)
    whole = ComparisonRoster(FLOORS).freeze(keys_of(frame), {"cand": keys_of(frame)}, stage_inventory())
    with pytest.raises(ValueError, match="digest"):
        evaluation.evaluate(whole, roster.digest, frame, curves, info)
    with pytest.raises(ValueError, match="roster row"):
        evaluation.evaluate(whole, whole.digest, frame.iloc[1:].reset_index(drop=True),
                            {k: v[1:] for k, v in curves.items()}, info)


def test_refusals_of_the_eligibility_layer():
    with pytest.raises(ValueError, match="unknown"):
        ComparisonRoster({**FLOORS, "typo": 1})
    with pytest.raises(ValueError, match="unknown"):
        StageEvaluation(stage_config(typo=1))
    with pytest.raises(ValueError, match="unknown"):
        StageEvaluation(stage_config(null={"draws": 10, "seed": 1, "extra": 2}))
    with pytest.raises(ValueError, match="candidates"):
        StageEvaluation(stage_config(metrics={**stage_config()["metrics"], "candidates": ["x"]}))
    with pytest.raises(ValueError, match="skill_gate"):
        StageEvaluation(stage_config(skill_gate={"score": "P", "references": ["recal"], "min_units": 3}))
    with pytest.raises(ValueError, match="reading"):
        StageEvaluation(stage_config(eligibility_gate={**stage_config()["eligibility_gate"], "reading": "any"}))
    with pytest.raises(ValueError, match="rule"):
        StageEvaluation(stage_config(selection={"rule": "argmax"}))
    with pytest.raises(ValueError, match="available"):
        ReferenceInventory(units=UNITS, regimes=REGIMES, required=REQUIRED, optional=[],
                           available={"neutral": UNITS})


# ------------------------------------------------------------------------------------------- D2 gates


ZOO_GATES = [
    {"name": "G1", "conditions": [{"metric": "W_lower_gain", "reference": "neutral", "at_least": 0.0}]},
    {"name": "G2", "conditions": [{"metric": "B_brier_mean", "at_most_reference": "neutral"}]},
    {"name": "G3", "conditions": [{"metric": "T_below_0.05", "between": [0.035, 0.065]},
                                  {"metric": "T_below_0.01", "between": [0.005, 0.02]},
                                  {"metric": "T_above_0.95", "between": [0.035, 0.065]}]},
    {"name": "G4", "conditions": [{"metric": "C_coverage_0.5", "between": [0.47, 0.53]},
                                  {"metric": "C_coverage_0.8", "between": [0.77, 0.83]}]},
    {"name": "G5", "conditions": [{"metric": "V1", "between": [0.85, 1.2]}]},
]


def gate_table(**values):
    """A metric table with one candidate at the given values (defaults on the gates' boundaries)."""
    point = {("W_lower_gain", "cand", "neutral"): 0.0, ("B_brier_mean", "cand", None): 0.125,
             ("B_brier_mean", "neutral", None): 0.125, ("T_below_0.05", "cand", None): 0.035,
             ("T_below_0.01", "cand", None): 0.02, ("T_above_0.95", "cand", None): 0.065,
             ("C_coverage_0.5", "cand", None): 0.47, ("C_coverage_0.8", "cand", None): 0.83,
             ("V1", "cand", None): 0.85}
    for name, value in values.items():
        key = next(k for k in point if k[0] == name and k[1] == "cand")
        point[key] = value
    rows = [{"metric": m, "curve": c, "reference": r, "component": None, "stratum": "all",
             "stratum_value": "all", "value": v, "status": "ok" if v is not None else "unavailable"}
            for (m, c, r), v in point.items()]
    rows.append({"metric": "V1", "curve": "cand", "reference": None, "component": None, "stratum": "unit",
                 "stratum_value": "u1", "value": 5.0, "status": "ok"})  # a stratum row never gates
    return pd.DataFrame(rows)


def statuses(results):
    return {g["name"]: g["status"] for g in results}


def test_zoo_gates_as_configuration_pass_on_their_inclusive_boundaries():
    gates = GateSet(ZOO_GATES)
    assert statuses(gates.evaluate(gate_table(), "cand")) == {f"G{i}": "pass" for i in range(1, 6)}
    upper = gate_table(**{"T_below_0.05": 0.065, "T_below_0.01": 0.005, "T_above_0.95": 0.035,
                          "C_coverage_0.5": 0.53, "C_coverage_0.8": 0.77, "V1": 1.2})
    assert set(statuses(gates.evaluate(upper, "cand")).values()) == {"pass"}


def test_zoo_gates_fail_just_outside_and_an_unavailable_metric_never_passes():
    gates = GateSet(ZOO_GATES)
    outside = gate_table(W_lower_gain=-1e-9, B_brier_mean=0.1250001, **{"T_below_0.01": 0.0200001},
                         **{"C_coverage_0.8": 0.8300001}, V1=0.8499999)
    assert set(statuses(gates.evaluate(outside, "cand")).values()) == {"fail"}
    missing = gate_table(V1=None)
    result = statuses(gates.evaluate(missing, "cand"))
    assert result["G5"] == "unavailable"
    absent = gate_table()
    absent = absent[absent.metric != "W_lower_gain"]
    assert statuses(gates.evaluate(absent, "cand"))["G1"] == "unavailable"
    no_reference = gate_table()
    no_reference = no_reference[~((no_reference.metric == "B_brier_mean") & (no_reference.curve == "neutral"))]
    assert statuses(gates.evaluate(no_reference, "cand"))["G2"] == "unavailable"


def test_gate_language_refuses_unknown_and_ambiguous_conditions():
    with pytest.raises(ValueError, match="unknown"):
        GateSet([{"name": "G", "conditions": [{"metric": "V1", "between": [0, 1], "typo": 1}]}])
    with pytest.raises(ValueError, match="exactly one"):
        GateSet([{"name": "G", "conditions": [{"metric": "V1", "between": [0, 1], "at_least": 0}]}])
    with pytest.raises(ValueError, match="between"):
        GateSet([{"name": "G", "conditions": [{"metric": "V1", "between": [1, 0]}]}])
    with pytest.raises(ValueError, match="distinct"):
        GateSet([{"name": "G", "conditions": [{"metric": "V1", "at_least": 0}]}] * 2)


# ------------------------------------------------------------------------------------------- D3 sign gates


COUNTER = {"neutral": "++-+", "mkt": "+-++", "base": "-+++"}  # units (+,+,-), (+,-,+), (-,+,+), (+,+,+)


def counterexample(reading):
    frame = stage_panel()
    curves = {name: pattern(frame, signs) for name, signs in COUNTER.items()}
    curves["recal"] = pattern(frame, "++++")
    curves["cand"] = by_unit(frame, [0.2] * 4)
    cfg = stage_config(eligibility_gate={**stage_config()["eligibility_gate"], "reading": reading})
    return run_stage(frame, curves, {"cand": {"inputs": 1, "identifier": 1}}, cfg)


def test_joint_reading_and_per_reference_reading_disagree_on_the_counterexample():
    joint, per_reference = counterexample("joint"), counterexample("per_reference")
    for result in (joint, per_reference):
        gate = result.candidates["cand"]["eligibility_gate"]
        assert {r: gate["references"][r]["units_passed"] for r in COUNTER} == {r: 3 for r in COUNTER}
        assert gate["units_passed_joint"] == 1 and gate["regimes_passed_joint"] == 1
        assert result.candidates["cand"]["skill_gate"]["status"] == "pass"
    assert joint.candidates["cand"]["eligibility_gate"]["status"] == "fail"
    assert not joint.candidates["cand"]["eligible"]
    assert per_reference.candidates["cand"]["eligibility_gate"]["status"] == "pass"
    assert per_reference.candidates["cand"]["eligible"]
    assert joint.status == "stopped_for_owner" and per_reference.status == "selected"


def test_a_zero_gain_is_not_above_zero():
    frame = stage_panel()
    cand = by_unit(frame, [0.2] * 4)
    tied = all_beaten(frame, cand=cand, neutral=pattern(frame, "0+++"))
    cfg = stage_config(skill_gate={"score": "P", "references": list(REQUIRED), "min_units": 4})
    result = run_stage(frame, tied, {"cand": {"inputs": 1, "identifier": 1}}, cfg)
    skill = result.candidates["cand"]["skill_gate"]
    assert skill["references"]["neutral"]["unit_gains"]["u1"] == 0.0
    assert skill["references"]["neutral"]["units_passed"] == 3 and skill["status"] == "fail"
    pooled = all_beaten(frame, cand=cand, neutral=cand.copy())
    flat = run_stage(frame, pooled, {"cand": {"inputs": 1, "identifier": 1}})
    assert flat.candidates["cand"]["skill_gate"]["references"]["neutral"]["pooled_gain"] == 0.0
    assert flat.candidates["cand"]["skill_gate"]["status"] == "fail"


def test_optional_reference_in_three_of_four_units_is_indeterminate_and_does_not_gate():
    frame = stage_panel()
    curves = all_beaten(frame, cand=by_unit(frame, [0.2] * 4))
    del curves["recal"]
    result = run_stage(frame, curves, {"cand": {"inputs": 1, "identifier": 1}},
                       inventory=stage_inventory(recal=["u1", "u2", "u3"]))
    gate = result.candidates["cand"]["eligibility_gate"]
    assert "recal" in gate["indeterminate"] and "u4" in gate["indeterminate"]["recal"]
    assert gate["gating_references"] == REQUIRED
    assert gate["status"] == "pass" and result.candidates["cand"]["eligible"]
    assert result.roster.inventory.indeterminate.keys() == {"recal"}
    with pytest.raises(ValueError, match="recal"):
        run_stage(frame, all_beaten(frame, cand=by_unit(frame, [0.2] * 4)),
                  {"cand": {"inputs": 1, "identifier": 1}}, inventory=stage_inventory(recal=["u1"]))


def test_required_reference_missing_in_a_unit_makes_the_sign_gates_unavailable():
    frame = stage_panel()
    curves = all_beaten(frame, cand=by_unit(frame, [0.2] * 4))
    del curves["base"]
    result = run_stage(frame, curves, {"cand": {"inputs": 1, "identifier": 1}},
                       inventory=stage_inventory(base=["u1", "u2", "u4"]))
    record = result.candidates["cand"]
    assert record["gates_pass"]  # no point-estimate gate configured: G1-G5 pass, the sign gates do not
    assert record["skill_gate"]["status"] == "unavailable" and "base" in record["skill_gate"]["reason"]
    assert record["eligibility_gate"]["status"] == "unavailable"
    assert not record["eligible"]
    assert result.status == "stopped_for_owner" and result.selection["reason"] == "no candidate is eligible"
    assert result.null["status"] == "unavailable"


# ------------------------------------------------------------------------------------------- D4 selection


def ranked(name, identifier, inputs, primary, se, eligible=True):
    return {"candidate": name, "identifier": identifier, "inputs": inputs, "eligible": eligible,
            "primary": primary, "se": se, "se_units": "percentage points",
            "month_interval": {"low": None, "high": None, "status": "ok", "reason": None}}


def one_se(min_eligible=1):
    from dskit.pipeline.libs.cdf_metrics import _OneStandardErrorRule

    return _OneStandardErrorRule({"rule": "one_standard_error", "min_eligible": min_eligible})


def test_one_se_rule_takes_fewer_inputs_within_one_se_of_the_best():
    out = one_se().select([ranked("wide", 1, 73, 10.0, 2.0), ranked("lean", 2, 21, 8.5, 0.5),
                           ranked("far", 3, 5, 7.9, 0.1)])
    assert out["status"] == "selected" and out["selected"] == "lean"
    assert out["best"] == "wide" and out["threshold"] == 8.0 and out["se"] == 2.0
    assert out["within_one_se"] == ["wide", "lean"]


def test_one_se_rule_breaks_an_input_tie_by_higher_p_not_by_listing_order():
    out = one_se().select([ranked("first", 1, 21, 8.0, 0.3), ranked("better", 2, 21, 9.0, 2.0)])
    assert out["selected"] == "better"
    tie = one_se().select([ranked("z", 2, 21, 9.0, 1.0), ranked("y", 1, 21, 9.0, 1.0)])
    assert tie["selected"] == "y"


def test_one_se_rule_stops_for_missing_se_none_eligible_and_too_few():
    missing = one_se().select([ranked("a", 1, 21, 9.0, 1.0), ranked("b", 2, 5, 8.5, None)])
    assert missing["status"] == "stopped_for_owner" and "standard error" in missing["reason"]
    assert missing["selected"] is None
    nobody = one_se().select([ranked("a", 1, 21, 9.0, 1.0, eligible=False)])
    assert nobody["status"] == "stopped_for_owner" and nobody["reason"] == "no candidate is eligible"
    few = one_se(min_eligible=3).select([ranked("a", 1, 21, 9.0, 1.0), ranked("b", 2, 5, 8.5, 1.0)])
    assert few["status"] == "stopped_for_owner" and "min_eligible" in few["reason"]
    ineligible_only_lacks_se = one_se().select([ranked("a", 1, 21, 9.0, 1.0), ranked("b", 2, 5, 9.5, None, False)])
    assert ineligible_only_lacks_se["selected"] == "a"


def test_tuning_rule_takes_the_best_eligible_trial_ties_to_the_lower_identifier():
    from dskit.pipeline.libs.cdf_metrics import _HighestPrimaryRule

    rule = _HighestPrimaryRule({"rule": "highest_primary"})
    out = rule.select([ranked("t1", 1, 21, 12.0, None, eligible=False), ranked("t3", 3, 21, 10.0, None),
                       ranked("t2", 2, 21, 10.0, None), ranked("t4", 4, 21, 9.0, None)])
    assert out["status"] == "selected" and out["selected"] == "t2"
    none = rule.select([ranked("t1", 1, 21, 12.0, None, eligible=False)])
    assert none["status"] == "stopped_for_owner"


def test_a_trial_that_misses_a_roster_row_is_failed_never_scored_on_fewer_rows():
    frame = stage_panel()
    base_candidate = by_unit(frame, [0.2] * 4)
    partial = by_unit(frame, [0.15] * 4)
    partial[3] = np.nan
    curves = all_beaten(frame, t1=by_unit(frame, [0.25] * 4), t2=partial)
    roster = ComparisonRoster(FLOORS).freeze(keys_of(frame), {"untuned": keys_of(frame, base_candidate)},
                                             stage_inventory())
    cfg = stage_config(selection={"rule": "highest_primary"})
    result = StageEvaluation(cfg).evaluate(roster, roster.digest, frame, curves,
                                           {"t1": {"inputs": 21, "identifier": 1},
                                            "t2": {"inputs": 21, "identifier": 2}})
    assert result.candidates["t2"]["status"] == "failed"
    assert "roster" in result.candidates["t2"]["reason"]
    assert "t2.P" not in result.metrics.rows
    board = result.leaderboard.set_index("candidate")
    assert board.loc["t2", "selection"] == "failed" and board.loc["t2", "rows_used"] == 0
    assert result.selection["selected"] == "t1"


# ------------------------------------------------------------------------------------------- D5 null count


def null_stage(draws, seed, names=("cand",)):
    frame = stage_panel(months_per_unit=1)  # one month per unit: each unit's sign flips on its own
    curves = all_beaten(frame, **{n: by_unit(frame, [0.2] * 4) for n in names})
    cfg = stage_config(null={"draws": draws, "seed": seed})
    info = {n: {"inputs": 1, "identifier": i} for i, n in enumerate(names)}
    return run_stage(frame, curves, info, cfg)


def test_sign_flip_null_count_matches_the_analytic_value_and_carries_its_disclosure():
    result = null_stage(4000, 11)
    null = result.null
    assert null["observed_pass_count"] == 1
    # Each unit is one month, every reference flips with it: P(at least 3 of 4 units) = 5/16.
    assert null["mean_pass_count"] == pytest.approx(5 / 16, abs=0.03)
    assert null["draws"] == 4000 and null["seed"] == 11
    text = null["disclosure"]
    assert "candidate inventory" in text and "exchangeab" in text and "multiplicity" in text
    assert "selection used" in text


def test_sign_flip_null_is_reproducible_and_shares_signs_across_candidates():
    a, b = null_stage(300, 11, ("one", "two")).null, null_stage(300, 11, ("one", "two")).null
    assert a == b
    assert a["count_frequencies"][1] == 0  # identical candidates pass or fail together in every draw
    assert a["mean_pass_count"] == pytest.approx(2 * 5 / 16, abs=0.15)
    assert null_stage(300, 12, ("one", "two")).null["count_frequencies"] != a["count_frequencies"]


# ------------------------------------------------------------------------------------------- D6 leaderboard


def test_leaderboard_is_deterministic_and_ordered_by_p_then_identifier():
    frame = stage_panel()
    varied = spread_rows(np.random.default_rng(3).uniform(0.1, 0.2, len(frame)))  # row gains vary: SE > 0
    curves = all_beaten(frame, good=by_unit(frame, [0.2] * 4), better=varied, twin=by_unit(frame, [0.2] * 4))
    sparse = by_unit(frame, [0.2] * 4)
    sparse[: int(0.6 * len(frame))] = np.nan
    curves["sparse"] = sparse
    info = {"good": {"inputs": 21, "identifier": 2}, "twin": {"inputs": 21, "identifier": 1},
            "better": {"inputs": 73, "identifier": 3}}
    names = ["good", "twin", "better", "sparse"]
    first = run_stage(frame, curves, info, roster_names=names)
    again = run_stage(frame, curves, info, roster_names=names)
    pd.testing.assert_frame_equal(first.leaderboard, again.leaderboard)
    board = first.leaderboard
    assert board["candidate"].tolist() == ["better", "twin", "good", "sparse"]
    assert board.set_index("candidate").loc["sparse", "selection"] == "coverage_ineligible"
    row = board.set_index("candidate").loc["better"]
    p = entry(first.metrics.table, "P_gain", "better", "neutral")
    assert row["primary"] == p["value"] and row["P_gain@neutral.cluster_se"] == p["cluster_se"]
    assert row["P_gain@neutral.boot_low"] == p["boot_low"]
    assert row["roster_hash"] == first.roster.roster_hash and row["rows_used"] == len(frame)
    assert row["eligibility_gate.units_joint"] == 4 and row["eligibility_gate.units.mkt"] == 4
    assert row["null_mean_pass_count"] == first.null["mean_pass_count"]
    assert first.selection["se"] == entry(first.metrics.table, "P_gain", "better", "neutral")["cluster_se"]
    assert first.selection["best"] == "better"


def test_berkowitz_sparse_deletions_do_not_revisit_whole_sequences(monkeypatch):
    rng = np.random.default_rng(71)
    frame = sequence_frame([rng.uniform(-1.8, 1.8, 500) for _ in range(8)])
    _, scope, estimator, _ = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    original, visited = estimator._tests, []
    def counted(index, segment, count):
        visited.append(len(index))
        return original(index, segment, count)
    monkeypatch.setattr(estimator, "_tests", counted)
    codes = scope.codes()[0]
    groups = [scope.rows[codes == g] for g in range(int(codes.max()+1))]
    values = estimator.deletions(groups)
    assert np.isfinite(values).all()
    assert sum(visited) <= 4*len(frame)


def test_berkowitz_large_downdate_uses_stable_reconstruction():
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest
    rng = np.random.default_rng(431)
    z = np.r_[rng.normal(size=100_000), rng.normal(scale=1e-5, size=100)]
    outcomes = [4*NormalDist().cdf(float(v))-2 for v in z]
    frame = sequence_frame([outcomes])
    _, _, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    expected = BerkowitzTest().evaluate(pit[-100:].tolist())["statistic"]
    assert estimator.delete(np.arange(100_000)) == pytest.approx(expected, rel=1e-9, abs=1e-9)


@pytest.mark.parametrize("deleted", [[0], [11], [2, 3, 4], [0, 1, 8, 9, 10, 11], [2, 5], list(range(12))])
def test_berkowitz_downdate_bridges_runs_and_removes_boundary_pits(deleted):
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator, _Scope
    frame = sequence_frame([[.2, -.7, 4., .6, -.2, -4., .8, -.1, .3, -.6, .1, .5],
                            [.1, .2, -.2, .4, -.5, .6, -.7, .8, -.4, .2, .6, -.1]])
    state, scope, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    kept = _Scope(state, np.setdiff1d(scope.rows, deleted), "all", "all")
    expected = _BerkowitzEstimator(state, kept, pit).value()
    assert estimator.delete(np.asarray(deleted)) == pytest.approx(expected, rel=1e-9, abs=1e-9)


@pytest.mark.parametrize("n, amplitude", [(40002, 1.0000001), (100002, 1.01)])
def test_berkowitz_long_rounding_matches_owner_for_deletion_families(n, amplitude):
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest

    pattern = np.array([amplitude, amplitude, -amplitude, -amplitude])
    outcomes = [4 * NormalDist().cdf(float(z)) - 2 for z in np.resize(pattern, n)]
    frame = sequence_frame([outcomes])
    frame["quote_date"] = [f"d{i:06d}" for i in range(n)]
    _, _, estimator, pit = berkowitz_estimator(frame, uniform_rows(n), uniform_rows(n))
    groups = [np.array([0]), np.array([n-1]), np.arange(17, 19), np.array([2, 17, n-3]),
              np.arange(n//3, n//3 + 1000)]
    for rows, actual in zip(groups, estimator.deletions(groups)):
        kept = np.ones(n, dtype=bool)
        kept[rows] = False
        expected = BerkowitzTest().evaluate(pit[kept].tolist())["statistic"]
        assert actual == pytest.approx(expected, rel=1e-9, abs=1e-9)


@pytest.mark.parametrize("rho", [-0.999, 0.999])
@pytest.mark.parametrize("noise", [0.003, 0.01])
def test_berkowitz_correlated_residuals_match_literal_owner(rho, noise):
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest

    rng = np.random.default_rng(202)
    z = np.empty(5000)
    z[0] = 0.5
    for i in range(1, len(z)):
        z[i] = rho*z[i-1] + noise*rng.normal()
    outcomes = [4*NormalDist().cdf(float(v))-2 for v in z]
    frame = sequence_frame([outcomes])
    _, _, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(z)), uniform_rows(len(z)))
    groups = [np.array([0]), np.array([211]), np.arange(123, 145), np.array([8, 321, 2010])]
    for rows, actual in zip(groups, estimator.deletions(groups)):
        keep = np.ones(len(z), dtype=bool)
        keep[rows] = False
        expected = BerkowitzTest().evaluate(pit[keep].tolist())["statistic"]
        assert actual == pytest.approx(expected, rel=1e-9, abs=1e-9)


@pytest.mark.parametrize("n", [512, 1000, 2000])
def test_berkowitz_iid_sparse_deletions_never_revisit_owner(monkeypatch, n):
    rng = np.random.default_rng(91)
    from statistics import NormalDist
    frame = sequence_frame([[4*NormalDist().cdf(float(z))-2 for z in rng.normal(size=n)] for _ in range(16)])
    _, scope, estimator, _ = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    def fail(*args, **kwargs):
        pytest.fail("ordinary sparse deletion revisited sequence rows")
    monkeypatch.setattr(estimator, "_rebuilt_deletions", fail)
    monkeypatch.setattr(estimator.test, "evaluate", fail)
    groups = [np.array([i]) for i in np.linspace(0, len(frame)-1, 64, dtype=int)]
    assert np.isfinite(estimator.deletions(groups)).all()



def test_berkowitz_jackknife_matches_literal_owner_variance(monkeypatch):
    from statistics import NormalDist
    from dskit.pipeline.libs.cdf_metrics import _Jackknife

    rng = np.random.default_rng(981)
    frame = sequence_frame([[4*NormalDist().cdf(float(z))-2 for z in rng.normal(size=1000)]
                            for _ in range(4)])
    _, scope, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    parts = []
    for codes in scope.codes()[:3]:
        g = int(codes.max()+1)
        values = []
        for i in range(g):
            kept = np.ones(len(frame), dtype=bool)
            kept[scope.rows[codes == i]] = False
            values.append(owner_mean(owner_sequences(frame, pit, kept)))
        values = np.asarray(values)
        parts.append((g-1)/g * np.sum((values-values.mean())**2))
    expected = math.sqrt(parts[0] + parts[1] - parts[2])
    def fail(*args, **kwargs):
        pytest.fail("ordinary jackknife reconstructed rows")
    monkeypatch.setattr(estimator, "_rebuilt_deletions", fail)
    monkeypatch.setattr(estimator.test, "evaluate", fail)
    interval = _Jackknife.interval(estimator, scope, .95)
    assert interval["status"] == "ok"
    assert interval["se"] == pytest.approx(expected, rel=1e-9, abs=1e-9)



def test_berkowitz_owner_uses_standardized_summation(monkeypatch):
    from statistics import NormalDist
    import dskit.pipeline.distribution_scores as scores

    n = 40002
    pattern = np.resize([1.0000001, 1.0000001, -1.0000001, -1.0000001], n)
    pit = [NormalDist().cdf(float(z)) for z in pattern]
    z = [NormalDist().inv_cdf(u) for u in pit]
    x, y = z[:-1], z[1:]
    mx, my = math.fsum(x)/len(x), math.fsum(y)/len(y)
    xx = math.fsum((v-mx)**2 for v in x)
    rho = math.fsum((a-mx)*(b-my) for a, b in zip(x, y))/xx
    intercept = my-rho*mx
    variance = math.fsum((b-intercept-rho*a)**2 for a, b in zip(x, y))/len(y)
    restricted = math.fsum(-.5*(v*v + math.log(2*math.pi)) for v in y)
    likelihood = -.5*len(y)*(math.log(2*math.pi*variance)+1)
    expected = max(0., -2*(restricted-likelihood))
    def left_sum(values, start=0):
        total = start
        for value in values:
            total += value
        return total
    monkeypatch.setattr(scores, "sum", left_sum, raising=False)
    assert scores.BerkowitzTest().evaluate(pit)["statistic"] == expected


def test_berkowitz_shuffled_subset_duplicate_deletions_and_rebuild_match_owner():
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator, _Scope
    rng = np.random.default_rng(591)
    frame = sequence_frame([rng.uniform(-1.8, 1.8, 50) for _ in range(4)]).sample(
        frac=1, random_state=17).reset_index(drop=True)
    state, _, _, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    rows = np.sort(rng.choice(len(frame), 150, replace=False))
    scope = _Scope(state, rows, "all", "all")
    estimator = _BerkowitzEstimator(state, scope, pit)
    groups = [rows[[3, 3, 20, 61]], rows[:3], rows[-4:], np.array([], dtype=int), rows]
    def expected(drop):
        keep = np.zeros(len(frame), dtype=bool)
        keep[np.setdiff1d(rows, drop)] = True
        return owner_mean(owner_sequences(frame, pit, keep))
    np.testing.assert_allclose(estimator.value(), expected([]), rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(estimator.deletions(groups), [expected(g) for g in groups],
                               rtol=1e-9, atol=1e-9, equal_nan=True)
    assert estimator.delete(groups[0]) == pytest.approx(expected(groups[0]), rel=1e-9, abs=1e-9)
    np.testing.assert_allclose(estimator._rebuilt_deletions(groups[:3]), [expected(g) for g in groups[:3]],
                               rtol=1e-9, atol=1e-9, equal_nan=True)



@pytest.mark.parametrize("rho", [-0.999, 0.999])
def test_berkowitz_tiny_ar_residual_matches_owner(rho):
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest
    rng = np.random.default_rng(231)
    z = np.empty(5000)
    z[0] = 0.5
    for i in range(1, len(z)):
        z[i] = rho*z[i-1] + 1e-8*rng.normal()
    frame = sequence_frame([[4*NormalDist().cdf(float(v))-2 for v in z]])
    _, _, estimator, pit = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    for rows in (np.array([0]), np.array([100]), np.arange(50, 60)):
        keep = np.ones(len(frame), dtype=bool)
        keep[rows] = False
        expected = BerkowitzTest().evaluate(pit[keep].tolist())["statistic"]
        assert estimator.delete(rows) == pytest.approx(expected, rel=1e-9, abs=1e-9)



def test_berkowitz_five_pit_deletion_keeps_owner_definedness():
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator
    pit = np.array([.2206592240033331, .217352255189052, .21570956115949452,
                    .21489092051034214, .2144822778459321])
    frame = sequence_frame([[0.0]*len(pit)])
    state, scope, _, _ = berkowitz_estimator(frame, uniform_rows(len(pit)), uniform_rows(len(pit)))
    estimator = _BerkowitzEstimator(state, scope, pit)
    assert math.isnan(estimator.delete(np.array([0])))


@pytest.mark.parametrize("rho", [-.999, .999])
@pytest.mark.parametrize("noise", [0., 1e-10])
def test_berkowitz_nearly_deterministic_shifted_deletion(rho, noise):
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator
    rng = np.random.default_rng(17)
    z = [.55]
    for _ in range(120):
        z.append(.13 + rho*(z[-1]-.13) + noise*rng.normal())
    pit = np.array([NormalDist().cdf(v) for v in z])
    frame = sequence_frame([[0.0]*len(pit)])
    state, scope, _, _ = berkowitz_estimator(frame, uniform_rows(len(pit)), uniform_rows(len(pit)))
    estimator = _BerkowitzEstimator(state, scope, pit)
    expected = BerkowitzTest().evaluate(pit[1:].tolist())["statistic"]
    assert estimator.delete(np.array([0])) == pytest.approx(expected, rel=1e-9, abs=1e-9)



def test_berkowitz_mixed_deletion_falls_back_only_uncertain_sequence(monkeypatch):
    from statistics import NormalDist
    from dskit.pipeline.distribution_scores import BerkowitzTest
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator
    z = [.55]
    for _ in range(120):
        z.append(.13 - .999*(z[-1]-.13))
    rng = np.random.default_rng(101)
    pits = np.array([NormalDist().cdf(v) for v in z] +
                    [NormalDist().cdf(float(v)) for v in rng.normal(size=len(z))])
    frame = sequence_frame([[0.0]*len(z), [0.0]*len(z)])
    state, scope, _, _ = berkowitz_estimator(frame, uniform_rows(len(frame)), uniform_rows(len(frame)))
    estimator = _BerkowitzEstimator(state, scope, pits)
    groups = [np.array([0, len(z)])]
    expected = np.mean([BerkowitzTest().evaluate(pits[1:len(z)].tolist())["statistic"],
                        BerkowitzTest().evaluate(pits[len(z)+1:].tolist())["statistic"]])
    owner = estimator.test.evaluate
    visits = []
    def counted(values):
        visits.append(values)
        return owner(values)
    monkeypatch.setattr(estimator.test, "evaluate", counted)
    assert estimator.deletions(groups)[0] == pytest.approx(expected, rel=1e-9, abs=1e-9)
    assert len(visits) == 1
    assert visits[0] == pits[1:len(z)].tolist()



@pytest.mark.parametrize("n, seed, drops", [
    (240000, 2, [37]),
    (300000, 2, [17, 1001, 20102]), (300000, 4, [17, 1001, 20102]),
    (1000000, 2, [17, 1001, 20102]), (1000000, 4, [17, 1001, 20102]),
])
def test_berkowitz_long_iid_sparse_deletions_do_not_revisit_rows(monkeypatch, n, seed, drops):
    from statistics import NormalDist
    from types import SimpleNamespace
    from dskit.pipeline.distribution_scores import BerkowitzTest
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator
    z = np.random.default_rng(seed).normal(size=n)
    pit = np.array([NormalDist().cdf(float(v)) for v in z])
    rows = np.arange(n)
    state = SimpleNamespace(codes={"sequence": np.zeros(n, dtype=int), "date": rows})
    estimator = _BerkowitzEstimator(state, SimpleNamespace(rows=rows), pit)
    def fail(*args, **kwargs):
        pytest.fail("long ordinary sparse deletion revisited sequence")
    monkeypatch.setattr(estimator.test, "evaluate", fail)
    monkeypatch.setattr(estimator, "_rebuilt_deletions", fail)
    groups = [np.array([i]) for i in drops]
    values = estimator.deletions(groups)
    owner = BerkowitzTest()
    for row, actual in zip(drops, values):
        expected = owner.evaluate(np.delete(pit, row).tolist())["statistic"]
        assert actual == pytest.approx(expected, rel=1e-9, abs=1e-9)



def test_berkowitz_long_uniform_sparse_deletion_never_revisits_owner(monkeypatch):
    from types import SimpleNamespace
    from dskit.pipeline.distribution_scores import BerkowitzTest
    from dskit.pipeline.libs.cdf_metrics import _BerkowitzEstimator
    n = 240000
    pit = np.random.default_rng(2).uniform(size=n)
    rows = np.arange(n)
    state = SimpleNamespace(codes={"sequence": np.zeros(n, dtype=int), "date": rows})
    estimator = _BerkowitzEstimator(state, SimpleNamespace(rows=rows), pit)
    expected = BerkowitzTest().evaluate(np.delete(pit, 37).tolist())["statistic"]
    monkeypatch.setattr(estimator.test, "evaluate",
                        lambda *args: pytest.fail("uniform sparse deletion revisited owner"))
    assert estimator.delete(np.array([37])) == pytest.approx(expected, rel=1e-9, abs=1e-9)
