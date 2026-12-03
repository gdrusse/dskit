"""Independent numerical and temporal contracts for ADR-0189."""

import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dskit.pipeline.libs.predictive_cdf import (
    AdaptiveEmpiricalMLPBlendCDF, CalibratedCurve, ChronologicalCDFStudy,
    CDFHyperparameterStudy,
    CatBoostQuantileCDF,
    ConvexCurve, GridCurve, MixtureCurve,
    HorizonEmpiricalCDF, ScaledEmpiricalCDF, MonotoneCDF, QuantileCDF, MixtureMLPCDF,
    NGBoostCDF, OptionImpliedTransportCDF, PCAAugmentedCDF, QuantileForestCDF, SetMixtureCDF,
    SplineFlowCDF,
    BetaTransformedPoolCDF, DynamicPITRecalibratedCDF, SemiparametricGPDTailCDF,
    TailConstrainedQuantileBlendCDF,
    DecisionWeightedMixtureMLPCDF, DecisionWeightedMonotoneCDF,
)
from dskit.pipeline.libs import predictive_cdf
from dskit.pipeline.libs.torch_ts import SequenceEncoderAdapter


def _decision_context(identity=("SPY", "2020-01-02", "2020-02-21")):
    return {"identity": list(identity), "thresholds": [-1., .5],
            "weights": [.5, .5], "intervals": [[-1., -.5], [.2, .5]],
            "status": "eligible",
            "clock": "after_date_close_indicative_not_executable",
            "provenance_sha256": "a"*64}


def test_decision_context_binds_provenance_identity_and_refuses_executable_clock():
    context = _decision_context()
    inventory = predictive_cdf._decision_threshold_inventory([context])
    np.testing.assert_allclose(inventory[0][0], [-1., .5])
    bad = dict(context, provenance_sha256="bad")
    with pytest.raises(ValueError, match="provenance"):
        predictive_cdf._decision_threshold_inventory([bad])
    bad = dict(context, clock="intraday_executable")
    with pytest.raises(ValueError, match="clock"):
        predictive_cdf._decision_threshold_inventory([bad])


def test_decision_weighted_lightgbm_curve_predicts_directly_at_row_strikes():
    model = DecisionWeightedMonotoneCDF(
        thresholds=[-2., 0., 2.], trees=2, leaves=2, min_child=1, threads=1)

    class LogisticCutoff:
        @staticmethod
        def predict_proba(x):
            p = 1/(1+np.exp(-x[:, -1]))
            return np.column_stack([1-p, p])

    model.model = LogisticCutoff()
    context = [_decision_context()]
    curve = model.curve_decision_context(np.array([[3., 4.]]), context)
    for cutoff in context[0]["thresholds"]:
        assert curve.cdf([[cutoff]])[0, 0] == pytest.approx(
            1/(1+np.exp(-cutoff)), abs=1e-12)


def test_decision_weighted_lightgbm_vector_expansion_equals_the_event_loop():
    rng = np.random.default_rng(4)
    contexts = []
    for i in range(40):
        context = _decision_context(("SPY", f"2020-01-{i+1:02d}", "2020-02-21"))
        if i % 5 == 0:
            context.update(thresholds=[], weights=[], intervals=[],
                           status="no_eligible_condor")
        contexts.append(context)
    x, y = rng.normal(size=(40, 2)), rng.normal(size=40)
    inventory = predictive_cdf._decision_threshold_inventory(contexts)
    model = DecisionWeightedMonotoneCDF(
        thresholds=[-2., 0., 2.], decision_weight=2., trees=5, leaves=3,
        min_child=2, threads=1)
    fast = model._expanded_events(x, y, inventory, model.global_weight/3)
    slow = model._expanded_events_loop(x, y, inventory, model.global_weight/3)
    assert np.array_equal(fast[0], slow[0])
    assert np.array_equal(np.asarray(fast[1], dtype=int), np.asarray(slow[1], dtype=int))
    assert np.array_equal(np.asarray(fast[2], dtype=float), np.asarray(slow[2], dtype=float))
    fitted = model.fit_decision_context(contexts, contexts).fit(x, y, x, y)
    reference = DecisionWeightedMonotoneCDF(
        thresholds=[-2., 0., 2.], decision_weight=2., trees=5, leaves=3,
        min_child=2, threads=1)
    reference._expanded_events = reference._expanded_events_loop
    reference.fit_decision_context(contexts, contexts).fit(x, y, x, y)
    assert (fitted.model.booster_.model_to_string()
            == reference.model.booster_.model_to_string())
    batched = fitted.curve_decision_context(x, contexts)
    for row in (0, 1, 7):
        cutoffs = np.unique(np.r_[fitted.thresholds, inventory[row][0]])
        alone = fitted.model.predict_proba(np.column_stack([
            np.repeat(x[row][None, :], len(cutoffs), axis=0), cutoffs]))[:, 1]
        assert np.array_equal(batched.probabilities[row, 1:len(cutoffs)+1], alone)


def test_decision_weighted_lightgbm_float32_inputs_keep_the_event_loop():
    rng = np.random.default_rng(5)
    contexts = [_decision_context(("SPY", f"2020-01-{i+1:02d}", "2020-02-21"))
                for i in range(40)]
    x, y = rng.normal(size=(40, 2)), rng.normal(size=40)
    y[::4] = 0.1    # sits on a threshold, where float32 and float64 disagree

    def fitted(x, y, loop):
        model = DecisionWeightedMonotoneCDF(
            thresholds=[-1.1, 0., 1.3], decision_weight=2., trees=5, leaves=3,
            min_child=2, threads=1)
        if loop:
            model._expanded_events = model._expanded_events_loop
        return model.fit_decision_context(contexts, contexts).fit(x, y, x, y)

    for xs, ys in ((x.astype(np.float32), y), (x, y.astype(np.float32))):
        assert (fitted(xs, ys, False).model.booster_.model_to_string()
                == fitted(xs, ys, True).model.booster_.model_to_string())


def test_decision_weighted_mlp_requires_context_and_trains_analytic_cdf():
    model = DecisionWeightedMixtureMLPCDF(
        components=1, hidden=[3], epochs=1, batch_size=2, seeds=[3],
        device="cpu", deterministic=True, decision_weight=1.,
        global_cdf_weight=.25)
    x = np.array([[0.], [1.]])
    y = np.array([-.2, .3])
    with pytest.raises(ValueError, match="context"):
        model.fit(x, y, x, y)
    contexts = [_decision_context(("SPY", f"2020-01-0{i+2}", "2020-02-21"))
                for i in range(2)]
    model.fit_decision_context(contexts, contexts).fit(x, y, x, y)
    assert np.isfinite(model.curve(x).cdf([[-1., .5], [-1., .5]])).all()


def test_threshold_audit_scores_fixed_intervals_and_refuses_post_choice_weights():
    CDFThresholdAudit = predictive_cdf.CDFThresholdAudit
    grid = np.linspace(80., 120., 401)
    uniform = np.clip((grid - 80.) / 40., 0., 1.)
    intervals = [(85., 95.), (105., 115.)]
    audit = CDFThresholdAudit(grid, intervals, floor=.1)
    assert np.all(audit.weights > 0)
    assert audit.strike_brier(uniform, 90., 100.) == pytest.approx(.25**2)
    assert audit.expected_spread_loss(uniform, 85., 95., "put") == pytest.approx(2.5)
    assert audit.expected_spread_loss(uniform, 105., 115., "call") == pytest.approx(2.5)
    assert audit.weighted_crps(uniform, 100.) < audit.weighted_crps(np.clip(uniform+.2, 0, 1), 100.)
    with pytest.raises(ValueError, match="grid|interval"):
        CDFThresholdAudit(grid, [(79., 95.)], floor=.1)


def test_gridcurve_atom_is_not_smeared_in_log_price_spread_integral():
    from scipy.integrate import quad

    prices = np.array([9., 10., 11., 11., 16., 17.])
    curve = GridCurve(np.log(prices / 13.)[None, :],
                      [[0., 0., 0., .5, 1., 1.]])
    audit = predictive_cdf.CDFThresholdAudit(
        np.arange(9., 17.5, .5), [(10., 12.), (14., 15.)], floor=.1)
    put = audit.gridcurve_log_spread_loss(curve, 0, 10., 12., "put", 13., 1.)
    call = audit.gridcurve_log_spread_loss(curve, 0, 14., 15., "call", 13., 1.)
    reference_put = quad(lambda x: curve.cdf([np.log(x/13.)])[0, 0],
                         10., 12., points=[11.], epsabs=1e-11)[0]
    reference_call = quad(lambda x: 1.-curve.cdf([np.log(x/13.)])[0, 0],
                          14., 15., epsabs=1e-11)[0]
    assert put == pytest.approx(reference_put, abs=1e-10)
    assert call == pytest.approx(reference_call, abs=1e-10)
    assert put+call < .75
    sampled = curve.cdf(np.log(audit.grid/13.))[0]
    assert audit.expected_spread_loss(sampled, 10., 12., "put") + \
           audit.expected_spread_loss(sampled, 14., 15., "call") > .75


def test_clipped_cdf_grid_preserves_interior_cdf_and_w1_budget():
    grid = predictive_cdf.DiscreteCDFGrid([0., 1., 2.], [.2, .8, .9])
    np.testing.assert_allclose(grid.masses, [.2, .6, .2])
    np.testing.assert_allclose(np.cumsum(grid.masses), [.2, .8, 1.])
    centered = predictive_cdf.DiscreteCDFGrid([0., 1., 2.], [0., 1., 1.])
    loss = np.array([1., 0., 1.])
    assert centered.worst_expected_loss(loss, radius=0., spot=1.) == pytest.approx(0.)
    assert centered.worst_expected_loss(loss, radius=.5, spot=1.) == pytest.approx(.5)
    assert centered.worst_expected_loss(loss, radius=1., spot=1.) == pytest.approx(1.)
    with pytest.raises(ValueError, match="CDF"):
        predictive_cdf.DiscreteCDFGrid([0., 1., 2.], [.2, .1, .9])


def test_w1_candidate_selection_uses_one_ball_and_no_trade():
    grid = predictive_cdf.DiscreteCDFGrid([0., 1., 2.], [0., 1., 1.])
    candidates = [
        {"id": "fragile", "net_credit": .4, "loss": [1., 0., 1.]},
        {"id": "stable", "net_credit": .2, "loss": [0., 0., 0.]},
    ]
    assert grid.choose(candidates, radius=0., spot=1.)["id"] == "fragile"
    assert grid.choose(candidates, radius=.5, spot=1.)["id"] == "stable"
    assert grid.choose(candidates[:1], radius=.5, spot=1.)["id"] is None
    assert grid.choose([{"id": "tie", "net_credit": 0., "loss": [0., 0., 0.]}],
                       radius=0., spot=1.)["id"] is None


def test_frozen_curve_archive_restores_exact_grid_rows(tmp_path):
    source = GridCurve(np.array([[0., 1.], [1., 2.]]),
                       np.array([[0., 1.], [0., 1.]]))
    path = tmp_path/"curves.npz"
    np.savez_compressed(path, row_index=np.array([0, 1]), **source._arrays())
    with np.load(path, allow_pickle=False) as archive:
        restored = CDFHyperparameterStudy.restore_curve(archive, [1])
    assert restored.cdf([1.25])[0, 0] == pytest.approx(.25)


class _StaticGridEstimator:
    def __init__(self, shift):
        self.shift = shift

    def _validate_x(self, x):
        assert np.asarray(x).ndim == 2

    def fit(self, x, y, cal_x, cal_y):
        return self

    def curve(self, x):
        values = np.tile(np.linspace(-2, 2, 21) + self.shift, (len(x), 1))
        return GridCurve(values, np.linspace(0, 1, 21))


def _dynamic(**changes):
    params = dict(
        endpoint_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        endpoint_params={'horizon_index': 0, 'reference_index': 1, 'knots': 41},
        knots=41, map_knots=11, half_life_days=30, lookback_days=365,
        prior_strength=5, minimum_rows=4)
    model = DynamicPITRecalibratedCDF(**{**params, **changes})
    model.endpoint = _StaticGridEstimator(0)
    return model


def test_dynamic_pit_recalibration_is_delayed_same_date_and_future_invariant():
    x = np.ones((8, 2))
    fit_y = np.linspace(-1.5, 1.5, len(x))
    cal_x, cal_y = x[:4], np.array([-1.5, -1., -.5, 0.])
    context = pd.DataFrame({
        'date': ['2019-12-01', '2019-12-02', '2019-12-03', '2019-12-04'],
        'end': ['2019-12-05'] * 4})
    dates = np.array(['2020-01-02', '2020-01-02', '2020-02-10', '2020-03-20'])
    ends = np.array(['2020-01-31', '2020-01-31', '2020-03-01', '2020-04-15'])
    outcomes = np.array([1.5, 1.0, -1.5, 99.])

    first = _dynamic().fit(x, fit_y, cal_x, cal_y)
    first.fit_context(context, date_field='date', end_field='end')
    curve = first.curve_context(x[:4], dates, ends, outcomes)
    state = first._research_state()
    assert state['admitted_rows_by_date'] == [4, 6, 7]
    np.testing.assert_array_equal(curve.values[0], curve.values[1])

    changed = _dynamic().fit(x, fit_y, cal_x, cal_y)
    changed.fit_context(context, date_field='date', end_field='end')
    altered = outcomes.copy(); altered[-1] = -99.
    other = changed.curve_context(x[:4], dates, ends, altered)
    np.testing.assert_array_equal(curve.values, other.values)
    assert (np.diff(curve.values, axis=1) >= 0).all()


def test_dynamic_pit_prior_excludes_immature_calibration_outcomes():
    x = np.ones((8, 2)); fit_y = np.linspace(-1.5, 1.5, len(x))
    context = pd.DataFrame({'date': ['2019-12-01'] * 4,
                            'end': ['2019-12-15', '2019-12-15',
                                    '2020-03-01', '2020-03-01']})
    curves = []
    for future in ([1.5, 1.5], [-1.5, -1.5]):
        model = _dynamic(minimum_rows=2, prior_strength=10).fit(
            x, fit_y, x[:4], np.r_[-1.5, -1.5, future])
        model.fit_context(context, date_field='date', end_field='end')
        curves.append(model.curve_context(
            x[:1], ['2020-01-02'], ['2020-02-01'], [0.]).values)
    np.testing.assert_array_equal(*curves)


def test_dynamic_pit_recency_weighting_and_sparse_global_fallback():
    old = pd.DataFrame({'date': ['2018-01-01'] * 4 + ['2019-12-20'] * 4,
                        'end': ['2018-02-01'] * 4 + ['2019-12-25'] * 4})
    x = np.ones((10, 2)); y = np.linspace(-1.5, 1.5, 10)
    cal_y = np.r_[np.full(4, -1.5), np.full(4, 1.5)]
    short = _dynamic(half_life_days=5, minimum_rows=20).fit(x, y, x[:8], cal_y)
    short.fit_context(old, date_field='date', end_field='end')
    fallback = short.curve_context(x[:1], ['2020-01-02'], ['2020-02-01'], [0.])
    np.testing.assert_allclose(fallback.values, short.curve(x[:1]).values)
    weighted = _dynamic(half_life_days=5, minimum_rows=4, prior_strength=0).fit(
        x, y, x[:8], cal_y)
    weighted.fit_context(old, date_field='date', end_field='end')
    recent = weighted.curve_context(x[:1], ['2020-01-02'], ['2020-02-01'], [0.])
    assert recent.quantile([.5])[0, 0] > fallback.quantile([.5])[0, 0]


def test_beta_transformed_pool_is_finite_monotone_and_has_exact_identity():
    params = dict(
        left_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        left_params={'horizon_index': 0, 'reference_index': 1, 'knots': 41},
        right_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        right_params={'horizon_index': 0, 'reference_index': 1, 'knots': 41},
        index_indices=[2, 3], cell_indices=[0, 2, 3], knots=41,
        weights=[0, .5, 1], alphas=[.75, 1, 1.25], betas=[.75, 1, 1.25],
        tail_probability=.1, crps_weight=1, tail_weight=1)
    x = np.array([[5, 1, 1, 0], [5, 1, 0, 1]] * 12, dtype=float)
    y = np.tile(np.linspace(-1.5, 1.5, 12), 2)
    identity = BetaTransformedPoolCDF(**{**params, 'weights': [0], 'alphas': [1], 'betas': [1]})
    identity.left = _StaticGridEstimator(0); identity.right = _StaticGridEstimator(1)
    identity.fit(x, y, x, y)
    expected = identity.left.curve(x).cdf(np.linspace(-3, 3, 51))
    np.testing.assert_allclose(identity.curve(x).cdf(np.linspace(-3, 3, 51)), expected)
    model = BetaTransformedPoolCDF(**params)
    model.left = _StaticGridEstimator(0); model.right = _StaticGridEstimator(1)
    model.fit(x, y, x, y)
    curve = model.curve(x)
    assert np.isfinite(curve.quantile([.001, .05, .5, .95, .999])).all()
    assert (np.diff(curve.cdf(np.linspace(-5, 5, 101)), axis=1) >= -1e-12).all()
    assert model._research_state()['grid_candidates'] == 27


def test_semiparametric_gpd_tails_preserve_center_and_pool_sparse_groups():
    params = dict(
        endpoint_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        endpoint_params={'horizon_index': 0, 'reference_index': 1, 'knots': 101},
        index_indices=[2, 3], knots=101, splice_probabilities=[.1, .9],
        minimum_exceedances=6, prior_strength=10, shape_bounds=[-.4, .8],
        probability_floor=.0001)
    x = np.array([[5, 1, 1, 0]] * 80 + [[5, 1, 0, 1]] * 4, dtype=float)
    y = np.r_[np.linspace(-4, 4, 80), [-1, -.5, .5, 1]]
    model = SemiparametricGPDTailCDF(**params)
    model.endpoint = _StaticGridEstimator(0)
    model.fit(x, y, x[:20], y[:20])
    curve, base = model.curve(x[:2]), model.endpoint.curve(x[:2])
    np.testing.assert_allclose(curve.quantile([.1, .25, .5, .75, .9]),
                               base.quantile([.1, .25, .5, .75, .9]), atol=1e-10)
    assert np.isfinite(curve.values).all() and (np.diff(curve.values, axis=1) >= 0).all()
    state = model._research_state()
    assert state['groups'][1]['fallback'] == 'global'
    assert all(-.4 <= v['left_shape'] <= .8 and -.4 <= v['right_shape'] <= .8
               for v in state['groups'])


def test_semiparametric_gpd_anchor_batches_are_bounded_and_exact():
    class TrackingGrid(_StaticGridEstimator):
        def __init__(self, shift):
            super().__init__(shift)
            self.maximum_batch = 0

        def curve(self, x):
            self.maximum_batch = max(self.maximum_batch, len(x))
            return super().curve(x)

    params = dict(
        endpoint_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        endpoint_params={'horizon_index': 0, 'reference_index': 1, 'knots': 101},
        index_indices=[2, 3], knots=101, splice_probabilities=[.1, .9],
        minimum_exceedances=6, prior_strength=10, shape_bounds=[-.4, .8],
        probability_floor=.0001)
    x = np.array([[5, 1, 1, 0]] * 80 + [[5, 1, 0, 1]] * 20, dtype=float)
    y = np.linspace(-4, 4, len(x))
    bounded = SemiparametricGPDTailCDF(**params, anchor_batch_size=7)
    bounded.endpoint = TrackingGrid(0)
    bounded.fit(x, y, x[:20], y[:20])
    unbatched = SemiparametricGPDTailCDF(**params, anchor_batch_size=1000)
    unbatched.endpoint = TrackingGrid(0)
    unbatched.fit(x, y, x[:20], y[:20])
    assert bounded.endpoint.maximum_batch == 7
    np.testing.assert_equal(bounded.global_tails, unbatched.global_tails)
    np.testing.assert_equal(bounded.group_tails, unbatched.group_tails)
    np.testing.assert_array_equal(bounded.curve(x[:5]).values,
                                  unbatched.curve(x[:5]).values)


def test_scores_include_proper_quantile_tail_metrics_and_declared_hits():
    curve = GridCurve([[-2., 0., 2.]], [[0., .5, 1.]])
    scores, _ = ChronologicalCDFStudy.scores(
        curve, np.array([.25]), 401, [[-2, -1], [1, 2]], 201,
        tail_probabilities=[.01, .025, .05, .1, .9, .95, .975, .99])
    assert scores['lower_tail_quantile_score'][0] >= 0
    assert scores['upper_tail_quantile_score'][0] >= 0
    assert {'below_01', 'below_025', 'below_05', 'below_10',
            'above_90', 'above_95', 'above_975', 'above_99'}.issubset(scores)


def _tail_blend(**changes):
    params = dict(
        incumbent_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        incumbent_params={'horizon_index': 0, 'reference_index': 3, 'knots': 21},
        option_class='dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
        option_params={'horizon_index': 0, 'reference_index': 4, 'knots': 21},
        index_indices=[1, 2], cell_indices=[5, 1, 2], knots=21,
        left_weights=[0, .5, 1], center_weights=[0, .5, 1],
        right_weights=[0, .5, 1], tolerance=1e-12)
    model = TailConstrainedQuantileBlendCDF(**{**params, **changes})
    model.incumbent = _StaticGridEstimator(0)
    model.option = _StaticGridEstimator(1)
    return model


def test_tail_constrained_quantile_blend_is_monotone_and_endpoint_exact():
    p = np.linspace(0, 1, 21)
    incumbent = np.tile(np.linspace(-2, 2, 21), (2, 1))
    option = np.tile(np.linspace(-1, 3, 21), (2, 1))
    np.testing.assert_array_equal(
        TailConstrainedQuantileBlendCDF._blend(incumbent, option, p, [0, 0, 0]),
        incumbent)
    np.testing.assert_array_equal(
        TailConstrainedQuantileBlendCDF._blend(incumbent, option, p, [1, 1, 1]),
        option)
    varied = TailConstrainedQuantileBlendCDF._blend(
        incumbent, option[:, ::-1], p, [0, 1, 0])
    assert (np.diff(varied, axis=1) >= 0).all()
    assert not np.allclose(varied[:, 1], varied[:, 10])
    strict = ConvexCurve(MixtureCurve([[1]], [[0]], [[1]]),
                         MixtureCurve([[1]], [[1]], [[1]]), .25)
    discretized = TailConstrainedQuantileBlendCDF._endpoint_quantiles(strict, p)
    assert discretized.shape == (1, 21)
    assert np.isfinite(discretized).all() and (np.diff(discretized) >= 0).all()


def test_tail_constrained_blend_uses_calibration_labels_cells_and_tail_guards():
    x = np.array([[5, 1, 0, 1, 1, 5], [5, 0, 1, 1, 1, 5]] * 10, dtype=float)
    cal_x = np.array([[5, 1, 0, 1, 1, 5], [5, 1, 0, 1, 1, 5],
                      [5, 1, 0, 1, 1, 7], [5, 0, 1, 1, 1, 5],
                      [5, 0, 1, 1, 1, 7], [5, 0, 1, 1, 1, 9]], dtype=float)
    positive = _tail_blend().fit(x, np.zeros(len(x)), cal_x, np.full(len(cal_x), 1.5))
    negative = _tail_blend().fit(x, np.zeros(len(x)), cal_x, np.full(len(cal_x), -1.5))
    assert not np.array_equal(positive.weights_by_index, negative.weights_by_index)
    np.testing.assert_allclose(positive.calibration_row_weights_by_index[0], [1/4, 1/4, 1/2])
    for row in positive.calibration_diagnostics + negative.calibration_diagnostics:
        assert np.less_equal(row['selected_tail_deviation'],
                             np.asarray(row['incumbent_tail_deviation']) + 1e-12).all()
    assert (np.diff(positive.curve(cal_x).quantile(np.linspace(0, 1, 21)), axis=1) >= 0).all()


@pytest.mark.parametrize('bad', [
    np.array([[5, 0, 0, 1, 1, 5.]]),
    np.array([[5, 1, 1, 1, 1, 5.]]),
    np.array([[5, .5, .5, 1, 1, 5.]]),
])
def test_tail_constrained_blend_refuses_non_one_hot_index_rows(bad):
    with pytest.raises(ValueError, match='one-hot'):
        _tail_blend()._validate_x(bad)


def test_tail_constrained_blend_requires_zero_and_excludes_actual_dte():
    with pytest.raises(ValueError, match='include zero'):
        _tail_blend(left_weights=[.25, .5])
    with pytest.raises(ValueError, match='excluded'):
        _tail_blend(option_params={'horizon_index': 0, 'reference_index': 5, 'knots': 21})


def test_option_implied_transport_uses_proxy_and_falls_back_on_ineligible_rows():
    x = np.array([
        [-2., -1., 0., 1., 2., 1., 5., 1., 0.],
        [99., 99., 99., 99., 99., 0., 5., 1., 0.],
    ])
    y = np.linspace(-2, 2, 20)
    fit_x = np.tile(x[:1], (20, 1))
    fit_x[:, 6] = np.tile([5., 10.], 10)
    model = OptionImpliedTransportCDF(
        proxy_indices=[0, 1, 2, 3, 4], probabilities=[.05, .25, .5, .75, .95],
        eligible_index=5, condition_indices=[6, 7, 8], reference_index=6,
        knots=21, tail_width=3., transport_knots=9,
    ).fit(fit_x, y, fit_x, y)
    curve = model.curve(x)
    np.testing.assert_allclose(curve.quantile([.25, .5, .75])[0], [-1., 0., 1.], atol=.35)
    assert np.isfinite(curve.quantile([.01, .99])).all()
    assert np.all(np.diff(curve.cdf(np.linspace(-6, 6, 101)), axis=1) >= -1e-12)
    assert curve._arrays()['active'].ravel().tolist() == [1, 0]


def test_option_implied_transport_scales_empirical_tail_probability_mass():
    probability = np.linspace(.005, .995, 199)
    y = np.sign(probability-.5)*np.abs(2*probability-1)**2*8
    fit_x = np.tile(np.array([[-2., -1., 0., 1., 2., 1., 5., 1., 0.]]), (len(y), 1))
    model = OptionImpliedTransportCDF(
        proxy_indices=[0, 1, 2, 3, 4], probabilities=[.05, .25, .5, .75, .95],
        eligible_index=5, condition_indices=[6, 7, 8], reference_index=6,
        knots=201, tail_width=3., transport_knots=0,
    ).fit(fit_x, y, fit_x[:20], y[:20])
    row = fit_x[:1]
    empirical = model.fallback.curve(row)
    proxy = model._proxy(row)
    left_anchor, right_anchor = proxy.quantile([.05, .95])[0]
    left_mass = empirical.cdf([[left_anchor]])[0, 0]
    right_mass = 1.-empirical.cdf([[right_anchor]])[0, 0]
    expected = np.r_[
        empirical.quantile([.025*left_mass/.05])[0, 0],
        empirical.quantile([1.-.025*right_mass/.05])[0, 0],
    ]
    curve = model.curve(row)
    np.testing.assert_allclose(curve.quantile([.025, .975])[0], expected)
    np.testing.assert_allclose(curve.quantile([.05, .95])[0],
                               [left_anchor, right_anchor])
    assert np.all(np.diff(curve.quantile(np.linspace(0, 1, 201))[0]) >= 0)


def test_option_transport_partially_pools_index_horizon_maps_and_falls_back_global():
    base = np.array([-2., -1., 0., 1., 2., 1., 5., 1., 0.])
    x = np.column_stack([np.tile(base, (40, 1)), np.r_[np.zeros(20), np.ones(20)]])
    x[20:, 6:9] = [5., 0., 1.]
    y = np.r_[np.linspace(-1.8, -.2, 20), np.linspace(.2, 1.8, 20)]
    common = dict(
        proxy_indices=[0, 1, 2, 3, 4], probabilities=[.05, .25, .5, .75, .95],
        eligible_index=5, condition_indices=[6, 7, 8], reference_index=6,
        knots=21, tail_width=3., transport_knots=9,
        transport_condition_indices=[9])
    separate = OptionImpliedTransportCDF(
        **common, transport_prior_strength=0).fit(x, y, x[:8], y[:8])
    pooled = OptionImpliedTransportCDF(
        **common, transport_prior_strength=1000).fit(x, y, x[:8], y[:8])
    global_model = OptionImpliedTransportCDF(
        **{k: v for k, v in common.items() if k != 'transport_condition_indices'}
    ).fit(x, y, x[:8], y[:8])
    assert len(separate.group_transports) == 2
    keys = sorted(separate.group_transports)
    assert not np.allclose(separate.group_transports[keys[0]],
                           separate.group_transports[keys[1]])
    for key in keys:
        assert np.linalg.norm(pooled.group_transports[key]-pooled.transport_x) < np.linalg.norm(
            separate.group_transports[key]-separate.transport_x)
    unseen = x[:1].copy()
    unseen[:, 9] = 2
    query = [.05, .5, .95]
    np.testing.assert_allclose(separate.curve(unseen).quantile(query),
                               global_model.curve(unseen).quantile(query), rtol=0, atol=0)
    mixed = separate.curve(x[[0, 20]]).quantile(query)
    singles = np.vstack([separate.curve(x[[row]]).quantile(query) for row in (0, 20)])
    np.testing.assert_allclose(mixed, singles, rtol=0, atol=0)
    center_only = OptionImpliedTransportCDF(
        **common, transport_prior_strength=0, transport_local_bounds=[.05, .95]
    ).fit(x, y, x[:8], y[:8])
    central = center_only.curve(x[:1]).quantile(query)
    global_curve = global_model.curve(x[:1]).quantile(query)
    np.testing.assert_allclose(central[:, [0, 2]], global_curve[:, [0, 2]], rtol=0, atol=1e-12)
    assert not np.allclose(central[:, 1], global_curve[:, 1])
    assert (np.diff(center_only.curve(x[:1]).quantile(np.linspace(0, 1, 101))) >= 0).all()


def test_option_transport_conditioning_contract_refuses_invalid_settings():
    common = dict(
        proxy_indices=[0, 1], probabilities=[.25, .75], eligible_index=2,
        condition_indices=[3], reference_index=4, knots=21)
    with pytest.raises(ValueError, match='transport'):
        OptionImpliedTransportCDF(**common, transport_prior_strength=10)
    with pytest.raises(ValueError, match='transport'):
        OptionImpliedTransportCDF(
            **common, transport_condition_indices=[3, 3], transport_prior_strength=10)
    for bounds in ([.95, .05], [0, .95], [.05, 1], [.05], [False, .95]):
        with pytest.raises(ValueError, match='transport'):
            OptionImpliedTransportCDF(
                **common, transport_condition_indices=[3], transport_local_bounds=bounds)


def test_pca_augmentation_fits_components_on_training_rows_only():
    rng = np.random.default_rng(82)
    x = rng.normal(size=(40, 4)); y = x[:, 0]+rng.normal(size=40)
    model = PCAAugmentedCDF(
        estimator_class='dskit.pipeline.libs.predictive_cdf:QuantileCDF',
        estimator_params={'probabilities': [.1, .5, .9], 'trees': 5, 'leaves': 3,
                          'min_child': 2, 'threads': 1, 'tail_width': 2.},
        pca_indices=[0, 1, 2], components=2,
    ).fit(x, y, x[:8]+1000, y[:8])
    np.testing.assert_allclose(model.scaler.mean_, x[:, :3].mean(axis=0))
    assert model.pca.components_.shape == (2, 3)
    assert np.isfinite(model.curve(x[:3]).quantile([.1, .5, .9])).all()


def test_set_mixture_is_permutation_invariant_and_mask_safe():
    rng = np.random.default_rng(42)
    # Three contracts x (moneyness, IV, spread), then three masks and two context fields.
    contracts = rng.normal(size=(32, 3, 3))
    masks = np.ones((32, 3))
    context = rng.normal(size=(32, 2))
    x = np.column_stack([contracts.reshape(32, -1), masks, context])
    x[0, 9:12] = 0
    y = rng.normal(size=32)
    common = dict(nodes=3, node_features=3, tensor_indices=list(range(9)),
                  mask_indices=[9, 10, 11], context_indices=[12, 13],
                  components=2, hidden=8, epochs=2, batch_size=16,
                  seeds=[7], device='cpu', deterministic=True)
    model = SetMixtureCDF(pooling='deepsets', **common).fit(x, y, x[:8], y[:8])
    order = [2, 0, 1]
    permuted = x.copy()
    permuted[:, :9] = contracts[:, order].reshape(32, -1)
    permuted[:, 9:12] = x[:, 9:12][:, order]
    np.testing.assert_allclose(model.curve(x[:6]).cdf([-.5, 0., .5]),
                               model.curve(permuted[:6]).cdf([-.5, 0., .5]), atol=1e-7)
    padded = x.copy()
    padded[:, 6:9] = 1e6
    padded[:, 11] = 0
    baseline = x.copy()
    baseline[:, 11] = 0
    np.testing.assert_allclose(model.curve(padded[:6]).cdf(0),
                               model.curve(baseline[:6]).cdf(0), atol=1e-7)
    assert np.isfinite(model.curve(x[:1]).cdf(0)).all()


def test_spline_flow_returns_ordered_finite_distribution():
    pytest.importorskip('nflows')
    rng = np.random.default_rng(9)
    x = rng.normal(size=(48, 3)); y = .4*x[:, 0] + rng.normal(size=48)
    model = SplineFlowCDF(hidden=8, bins=4, epochs=2, batch_size=16,
                          probabilities=[.01, .1, .5, .9, .99], seed=3,
                          device='cpu', deterministic=True).fit(x, y, x[:8], y[:8])
    curve = model.curve(x[:5])
    q = curve.quantile([.05, .5, .95])
    assert np.isfinite(q).all() and (np.diff(q, axis=1) >= 0).all()


def test_catboost_native_multiquantile_returns_ordered_curve():
    pytest.importorskip('catboost')
    rng = np.random.default_rng(10)
    x = rng.normal(size=(60, 3)); y = x[:, 0] + rng.normal(size=60)
    model = CatBoostQuantileCDF(probabilities=[.05, .5, .95], iterations=8,
                                depth=3, threads=1, task_type='CPU').fit(
                                    x, y, x[:8], y[:8])
    q = model.curve(x[:4]).quantile([.05, .5, .95])
    assert np.isfinite(q).all() and (np.diff(q, axis=1) >= 0).all()


def test_mixture_cdf_hand_values_and_extremes():
    curve = MixtureCurve([[0.25, 0.75]], [[0., 0.]], [[1., 2.]])
    actual = curve.cdf(np.array([[-np.inf, 0., np.inf]]))
    np.testing.assert_allclose(actual, [[0., 0.5, 1.]])


def test_scalar_queries_and_normalized_near_unit_weights():
    curve = MixtureCurve([[1.000009]], [[0]], [[1]])
    np.testing.assert_allclose(curve.cdf(np.inf), [[1.]])
    np.testing.assert_allclose(curve.cdf(0), [[.5]])
    np.testing.assert_allclose(curve.quantile(.5), [[0]])
    grid = GridCurve([[0, 1]], [0, 1])
    np.testing.assert_allclose(grid.cdf(.5), [[.5]])
    np.testing.assert_allclose(grid.quantile(.5), [[.5]])


def test_saved_curve_arrays_preserve_calibration_and_exact_parameters(tmp_path):
    base = MixtureCurve([[.2, .8]], [[-1, 1]], [[.5, 1.]])
    curve = CalibratedCurve(base, [.1, .2, .5, .8], 5)
    path = tmp_path/'curve.npz'
    np.savez_compressed(path, **curve._arrays())
    with np.load(path, allow_pickle=False) as a:
        restored = MixtureCurve(a['weights'], a['means'], a['scales'])
        expected = np.interp(restored.cdf([-3, 0, 2]), a['calibration_x'][0], a['calibration_p'][0])
        np.testing.assert_allclose(curve.cdf([-3, 0, 2]), expected, rtol=0, atol=0)
    np.testing.assert_allclose(GridCurve([[0, 1]], [0, 1])._arrays()['values'], [[0, 1]])


def test_convex_curve_accepts_bounded_row_weights_and_persists_them():
    left = GridCurve([[0, 1], [0, 1]], [0, 1])
    right = GridCurve([[1, 2], [1, 2]], [0, 1])
    curve = ConvexCurve(left, right, [0., 1.])
    np.testing.assert_allclose(curve.cdf([[.5], [1.5]]), [[.5], [.5]])
    np.testing.assert_allclose(curve.quantile([.25, .75]), [[.25, .75], [1.25, 1.75]])
    np.testing.assert_array_equal(curve._arrays()['weight'], [[0.], [1.]])
    with pytest.raises(ValueError, match='weight'):
        ConvexCurve(left, right, [0., 1., .5])
    with pytest.raises(ValueError, match='weight'):
        ConvexCurve(left, right, [0., 1.1])


def test_left_cdf_score_matches_independent_scipy_and_has_finite_gradient():
    import torch
    from scipy.special import ndtr

    model = MixtureMLPCDF(
        components=2, hidden=3, epochs=1, seeds=[3], device='cpu',
        left_cdf_weight=.5, left_cdf_bounds=[-2., 0.], left_cdf_points=5)
    logw = torch.tensor(np.log([[.25, .75], [.6, .4]]), dtype=torch.float64,
                        requires_grad=True)
    mu = torch.tensor([[-.5, .7], [-1., .2]], dtype=torch.float64, requires_grad=True)
    sigma = torch.tensor([[.8, 1.2], [.5, 2.]], dtype=torch.float64, requires_grad=True)
    y = torch.tensor([[-1.25], [.4]], dtype=torch.float64)
    actual = model._left_cdf_score(y, logw, mu, sigma)
    grid = np.linspace(-2., 0., 5)
    predicted = np.exp(logw.detach().numpy())[:, :, None] * ndtr(
        (grid[None, None, :]-mu.detach().numpy()[:, :, None])
        / sigma.detach().numpy()[:, :, None])
    expected = np.mean((predicted.sum(1)-(y.detach().numpy() <= grid))**2)
    assert actual.item() == pytest.approx(expected, abs=1e-12)
    actual.backward()
    assert all(torch.isfinite(value.grad).all() for value in (logw, mu, sigma))


@pytest.mark.parametrize('settings', [
    {'left_cdf_weight': -1}, {'left_cdf_weight': np.inf},
    {'left_cdf_bounds': [0, -1]}, {'left_cdf_bounds': [-2, np.inf]},
    {'left_cdf_bounds': [-1, 1]},
    {'left_cdf_points': 1}, {'left_cdf_points': True},
])
def test_invalid_left_cdf_training_parameters_refuse(settings):
    with pytest.raises(ValueError, match='left'):
        MixtureMLPCDF(device='cpu', **settings)


def test_zero_left_cdf_weight_preserves_legacy_training_path():
    rng = np.random.default_rng(12)
    x, y = rng.normal(size=(32, 3)), rng.normal(size=32)
    common = dict(components=1, hidden=[4], epochs=2, batch_size=16,
                  seeds=[7], device='cpu', deterministic=True)
    legacy = MixtureMLPCDF(**common).fit(x, y, x[:8], y[:8])
    explicit = MixtureMLPCDF(
        **common, left_cdf_weight=0, left_cdf_bounds=[-3, 0], left_cdf_points=9,
    ).fit(x, y, x[:8], y[:8])
    np.testing.assert_allclose(
        legacy.curve(x[:5]).quantile([.1, .5, .9]),
        explicit.curve(x[:5]).quantile([.1, .5, .9]), rtol=0, atol=0)
    assert legacy._equivalence_state() == explicit._equivalence_state()


def test_mlp_feature_selection_preserves_raw_head_routing_and_fitted_identity():
    rng = np.random.default_rng(26)
    x = np.column_stack([rng.normal(size=32), rng.normal(size=32),
                         np.tile([[1., 0.], [0., 1.]], (16, 1)),
                         rng.normal(size=32)])
    y = rng.normal(size=32)
    common = dict(components=1, hidden=[4], epochs=1, seeds=[3],
                  device='cpu', deterministic=True, head_features=[2, 3])
    model = MixtureMLPCDF(**common, feature_indices=[0, 2, 3]).fit(
        x, y, x[:8], y[:8])
    changed = x[:4].copy()
    changed[:, [1, 4]] = 1000.
    np.testing.assert_array_equal(model.curve(x[:4]).cdf([0., 1.]),
                                  model.curve(changed).cdf([0., 1.]))
    assert model._heads(x[:4]).tolist() == [0, 1, 0, 1]
    other = MixtureMLPCDF(**common, feature_indices=[0, 1, 2, 3]).fit(
        x, y, x[:8], y[:8])
    assert model._equivalence_state() != other._equivalence_state()
    with pytest.raises(ValueError, match='feature indices'):
        MixtureMLPCDF(**common, feature_indices=[0, 0])


def test_adaptive_blend_uses_calibration_labels_and_bounds_row_weights():
    rng = np.random.default_rng(4)
    conditions = np.array([[5, 1, 0], [5, 0, 1], [10, 1, 0], [10, 0, 1]])
    x = np.column_stack([
        np.tile(conditions, (12, 1)), np.ones(48), rng.normal(size=48),
        np.tile(conditions[:, 0], 12)])
    y = .15*x[:, 4]+rng.normal(scale=.6, size=48)
    cal_x = np.column_stack([
        np.tile(conditions, (4, 1)), np.ones(16), np.linspace(-2, 2, 16),
        np.tile(conditions[:, 0], 4)])
    common = dict(
        lower_weight=0., upper_weight=.35, condition_indices=[0, 1, 2],
        cell_indices=[5, 1, 2],
        reference_index=3, knots=21, gate_indices=[0, 1, 2, 3, 4],
        grid_bounds=[-3, 3], grid_points=31, l2=.01, max_iter=100, tolerance=1e-9,
        mlp={'components': 1, 'hidden': [4], 'epochs': 2, 'batch_size': 16,
             'seeds': [3], 'device': 'cpu', 'deterministic': True,
             'feature_indices': [0, 1, 2, 3, 4]})
    low = AdaptiveEmpiricalMLPBlendCDF(**common).fit(
        x, y, cal_x, np.full(len(cal_x), -2.))
    high = AdaptiveEmpiricalMLPBlendCDF(**common).fit(
        x, y, cal_x, np.full(len(cal_x), 2.))
    low_weights = np.asarray(low.curve(cal_x).weight).ravel()
    high_weights = np.asarray(high.curve(cal_x).weight).ravel()
    assert (low_weights >= 0).all() and (low_weights <= .35).all()
    assert (high_weights >= 0).all() and (high_weights <= .35).all()
    assert not np.allclose(low_weights, high_weights)
    assert low._equivalence_state() == high._equivalence_state()


def test_adaptive_reporting_cells_use_actual_metadata_only_for_calibration_weights():
    rng = np.random.default_rng(19)
    conditions = np.tile([[5., 1., 0.], [5., 0., 1.],
                          [10., 1., 0.], [10., 0., 1.]], (8, 1))
    x = np.column_stack([conditions, np.ones(len(conditions)),
                         rng.normal(size=len(conditions)), conditions[:, 0]])
    y = rng.normal(size=len(x))
    cal_x = np.array([[5., 1., 0., 1., -1., 5.],
                      [5., 1., 0., 1., 0., 5.],
                      [5., 1., 0., 1., 1., 7.],
                      [5., 1., 0., 1., 2., 9.]])
    model = AdaptiveEmpiricalMLPBlendCDF(
        lower_weight=0., upper_weight=.35, condition_indices=[0, 1, 2],
        cell_indices=[5, 1, 2], reference_index=3, knots=21,
        gate_indices=[0, 1, 2, 3, 4], grid_bounds=[-3., 3.],
        grid_points=31, l2=.01, max_iter=100, tolerance=1e-9,
        mlp={'components': 1, 'hidden': [4], 'epochs': 1, 'seeds': [3],
             'device': 'cpu', 'deterministic': True,
             'feature_indices': [0, 1, 2, 3, 4]})
    model.fit(x, y, cal_x, np.array([-1., 0., 1., 2.]))
    np.testing.assert_allclose(model.calibration_row_weights,
                               [1/6, 1/6, 1/3, 1/3])
    changed = cal_x.copy()
    changed[:, 5] = [15., 16., 17., 18.]
    np.testing.assert_array_equal(model.curve(cal_x).cdf([0., 1.]),
                                  model.curve(changed).cdf([0., 1.]))
    changed[0, 5] = np.nan
    with pytest.raises(ValueError, match='cell metadata'):
        model._validate_x(changed)


def test_adaptive_blend_constructor_default_denies_invalid_gate_contract():
    common = dict(
        lower_weight=0, upper_weight=.35, condition_indices=[0, 1, 2],
        cell_indices=[5, 1, 2],
        reference_index=3, knots=21, gate_indices=[0, 4],
        grid_bounds=[-3, 3], grid_points=31, l2=.01, max_iter=10,
        tolerance=1e-6, mlp={'device': 'cpu', 'feature_indices': [0, 1, 2, 3, 4]})
    for change in (
        {'upper_weight': 1.1}, {'lower_weight': .4}, {'gate_indices': [0, 0]},
        {'grid_bounds': [3, -3]}, {'grid_points': 1}, {'l2': -1},
        {'max_iter': 0}, {'tolerance': 0}, {'cell_indices': [5, 5]},
        {'gate_indices': [0, 5]},
        {'mlp': {'device': 'cpu', 'feature_indices': [0, 1, 2, 3, 4, 5]}},
    ):
        with pytest.raises(ValueError):
            AdaptiveEmpiricalMLPBlendCDF(**{**common, **change})


def test_study_refuses_second_calibration_map_for_adaptive_blend(tmp_path):
    config, _ = _hpo_fixture(tmp_path)
    config['study']['models']['adaptive'] = {
        'class': 'dskit.pipeline.libs.predictive_cdf:AdaptiveEmpiricalMLPBlendCDF',
        'params': {}, 'calibrate': True, 'pooled': True}
    with pytest.raises(ValueError, match='consumes calibration'):
        ChronologicalCDFStudy(config['study'])


def test_split_purges_both_boundaries_and_never_reuses_rows():
    frame = pd.DataFrame({
        'date': ['2016-06-01', '2017-12-20', '2018-02-01',
                 '2018-12-20', '2019-06-01', '2020-01-01'],
        'end': ['2016-06-20', '2018-01-03', '2018-03-01',
                '2019-01-03', '2019-06-30', '2020-01-15'],
    })
    fit, cal, val = ChronologicalCDFStudy.split(frame, 2019, 'date', 'end')
    assert fit.index.tolist() == [0]
    assert cal.index.tolist() == [2]
    assert val.index.tolist() == [4]


@pytest.mark.parametrize('weights,means,scales', [
    ([[.9]], [[0]], [[1]]), ([[1]], [[0]], [[0]]),
    ([[1]], [[np.nan]], [[1]]), ([[-1, 2]], [[0, 1]], [[1, 1]]),
])
def test_invalid_mixture_refuses(weights, means, scales):
    with pytest.raises(ValueError):
        MixtureCurve(weights, means, scales)


def test_mixture_inverse_independent_normal_reference():
    from scipy.stats import norm
    p = np.array([.001, .05, .5, .95, .999])
    c = MixtureCurve([[1], [1]], [[2], [-3]], [[.5], [2]])
    expected = np.array([[2], [-3]])+np.array([[.5], [2]])*norm.ppf(p)
    np.testing.assert_allclose(c.quantile(p), expected, atol=1e-10)
    np.testing.assert_allclose(c.cdf(c.quantile(p)), np.tile(p, (2, 1)), atol=1e-10)


def test_grid_interpolation_and_recalibration_have_correct_direction():
    base = GridCurve([[0, 1], [0, 2]], [0, 1])
    np.testing.assert_allclose(base.cdf([-.1, .5, 2.1]), [[0, .5, 1], [0, .25, 1]])
    mapped = CalibratedCurve(base, [.1, .2, .3], 3)
    np.testing.assert_allclose(mapped.cdf([[.2], [.4]]), [[.5], [.5]])
    np.testing.assert_allclose(mapped.quantile([.5]), [[.2], [.4]])
    with pytest.raises(ValueError):
        GridCurve([[0, 1, 2]], [[0, .8, .7]])


@pytest.mark.parametrize('pit', [[0, 0, 0], [1, 1, 1], [0, 0, 1, 1]])
def test_calibration_endpoint_ties_still_reach_zero_and_one(pit):
    curve = CalibratedCurve(GridCurve([[0, 1]], [0, 1]), pit, 5)
    np.testing.assert_allclose(curve.cdf([-np.inf, np.inf]), [[0, 1]])


def test_crps_matches_existing_independent_sample_owner():
    from dskit.pipeline.distribution_scores import SampleDistribution, Crps
    curve = MixtureCurve([[.3, .7]], [[-1, 1]], [[1, .5]])
    scores, samples = ChronologicalCDFStudy.scores(curve, np.array([.25]), 401, [[-2, -1], [1, 2]], 201)
    distribution = SampleDistribution(samples[0].tolist())
    expected = Crps().score(distribution, .25)
    assert scores['crps'][0] == pytest.approx(expected, abs=1e-12)


def test_empirical_exact_horizon_and_held_out_shape():
    x = np.array([[1, 1], [1, 2], [2, 1], [2, 2.]])
    y = np.array([1., 2., 3., 4.])
    h = HorizonEmpiricalCDF(0, 1, 5).fit(x, y, x, y*100)
    np.testing.assert_allclose(h.curve(x[:1]).quantile([0., 1.]), [[1., 4.]])
    # Scale is identical between the two fits; only held-out outcomes change.
    a = ScaledEmpiricalCDF(10, .02, 41).fit(x, y, x, y)
    b = ScaledEmpiricalCDF(10, .02, 41).fit(x, y, x, y*3)
    np.testing.assert_allclose(b.curve(x).quantile([.2, .8]), 3*a.curve(x).quantile([.2, .8]))


@pytest.mark.parametrize('model', [
    MonotoneCDF([-2, -1, 0, 1, 2], trees=8, min_child=5, threads=1),
    QuantileCDF([.05, .5, .95], trees=8, min_child=5, threads=1),
    MixtureMLPCDF(components=3, hidden=8, epochs=2, seeds=[3], device='cpu'),
])
def test_models_learn_valid_curves_without_reading_calibration_labels(model):
    rng = np.random.default_rng(9)
    x = rng.normal(size=(120, 3))
    y = x[:, 0]+rng.normal(size=120)
    model.fit(x[:80], y[:80], x[80:100], y[80:100])
    c = model.curve(x[100:])
    p = c.cdf(np.linspace(-10, 10, 99))
    assert np.isfinite(p).all()
    assert (np.diff(p, axis=1) >= -1e-7).all()
    assert p.min() >= -1e-7 and p.max() <= 1+1e-7
    q = c.quantile([.1, .5, .9])
    assert (np.diff(q, axis=1) >= 0).all()
    old = q.copy()
    model.fit(x[:80], y[:80], x[80:100], y[80:100]+100)
    np.testing.assert_allclose(model.curve(x[100:]).quantile([.1, .5, .9]), old, atol=1e-6)


def test_study_unknown_config_refuses():
    with pytest.raises(ValueError, match='unknown keys'):
        ChronologicalCDFStudy({'typo': 1})


def test_quantile_rearrangement_actually_repairs_crossing():
    class FixedHead:
        def __init__(self, value):
            self.value = value

        def predict(self, x):
            return np.full(len(x), self.value)

    model = QuantileCDF([.05, .5, .95])
    model.models = [FixedHead(1), FixedHead(-1), FixedHead(0)]
    np.testing.assert_allclose(model.curve(np.zeros((1, 2))).quantile([.05, .5, .95]), [[-1, 0, 1]])


def test_study_end_to_end_paired_counts_and_zero_baseline_skill(tmp_path):
    rows = []
    for year in range(2014, 2020):
        for day in range(1, 13):
            rows.append({'unit': 'A', 'date': f'{year}-03-{day:02}',
                         'end': f'{year}-03-{day+1:02}', 'h': 1,
                         'scale': 1., 'y': (day-6)/5, 'expiry': f'{year}-03-{day+1:02}'})
    # Distinct nominal series share one settlement; both must survive pairing.
    rows.append({**rows[-1], 'expiry': '2019-03-13-series-B'})
    frame = pd.DataFrame(rows)
    c = {'features': ['h', 'scale'], 'group': 'unit', 'date': 'date', 'end': 'end',
         'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017, 2019],
         'output': str(tmp_path/'out'), 'samples': 41, 'tail_intervals': [[-2, -1], [1, 2]],
         'tail_points': 41, 'calibration_knots': 5, 'development_end': 2017,
         'bootstrap': {'blocks': [3], 'replicates': 10, 'seed': 4},
         'reference_model': 'reference', 'comparison_references': ['reference'],
         'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
         'models': {'reference': {'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
                                  'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
                                  'calibrate': True}}}
    study = ChronologicalCDFStudy(c)
    scores = study.run(frame)
    summary = study.summarize(scores)
    assert len(scores) == 50
    assert summary['metrics'][0]['n'] == 13
    assert summary['metrics'][0]['expiry_series'] == 13
    assert not scores.duplicated(['unit', 'date', 'expiry', 'model', 'variant']).any()
    assert summary['metrics'][0]['equal_cell_skill'] == pytest.approx(0)
    assert summary['paired_block_intervals'][0]['lo'] == pytest.approx(0)
    assert summary['paired_block_intervals'][0]['hi'] == pytest.approx(0)
    with pytest.raises(FileExistsError):
        study.run(frame)


def test_summary_block_bootstrap_drops_unrepresented_sparse_cells(tmp_path):
    output = tmp_path/'sparse-summary'
    output.mkdir()
    config = {
        'features': ['h', 'scale'], 'group': 'unit', 'date': 'date', 'end': 'end',
        'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017, 2019],
        'output': str(output), 'samples': 21, 'tail_intervals': [[-2, -1]],
        'tail_points': 21, 'calibration_knots': 3, 'development_end': 2017,
        'bootstrap': {'blocks': [1], 'replicates': 20, 'seed': 4},
        'reference_model': 'reference', 'comparison_references': ['reference'],
        'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
        'models': {'reference': {
            'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
            'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 21},
            'calibrate': True}}, 'decision_context': 'decision_region_context'}
    rows = []
    for year in (2017, 2019):
        for h, day in ((1, '01'), (2, '02')):
            for variant in ('raw', 'calibrated'):
                rows.append({'unit': 'A', 'date': f'{year}-03-{day}',
                             'end': f'{year}-03-03', 'expiry': f'{year}-03-03-{h}',
                             'h': h, 'year': year, 'model': 'reference',
                             'variant': variant, 'crps': .2,
                             'decision_strike_brier': .1})
    summary = ChronologicalCDFStudy(config).summarize(pd.DataFrame(rows))
    intervals = summary['paired_block_intervals']
    assert intervals and all(row['lo'] == pytest.approx(0.)
                             and row['hi'] == pytest.approx(0.) for row in intervals)


def test_descriptive_guard_uses_frozen_variants_local_intervals_and_tail_checks(tmp_path):
    output = tmp_path/'guard-summary'
    output.mkdir()
    model = {'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
             'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 21},
             'calibrate': True}
    config = {
        'features': ['h', 'scale'], 'group': 'unit', 'date': 'date', 'end': 'end',
        'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017, 2019],
        'output': str(output), 'samples': 21, 'tail_intervals': [[-2, -1]],
        'tail_points': 21, 'calibration_knots': 3, 'development_end': 2017,
        'bootstrap': {'blocks': [1], 'replicates': 20, 'seed': 4},
        'reference_model': 'reference', 'comparison_references': ['reference'],
        'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
        'models': {'reference': model, 'candidate': model},
        'decision_context': 'decision_region_context',
        'frozen_variants': {'reference': 'raw', 'candidate': 'raw'},
        'promotion_guard': {
            'reference': 'reference', 'candidate': 'candidate',
            'local_metric': 'decision_strike_brier', 'blocks': [1],
            'min_lower_bound': 0.,
            'noninferiority_pct': {'crps': 1., 'tail_crps': 1.,
                                   'lower_tail_quantile_score': 1.,
                                   'upper_tail_quantile_score': 1.},
            'coverage_targets': {'below_05': .05, 'above_95': .05},
            'max_coverage_deviation_increase': .01,
            'authority': 'descriptive_only'}}
    rows = []
    for year in (2017, 2019):
        for h, day in ((1, '01'), (2, '02')):
            for name in ('reference', 'candidate'):
                for variant in ('raw', 'calibrated'):
                    candidate = name == 'candidate'
                    rows.append({
                        'unit': 'A', 'date': f'{year}-03-{day}',
                        'end': f'{year}-03-03', 'expiry': f'{year}-03-03-{h}',
                        'h': h, 'year': year, 'model': name, 'variant': variant,
                        'decision_strike_brier': .09 if candidate else .1,
                        'crps': .201 if candidate else .2, 'tail_crps': .2,
                        'lower_tail_quantile_score': .2,
                        'upper_tail_quantile_score': .2,
                        'below_05': .05, 'above_95': .05})
    summary = ChronologicalCDFStudy(config).summarize(pd.DataFrame(rows))
    assert summary['selected_variants_from_development'] == config['frozen_variants']
    assert summary['promotion_status'] == 'descriptive_guard_pass_no_promotion'
    assert summary['promotion_guard']['passed']
    assert all(check['passed'] for check in summary['promotion_guard']['local_intervals'])
    assert all(check['passed'] for check in summary['promotion_guard']['noninferiority'])
    assert all(check['passed'] for check in summary['promotion_guard']['coverage'])
    annual = pd.read_csv(output/'skill_by_index_year.csv')
    assert set(annual.year) == {2019}
    assert set(annual.model) == {'reference', 'candidate'}
    failed = copy.deepcopy(config)
    failed['output'] = str(tmp_path/'guard-failure')
    (tmp_path/'guard-failure').mkdir()
    failed['promotion_guard']['min_lower_bound'] = 20.
    refusal = ChronologicalCDFStudy(failed).summarize(pd.DataFrame(rows))
    assert not refusal['promotion_guard']['passed']
    assert refusal['promotion_status'] == 'descriptive_guard_failed_no_promotion'


def test_student_curve_density_family_inverse_and_saved_degrees():
    import dskit.pipeline.libs.predictive_cdf as pack
    from scipy.stats import t
    assert hasattr(pack, 'StudentMixtureCurve'), 'Student CDF family is missing'
    curve = pack.StudentMixtureCurve([[.3, .7]], [[-1, 2]], [[.5, 1.2]], degrees=3)
    q = np.array([-np.inf, -6, -1, 0, 2, 8, np.inf])
    expected = .3*t.cdf(q, 3, loc=-1, scale=.5)+.7*t.cdf(q, 3, loc=2, scale=1.2)
    np.testing.assert_allclose(curve.cdf(q)[0], expected, atol=1e-12)
    p = np.array([.0001, .01, .5, .99, .9999])
    np.testing.assert_allclose(curve.cdf(curve.quantile(p))[0], p, atol=1e-10)
    assert curve._arrays()['kind'] == 'student_mixture'
    assert curve._arrays()['degrees'] == 3
    for degrees in [2, 0, -1, np.inf, np.nan, True]:
        with pytest.raises(ValueError):
            pack.StudentMixtureCurve([[1]], [[0]], [[1]], degrees=degrees)


def test_mlp_head_routing_and_configurable_layers():
    import torch
    try:
        model = MixtureMLPCDF(components=1, hidden=[4], epochs=1, seeds=[11],
                              head_features=[1, 2], activation='relu', dropout=0., device='cpu')
    except TypeError as error:
        pytest.fail(f'head/layer controls are missing: {error}')
    x = np.array([[0., 1, 0], [1., 0, 1], [2., 1, 0], [3., 0, 1]])
    model.fit(x, np.zeros(4), x, np.zeros(4))
    linear = [layer for layer in model.models[0] if isinstance(layer, torch.nn.Linear)]
    assert len(linear) == 2
    assert linear[-1].out_features == 6
    with torch.no_grad():
        linear[-1].weight.zero_()
        linear[-1].bias.copy_(torch.tensor([0., -2., 0., 0., 3., 0.]))
    np.testing.assert_allclose(model.curve(x).means[:, 0], [-2, 3, -2, 3])
    for bad in [[0, 0], [1, 1], [np.nan, 0], [.5, .5]]:
        with pytest.raises(ValueError, match='head'):
            model.curve(np.array([[0., *bad]]))
    unseen = MixtureMLPCDF(components=1, hidden=4, epochs=1, seeds=[11],
                           head_features=[1, 2], device='cpu')
    unseen.fit(x[[0, 2]], np.zeros(2), x[[0, 2]], np.zeros(2))
    with pytest.raises(ValueError, match='unseen'):
        unseen.curve(x[[1]])


def test_student_mlp_likelihood_and_curve_agree():
    import torch
    import dskit.pipeline.libs.predictive_cdf as pack
    from scipy.stats import t
    assert hasattr(pack, 'StudentMixtureMLPCDF'), 'Student likelihood family is missing'
    model = pack.StudentMixtureMLPCDF(degrees=5, components=1, hidden=[4, 3],
                                     epochs=2, seeds=[7], device='cpu')
    y = torch.tensor([[0.], [3.]])
    mu = torch.tensor([[1.], [-1.]])
    scale = torch.tensor([[2.], [.5]])
    np.testing.assert_allclose(model._logp(y, mu, scale).numpy(),
                               t.logpdf(y.numpy(), 5, loc=mu.numpy(), scale=scale.numpy()), rtol=1e-6)
    x = np.arange(24, dtype=float).reshape(12, 2)/10
    model.fit(x[:8], x[:8, 0], x[8:10], x[8:10, 0])
    curve = model.curve(x[10:])
    assert isinstance(curve, pack.StudentMixtureCurve)
    assert curve.degrees == 5
    assert np.isfinite(curve.quantile([.01, .5, .99])).all()


def test_pooled_study_fits_once_and_keeps_index_calibration_and_counts(tmp_path, monkeypatch):
    import json
    import dskit.pipeline.libs.predictive_cdf as pack
    calls = []

    class Spy(pack.CDFEstimator):
        def fit(self, x, y, cal_x, cal_y):
            calls.append((x.copy(), y.copy(), cal_x.copy(), cal_y.copy()))
            return self

        def curve(self, x):
            return MixtureCurve(np.ones((len(x), 1)), np.zeros((len(x), 1)), np.ones((len(x), 1)))

    monkeypatch.setattr(pack, '_PooledSpy', Spy, raising=False)
    rows = [{'unit': unit, 'date': f'{year}-03-01', 'end': f'{year}-03-02',
             'expiry': f'{year}-03-02', 'h': 1, 'scale': 1., 'y': j+year-2014,
             'task': j} for year in range(2014, 2020) for j, unit in enumerate(['A', 'B'])]
    rows += [{**rows[0], 'date': '2014-03-03', 'end': '2014-03-04', 'expiry': '2014-03-04'},
             {'unit': 'A', 'date': '2015-12-31', 'end': '2016-01-02',
              'expiry': '2016-01-02', 'h': 1, 'scale': 1., 'y': 999., 'task': 0},
             {'unit': 'B', 'date': '2016-12-31', 'end': '2017-01-02',
              'expiry': '2017-01-02', 'h': 1, 'scale': 1., 'y': 888., 'task': 1}]
    for row in rows:
        row['signal'] = 1000. if row['date'] >= '2016' else 7.
    rows[0]['signal'] = np.nan
    c = {'features': ['h', 'scale', 'task', 'signal'], 'group': 'unit', 'date': 'date', 'end': 'end',
         'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017],
         'output': str(tmp_path/'pool'), 'samples': 21, 'tail_intervals': [[-2, -1]],
         'tail_points': 21, 'calibration_knots': 3, 'development_end': 2017,
         'bootstrap': {'blocks': [1], 'replicates': 3, 'seed': 4},
         'reference_model': 'pool', 'comparison_references': ['pool'],
         'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
         'models': {'pool': {'class': 'dskit.pipeline.libs.predictive_cdf:_PooledSpy',
                            'params': {}, 'calibrate': True, 'pooled': True}}}
    scores = ChronologicalCDFStudy(c).run(pd.DataFrame(rows))
    assert len(calls) == 1, 'pooled model must fit once, not once per index'
    x, y, xc, yc = calls[0]
    assert len(x) == 5 and len(xc) == 2
    assert (x[:, 3] == 7).all(), 'imputation must not use the 1000-valued calibration/validation rows'
    assert (x[:, 2] == 0).sum() == 3 and (x[:, 2] == 1).sum() == 2
    assert set(x[:, 2]) == {0, 1} and set(xc[:, 2]) == {0, 1}
    assert 999 not in y and 888 not in yc
    assert len(scores) == 4 and set(scores.unit) == {'A', 'B'}
    counts = json.loads((tmp_path/'pool'/'counts.json').read_text())
    assert all(r['pool_fit']['n'] == 5 for r in counts)
    # The per-group map rides on the entry that fitted only (ADR-0236 amendment 2).
    assert [r['pool_fit'].get('groups') for r in counts] == [{'A': 3, 'B': 2}, None]
    assert sum(r['pool_fit']['new_fit'] for r in counts) == 1
    c['models']['pool']['pooled_typo'] = True
    with pytest.raises(ValueError, match='model'):
        ChronologicalCDFStudy(c)


def _hpo_fixture(tmp_path):
    rows = [{'unit': u, 'date': f'{y}-03-{d:02}', 'end': f'{y}-03-{d+1:02}',
             'expiry': f'{y}-03-{d+1:02}', 'h': 1, 'scale': 1., 'y': (d-3)/5,
             'is_A': int(u == 'A'), 'is_B': int(u == 'B')}
            for u in ['A', 'B'] for y in range(2014, 2020) for d in range(1, 6)]
    rows.append({**rows[0], 'date': '2017-12-15', 'end': '2018-01-15', 'expiry': '2018-01-15'})
    reference = {'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
                 'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 21}, 'calibrate': False}
    c = {'features': ['h', 'scale', 'is_A', 'is_B'], 'group': 'unit', 'date': 'date', 'end': 'end',
         'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017, 2019],
         'output': str(tmp_path/'unused'), 'samples': 41, 'tail_intervals': [[-2, -1]],
         'tail_points': 21, 'calibration_knots': 3, 'development_end': 2017,
         'bootstrap': {'blocks': [1], 'replicates': 5, 'seed': 4},
         'reference_model': 'reference', 'comparison_references': ['reference'],
         'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
         'models': {'reference': reference}}
    candidate = {'class': 'dskit.pipeline.libs.predictive_cdf:MixtureMLPCDF',
                 'params': {'components': 1, 'hidden': [3], 'epochs': 1, 'seeds': [11], 'device': 'cpu'},
                 'calibrate': True, 'pooled': False}
    e = {'output': str(tmp_path/'hpo'), 'development_years': [2017], 'label_cutoff': '2018-01-01',
         'final_seeds': [11, 29], 'screen_seed': 11, 'max_candidates': 1,
         'candidates': {'candidate': candidate},
         'candidate_labels': {'candidate': {'sharing': 'separate', 'family': 'normal', 'bundle': 'a'}},
         'axes': {'sharing': ['separate'], 'family': ['normal'], 'bundle': ['a']},
         'task_features': {'A': 'is_A', 'B': 'is_B'},
         'resolutions': {'screen_samples': 21, 'final_samples': 41, 'tail_points': 21,
                         'integration_points': 21, 'audit_samples': [21, 41, 81], 'audit_rows': 2},
         'expected_cells': {k: {'A': [1], 'B': [1]} for k in ['development', 'evaluation']},
         'search_partitions': {'separate': ['candidate']},
         'evaluation_partitions': {'development': [2017], 'later': [2019]}}
    return {'study': c, 'experiment': e}, pd.DataFrame(rows)


@pytest.mark.parametrize(('field', 'value'), [
    ('end', None), ('end', np.nan), ('end', pd.NaT),
    ('end', '2017-99-99'), ('end', '2017-02-29'),
    ('date', '2017-1-01'), ('date', '2017-99-99'),
])
def test_study_entrypoints_refuse_incomplete_or_noncanonical_temporal_metadata(
        tmp_path, field, value):
    import copy
    import dskit.pipeline.libs.predictive_cdf as pack

    config, frame = _hpo_fixture(tmp_path)
    frame.loc[0, field] = value  # Outside active folds: validation must precede filtering.
    direct = copy.deepcopy(config['study'])
    direct['output'] = str(tmp_path/'direct-invalid')
    with pytest.raises(ValueError, match='date|temporal'):
        ChronologicalCDFStudy(direct).run(frame)
    with pytest.raises(ValueError, match='date|temporal'):
        pack.CDFHyperparameterStudy(config).run(
            frame, stage='search', partition='separate', provenance={'fixture': 1})
    assert not (tmp_path/'direct-invalid').exists()
    assert not (tmp_path/'hpo/search/separate').exists()


def test_split_validates_temporal_metadata_but_accepts_duplicate_frame_index():
    frame = pd.DataFrame({'date': ['2016-01-01', '2018-01-01'],
                          'end': ['2016-01-02', '2018-01-02']}, index=[0, 0])
    fit, cal, val = ChronologicalCDFStudy.split(frame, 2019, 'date', 'end')
    assert len(fit) == 1 and len(cal) == 1 and val.empty
    frame.iloc[0, frame.columns.get_loc('date')] = 'not-a-date'
    with pytest.raises(ValueError, match='date|temporal'):
        ChronologicalCDFStudy.split(frame, 2019, 'date', 'end')


def test_hpo_json_stages_freeze_development_and_refuse_partial_or_changed_inputs(tmp_path):
    import json
    import dskit.pipeline.libs.predictive_cdf as pack
    assert hasattr(pack, 'CDFHyperparameterStudy'), 'standard JSON HPO orchestration is missing'
    config, frame = _hpo_fixture(tmp_path)
    config['experiment']['selection_guard'] = {
        'reference': 'reference', 'variant': 'raw',
        'metrics': ['below_05', 'above_95'], 'target': .05, 'tolerance': 1.}
    study = pack.CDFHyperparameterStudy(config)
    provenance = {'sources': {'test': 'pinned'}, 'readers': {'fixture': 1}}
    with pytest.raises((FileNotFoundError, ValueError)):
        study.run(frame, stage='select', provenance=provenance)
    study.run(frame, stage='search', partition='separate', provenance=provenance)
    search = pd.read_parquet(tmp_path/'hpo/search/separate/scores.parquet')
    assert (search.end < '2018-01-01').all()
    assert len(search) == 40  # 10 paired rows x 2 variants x 2 models; crossing label excluded
    with pytest.raises(ValueError, match='identity|provenance'):
        study.run(frame, stage='select', provenance={'sources': 'changed'})
    selected = study.run(frame, stage='select', provenance=provenance)
    assert selected['models']['candidate']['params']['seeds'] == [11, 29]
    assert selected['screen_spec_hash'] != selected['final_spec_hash']
    assert selected['variants']['reference'] == 'raw'
    assert selected['selection_guard'] == config['experiment']['selection_guard']
    assert selected['selection_guard_evidence']['separate'][0]['feasible']
    study.run(frame, stage='evaluate', partition='development', provenance=provenance)
    study.run(frame, stage='evaluate', partition='later', provenance=provenance)
    report = study.run(frame, stage='report', provenance=provenance)
    assert report['selected_variants_from_development'] == selected['variants']
    assert all(m['n'] == 10 for m in report['metrics'])
    completion = json.loads((tmp_path/'hpo/report/complete.json').read_text())
    assert completion['stage'] == 'report'
    assert completion['resource']['peak_rss_kib'] > 0
    assert completion['resource']['stage_wall_seconds'] >= 0
    assert (tmp_path/'hpo/report/convergence.json').exists()
    with pytest.raises(FileExistsError):
        study.run(frame, stage='search', partition='separate', provenance=provenance)
    scores_path = tmp_path/'hpo/search/separate/scores.parquet'
    search.iloc[:-1].to_parquet(scores_path, index=False)
    with pytest.raises(ValueError, match='hash|artifact'):
        study.run(frame, stage='select', provenance=provenance)


def test_hpo_selection_guard_filters_by_every_group_and_persists_evidence(tmp_path):
    import dskit.pipeline.libs.predictive_cdf as pack

    config, _ = _hpo_fixture(tmp_path)
    config['experiment']['selection_guard'] = {
        'reference': 'reference', 'variant': 'raw',
        'metrics': ['below_05', 'above_95'], 'target': .05, 'tolerance': 1e-12}
    study = pack.CDFHyperparameterStudy(config)
    rows = []
    values = {
        ('reference', 'raw'): {'A': (.08, .07), 'B': (.02, .09)},
        ('candidate', 'raw'): {'A': (.07, .06), 'B': (.03, .08)},
        ('candidate', 'calibrated'): {'A': (.09, .06), 'B': (.03, .08)},
    }
    for (model, variant), groups in values.items():
        for group, (below, above) in groups.items():
            rows.append({'unit': group, 'model': model, 'variant': variant,
                         'below_05': below, 'above_95': above})
    eligible, evidence = study._guard(
        pd.DataFrame(rows), [('candidate', 'raw'), ('candidate', 'calibrated')])
    assert eligible == [('candidate', 'raw')]
    assert evidence[0]['feasible'] and not evidence[1]['feasible']
    assert len(evidence[0]['comparisons']) == 4
    failed = [row for row in evidence[1]['comparisons'] if not row['passed']]
    assert failed == [{
        'group': 'A', 'metric': 'below_05', 'candidate_mean': .09,
        'reference_mean': .08, 'candidate_deviation': pytest.approx(.04),
        'reference_deviation': pytest.approx(.03), 'passed': False}]
    with pytest.raises(ValueError, match='no candidate'):
        study._guard(pd.DataFrame(rows), [('candidate', 'calibrated')])


def test_hpo_selection_guard_enforces_equal_cell_improvement_and_tail_scores(tmp_path):
    import dskit.pipeline.libs.predictive_cdf as pack

    config, _ = _hpo_fixture(tmp_path)
    config['experiment']['selection_guard'] = {
        'reference': 'reference', 'variant': 'raw',
        'metrics': ['below_05'], 'target': .05, 'tolerance': 1e-12,
        'cell_improvement_metrics': ['crps'],
        'cell_noninferiority_metrics': [
            'lower_tail_quantile_score', 'upper_tail_quantile_score']}
    study = pack.CDFHyperparameterStudy(config)
    rows = []
    for model, crps, lower, upper in [
            ('reference', 1., .4, .3), ('candidate', .9, .39, .31)]:
        for group in ('A', 'B'):
            for horizon in (1, 2):
                rows.append({'unit': group, 'h': horizon, 'model': model,
                             'variant': 'raw', 'below_05': .05, 'crps': crps,
                             'lower_tail_quantile_score': lower,
                             'upper_tail_quantile_score': upper})
    with pytest.raises(ValueError, match='no candidate'):
        study._guard(pd.DataFrame(rows), [('candidate', 'raw')])
    for row in rows:
        if row['model'] == 'candidate':
            row['upper_tail_quantile_score'] = .29
    eligible, evidence = study._guard(pd.DataFrame(rows), [('candidate', 'raw')])
    assert eligible == [('candidate', 'raw')]
    assert {row.get('comparison') for row in evidence[0]['comparisons']} >= {
        'cell_strict_improvement', 'cell_noninferiority'}


def test_hpo_selection_guard_refuses_invalid_contract(tmp_path):
    import dskit.pipeline.libs.predictive_cdf as pack

    config, _ = _hpo_fixture(tmp_path)
    config['experiment']['selection_guard'] = {
        'reference': 'missing', 'variant': 'raw', 'metrics': ['below_05'],
        'target': .05, 'tolerance': 0}
    with pytest.raises(ValueError, match='selection guard'):
        pack.CDFHyperparameterStudy(config)


@pytest.mark.parametrize('mutation', ['head_nan', 'wrong_symbol', 'missing_cell', 'candidate_label', 'seed', 'resolution', 'extra_key'])
def test_hpo_refuses_invalid_contract_before_fits(tmp_path, mutation):
    import dskit.pipeline.libs.predictive_cdf as pack
    assert hasattr(pack, 'CDFHyperparameterStudy'), 'standard JSON HPO orchestration is missing'
    config, frame = _hpo_fixture(tmp_path)
    if mutation == 'head_nan':
        frame.loc[0, 'is_A'] = np.nan
    elif mutation == 'wrong_symbol':
        frame.loc[0, ['is_A', 'is_B']] = [0, 1]
    elif mutation == 'missing_cell':
        config['experiment']['expected_cells']['development']['A'] = [1, 2]
    elif mutation == 'candidate_label':
        config['experiment']['candidate_labels']['candidate']['family'] = 'student'
    elif mutation == 'seed':
        config['experiment']['candidates']['candidate']['params']['seeds'] = [29]
    elif mutation == 'resolution':
        config['experiment']['resolutions']['final_samples'] = 99
    else:
        config['experiment']['accidental_typo'] = True
    with pytest.raises(ValueError):
        pack.CDFHyperparameterStudy(config).run(frame, stage='search', partition='separate', provenance={'fixture': 1})
    assert not (tmp_path/'hpo/search/separate').exists()


@pytest.mark.parametrize('band_year', [2014, 2016, 2017])
def test_direct_study_rejects_raw_head_nan_before_imputation(tmp_path, band_year):
    config, frame = _hpo_fixture(tmp_path)
    c = config['study']
    c['years'] = [2017]
    c['models'] = {'head': {**config['experiment']['candidates']['candidate'],
                          'params': {**config['experiment']['candidates']['candidate']['params'], 'head_features': [2, 3]},
                          'pooled': True}}
    frame.loc[(frame.date.str[:4] == str(band_year)) & (frame.unit == 'A'), 'is_A'] = np.nan
    with pytest.raises(ValueError, match='head'):
        ChronologicalCDFStudy(c).run(frame)
    assert not (tmp_path/'unused/scores.parquet').exists()


@pytest.mark.parametrize('defect', ['missing', 'substituted', 'duplicate', 'extra_model', 'nan_score', 'wrong_year'])
def test_hpo_pairing_checks_actual_identities_not_counts(tmp_path, defect):
    import dskit.pipeline.libs.predictive_cdf as pack
    config, frame = _hpo_fixture(tmp_path)
    study = pack.CDFHyperparameterStudy(config)
    expected = frame[frame.date.str.startswith('2017') & (frame.end < '2018-01-01')]
    scores = pd.concat([expected.assign(model='reference', variant=v, crps=1., year=2017)
                        for v in ['raw', 'calibrated']], ignore_index=True)
    study._check_scores(scores, expected, ['reference'])
    if defect == 'missing':
        scores = scores.iloc[:-1]
    elif defect == 'substituted':
        scores.loc[0, 'expiry'] = '2017-04-01'
    elif defect == 'duplicate':
        scores = pd.concat([scores, scores.iloc[:1]])
    elif defect == 'extra_model':
        scores.loc[0, 'model'] = 'unknown'
    elif defect == 'nan_score':
        scores.loc[0, 'crps'] = np.nan
    else:
        scores.loc[0, 'year'] = 2019
    with pytest.raises(ValueError):
        study._check_scores(scores, expected, ['reference'])


def test_convex_curve_exact_endpoints_inverse_and_flat_state():
    import dskit.pipeline.libs.predictive_cdf as pack
    assert hasattr(pack, 'ConvexCurve'), 'convex curve is missing'
    ConvexCurve = pack.ConvexCurve
    left = GridCurve([[-2., 0., 2.]], [[0., .7, 1.]])
    right = MixtureCurve([[1.]], [[1.]], [[.5]])
    values = np.array([-4., -1., 0., 1., 4.])
    for weight, expected in [(0., left), (1., right)]:
        curve = ConvexCurve(left, right, weight)
        np.testing.assert_allclose(curve.cdf(values), expected.cdf(values), rtol=0, atol=0)
        np.testing.assert_allclose(curve.quantile([1e-12, .5, 1-1e-12]),
                                   expected.quantile([1e-12, .5, 1-1e-12]), rtol=0, atol=0)
    curve = ConvexCurve(left, right, .25)
    np.testing.assert_allclose(curve.cdf(values), .75*left.cdf(values)+.25*right.cdf(values))
    p = np.array([.01, .2, .5, .8, .99])
    np.testing.assert_allclose(curve.cdf(curve.quantile(p)), [p], atol=2e-10)
    state = curve._arrays()
    assert state['kind'] == 'convex' and state['weight'] == .25
    assert state['left_kind'] == 'grid' and state['right_kind'] == 'mixture'
    for weight in [-.1, 1.1, np.nan, True]:
        with pytest.raises(ValueError):
            ConvexCurve(left, right, weight)
    with pytest.raises(ValueError, match='rows'):
        ConvexCurve(left, MixtureCurve([[1.], [1.]], [[0.], [1.]], [[1.], [1.]]), .5)


def test_quantile_forest_and_ngboost_return_valid_honest_curves():
    import dskit.pipeline.libs.predictive_cdf as pack
    assert hasattr(pack, 'QuantileForestCDF') and hasattr(pack, 'NGBoostCDF')
    QuantileForestCDF, NGBoostCDF = pack.QuantileForestCDF, pack.NGBoostCDF
    rng = np.random.default_rng(18)
    x = rng.normal(size=(90, 3))
    y = x[:, 0]+rng.normal(scale=.4, size=90)
    forest = QuantileForestCDF(knots=31, trees=12, min_child=4,
                               max_features=.7, threads=1, seed=9)
    forest.fit(x[:70], y[:70], x[70:80], y[70:80])
    fc = forest.curve(x[80:])
    assert isinstance(fc, GridCurve)
    assert (np.diff(fc.values, axis=1) >= 0).all()
    assert (fc.probabilities[:, 0] == 0).all() and (fc.probabilities[:, -1] == 1).all()
    assert fc.cdf(fc.values[:, :1]-1).max() == 0
    assert fc.cdf(fc.values[:, -1:]+1).min() == 1

    boosted = NGBoostCDF(trees=12, depth=2, min_child=4, learning_rate=.05,
                         minibatch_frac=.8, col_sample=1., tol=1e-4, seed=9)
    boosted.fit(x[:70], y[:70], x[70:80], y[70:80])
    bc = boosted.curve(x[80:])
    assert isinstance(bc, MixtureCurve)
    assert np.isfinite(bc.means).all() and (bc.scales > 0).all()
    dist = boosted.model.pred_dist(x[80:])
    np.testing.assert_allclose(bc.means[:, 0], dist.params['loc'])
    np.testing.assert_allclose(bc.scales[:, 0], dist.params['scale'])


def test_conditioned_empirical_and_blend_match_both_controls():
    import dskit.pipeline.libs.predictive_cdf as pack
    assert hasattr(pack, 'EmpiricalMLPBlendCDF'), 'blend estimator is missing'
    EmpiricalMLPBlendCDF = pack.EmpiricalMLPBlendCDF
    x = np.array([[1., 1., 1, 0], [1., 1., 1, 0],
                  [1., 1., 0, 1], [1., 1., 0, 1]])
    y = np.array([-2., 2., 10., 12.])
    empirical = HorizonEmpiricalCDF(0, 1, 9, condition_indices=[0, 2, 3]).fit(x, y, x, y)
    assert empirical.curve(x[[0]]).quantile(.5)[0, 0] < 5
    assert empirical.curve(x[[2]]).quantile(.5)[0, 0] > 5

    settings = {'components': 1, 'hidden': [4], 'epochs': 1, 'batch_size': 8,
                'seeds': [7], 'device': 'cpu', 'deterministic': True}
    mlp = MixtureMLPCDF(**settings).fit(x, y, x, y)
    left = EmpiricalMLPBlendCDF(0., [0, 2, 3], 1, 9, settings).fit(x, y, x, y)
    right = EmpiricalMLPBlendCDF(1., [0, 2, 3], 1, 9, settings).fit(x, y, x, y)
    query = np.array([-20., 0., 5., 20.])
    np.testing.assert_allclose(left.curve(x).cdf(query), empirical.curve(x).cdf(query), rtol=0, atol=0)
    np.testing.assert_allclose(right.curve(x).cdf(query), mlp.curve(x).cdf(query), rtol=0, atol=0)
    assert right._equivalence_state() == mlp._equivalence_state()
    bad = x.copy()
    bad[0, 2] = np.nan
    with pytest.raises(ValueError, match='condition'):
        left._validate_x(bad)


def test_grouped_hpo_inventory_freezes_specs_and_dependency_versions(tmp_path):
    import copy
    import dskit.pipeline.libs.predictive_cdf as pack

    config, _ = _hpo_fixture(tmp_path)
    e = config['experiment']
    candidate = copy.deepcopy(e['candidates']['candidate'])
    candidate['params']['seeds'] = [11, 29]
    e['candidates'] = {name: copy.deepcopy(candidate) for name in ['forest_a', 'ngboost_a', 'blend_a']}
    for key in ['axes', 'candidate_labels', 'screen_seed', 'final_seeds']:
        del e[key]
    e['max_candidates'] = 3
    e['candidate_groups'] = {name: [name+'_a'] for name in ['forest', 'ngboost', 'blend']}
    e['search_partitions'] = copy.deepcopy(e['candidate_groups'])
    study = pack.CDFHyperparameterStudy(config)
    assert study.grouped
    assert study._dependency_versions() == {}
    assert set(study.experiment['candidate_groups']) == {'forest', 'ngboost', 'blend'}
    bad = copy.deepcopy(config)
    bad['experiment']['candidate_groups']['forest'].append('blend_a')
    with pytest.raises(ValueError, match='group'):
        pack.CDFHyperparameterStudy(bad)
    peerless = copy.deepcopy(config)
    peerless['study']['models']['reference']['equivalence'] = 'endpoint'
    with pytest.raises(ValueError, match='equivalence'):
        pack.CDFHyperparameterStudy(peerless)


def test_equivalence_ledger_verifies_peers_and_records_singletons(tmp_path, monkeypatch):
    import copy
    import json
    import dskit.pipeline.libs.predictive_cdf as pack

    class EqSpy(pack.CDFEstimator):
        def __init__(self, state):
            self.state = state

        def fit(self, x, y, cal_x, cal_y):
            self.fitted_state = f'{self.state}:{float(np.mean(y))}'
            return self

        def curve(self, x):
            return MixtureCurve(np.ones((len(x), 1)), np.zeros((len(x), 1)), np.ones((len(x), 1)))

        def _equivalence_state(self):
            return self.fitted_state

    monkeypatch.setattr(pack, '_EqSpy', EqSpy, raising=False)
    config, frame = _hpo_fixture(tmp_path)
    base = config['study']
    base['years'] = [2017, 2018]
    spec = {'class': 'dskit.pipeline.libs.predictive_cdf:_EqSpy', 'params': {'state': 'same'},
            'calibrate': False, 'pooled': True, 'equivalence': 'endpoint'}
    base['models'] = {'control': spec}
    base['reference_model'] = 'control'
    base['comparison_references'] = ['control']
    base['output'] = str(tmp_path/'singleton')
    ChronologicalCDFStudy(base).run(frame)
    evidence = json.loads((tmp_path/'singleton/equivalence.json').read_text())
    assert [(row['year'], row['status']) for row in evidence] == [(2017, 'unverified'),
                                                                  (2018, 'unverified')]
    assert all(row['members'] == ['control'] for row in evidence)

    paired = copy.deepcopy(base)
    paired['output'] = str(tmp_path/'paired')
    paired['models']['blend'] = copy.deepcopy(spec)
    ChronologicalCDFStudy(paired).run(frame)
    evidence = json.loads((tmp_path/'paired/equivalence.json').read_text())
    assert [(row['year'], row['status']) for row in evidence] == [(2017, 'verified'),
                                                                  (2018, 'verified')]
    assert all(row['members'] == ['blend', 'control'] for row in evidence)

    mismatch = copy.deepcopy(paired)
    mismatch['output'] = str(tmp_path/'mismatch')
    mismatch['models']['blend']['params']['state'] = 'changed'
    with pytest.raises(ValueError, match='equivalence state'):
        ChronologicalCDFStudy(mismatch).run(frame)


def test_optional_dependency_versions_are_identity_inputs(tmp_path, monkeypatch):
    import dskit.pipeline.libs.predictive_cdf as pack
    config, _ = _hpo_fixture(tmp_path)
    study = pack.CDFHyperparameterStudy(config)
    study.experiment['candidates'] = {
        'forest': {'class': 'dskit.pipeline.libs.predictive_cdf:QuantileForestCDF'},
        'boost': {'class': 'dskit.pipeline.libs.predictive_cdf:NGBoostCDF'},
    }
    monkeypatch.setattr('importlib.metadata.version', lambda name: {'ngboost': '0.5.11',
                                                                   'quantile-forest': '1.4.2'}[name])
    assert study._dependency_versions() == {'ngboost': '0.5.11', 'quantile-forest': '1.4.2'}


@pytest.mark.parametrize('mutation', ['duplicate', 'missing', 'mixed', 'partition'])
def test_grouped_hpo_refuses_inventory_and_grammar_substitution(tmp_path, mutation):
    import copy
    import dskit.pipeline.libs.predictive_cdf as pack
    config, _ = _hpo_fixture(tmp_path)
    e = config['experiment']
    candidate = copy.deepcopy(e['candidates']['candidate'])
    candidate['params']['seeds'] = [11, 29]
    e['candidates'] = {name: copy.deepcopy(candidate) for name in ['forest_a', 'ngboost_a', 'blend_a']}
    for key in ['axes', 'candidate_labels', 'screen_seed', 'final_seeds']:
        del e[key]
    e['max_candidates'] = 3
    e['candidate_groups'] = {name: [name+'_a'] for name in ['forest', 'ngboost', 'blend']}
    e['search_partitions'] = copy.deepcopy(e['candidate_groups'])
    if mutation == 'duplicate':
        e['candidate_groups']['forest'].append('blend_a')
        e['search_partitions'] = copy.deepcopy(e['candidate_groups'])
    elif mutation == 'missing':
        e['candidate_groups']['blend'] = []
        e['search_partitions'] = copy.deepcopy(e['candidate_groups'])
    elif mutation == 'mixed':
        e['screen_seed'] = 11
    else:
        e['search_partitions']['forest'] = ['ngboost_a']
    with pytest.raises(ValueError):
        pack.CDFHyperparameterStudy(config)


@pytest.mark.parametrize('factory', [
    lambda: QuantileForestCDF(knots=2),
    lambda: QuantileForestCDF(knots=11, max_features=0),
    lambda: QuantileForestCDF(knots=11, max_samples_leaf=0),
    lambda: NGBoostCDF(trees=0),
    lambda: NGBoostCDF(minibatch_frac=1.1),
])
def test_new_estimator_invalid_parameters_refuse(factory):
    with pytest.raises(ValueError):
        factory()


def test_deterministic_cuda_requires_prelaunch_workspace_and_restores_flags(monkeypatch):
    import torch
    monkeypatch.delenv('CUBLAS_WORKSPACE_CONFIG', raising=False)
    model = MixtureMLPCDF(device='cuda', deterministic=True)
    with pytest.raises(ValueError, match='CUBLAS_WORKSPACE_CONFIG'):
        with model._deterministic_context():
            pass
    cpu = MixtureMLPCDF(device='cpu', deterministic=True)
    before = torch.are_deterministic_algorithms_enabled()
    with cpu._deterministic_context():
        assert torch.are_deterministic_algorithms_enabled()
    assert torch.are_deterministic_algorithms_enabled() == before


def test_stage_dependency_version_change_invalidates_completed_search(tmp_path, monkeypatch):
    import dskit.pipeline.libs.predictive_cdf as pack
    config, frame = _hpo_fixture(tmp_path)
    study = pack.CDFHyperparameterStudy(config)
    provenance = {'fixture': 1}
    monkeypatch.setattr(study, '_dependency_versions', lambda: {'ngboost': '0.5.11'})
    study.run(frame, stage='search', partition='separate', provenance=provenance)
    monkeypatch.setattr(study, '_dependency_versions', lambda: {'ngboost': '0.5.12'})
    with pytest.raises(ValueError, match='identity'):
        study.run(frame, stage='select', provenance=provenance)


def test_audit_uses_forecast_identity_not_dataframe_index(tmp_path):
    import dskit.pipeline.libs.predictive_cdf as pack
    config, frame = _hpo_fixture(tmp_path)
    study = pack.CDFHyperparameterStudy(config)
    frame = frame.iloc[:2].copy()
    frame.index = [0, 0]
    path = tmp_path/'curves'
    path.mkdir()
    np.savez_compressed(
        path/'fixture-curves.npz', kind='mixture', weights=np.ones((2, 1)),
        means=np.zeros((2, 1)), scales=np.ones((2, 1)), draws=np.zeros((2, 21)),
        row_index=np.array([0, 0]),
        identities=frame[config['study']['identity']].astype(str).to_numpy(dtype=str))
    records = study._audit([path], frame, None)
    assert records[0]['rows'] == 2


def test_audit_restores_sampled_convex_row_weights_exactly(tmp_path, monkeypatch):
    import dskit.pipeline.libs.predictive_cdf as pack
    config, frame = _hpo_fixture(tmp_path)
    study = pack.CDFHyperparameterStudy(config)
    frame = frame.iloc[:3].copy()
    left = GridCurve(np.tile([[-1., 1.]], (3, 1)), [0., 1.])
    right = GridCurve(np.tile([[0., 2.]], (3, 1)), [0., 1.])
    curve = ConvexCurve(left, right, [0., .5, 1.])
    path = tmp_path/'curves'
    path.mkdir()
    np.savez_compressed(path/'rows-curves.npz', **curve._arrays(),
                        row_index=np.arange(3), draws=np.zeros((3, 21)),
                        identities=frame[config['study']['identity']].astype(str).to_numpy(dtype=str))
    restored = []
    original = pack.ConvexCurve

    class CapturedConvexCurve(original):
        def __init__(self, left, right, weight):
            restored.append(np.asarray(weight).copy())
            super().__init__(left, right, weight)

    monkeypatch.setattr(pack, 'ConvexCurve', CapturedConvexCurve)
    assert study._audit([path], frame, None)[0]['rows'] == 2
    np.testing.assert_array_equal(restored[0], [[0.], [1.]])


def test_grouped_multiyear_flow_verifies_blend_and_audits_convex_curves(tmp_path):
    import copy
    import json
    import dskit.pipeline.libs.predictive_cdf as pack
    config, frame = _hpo_fixture(tmp_path)
    c, e = config['study'], config['experiment']
    c['years'], c['development_end'] = [2017, 2018, 2019], 2018
    settings = {'components': 1, 'hidden': [3], 'epochs': 1, 'batch_size': 16,
                'seeds': [11], 'device': 'cpu', 'deterministic': True}
    c['models']['pooled_mlp'] = {
        'class': 'dskit.pipeline.libs.predictive_cdf:MixtureMLPCDF',
        'params': settings, 'calibrate': True, 'pooled': True, 'equivalence': 'endpoint'}
    c['comparison_references'] = ['reference', 'pooled_mlp']
    empirical = copy.deepcopy(c['models']['reference'])
    empirical['pooled'] = True
    scaled = {'class': 'dskit.pipeline.libs.predictive_cdf:ScaledEmpiricalCDF',
              'params': {'alpha': 10, 'floor': .02, 'knots': 21},
              'calibrate': True, 'pooled': True}
    blend = {'class': 'dskit.pipeline.libs.predictive_cdf:EmpiricalMLPBlendCDF',
             'params': {'mlp_weight': .25, 'condition_indices': [0, 2, 3],
                        'reference_index': 1, 'knots': 21, 'mlp': settings},
             'calibrate': True, 'pooled': True, 'equivalence': 'endpoint'}
    e['development_years'], e['label_cutoff'] = [2017, 2018], '2019-01-01'
    e['candidates'] = {'forest_a': empirical, 'ngboost_a': scaled, 'blend_a': blend}
    for key in ['axes', 'candidate_labels', 'screen_seed', 'final_seeds']:
        del e[key]
    e['max_candidates'] = 3
    e['candidate_groups'] = {name: [name+'_a'] for name in ['forest', 'ngboost', 'blend']}
    e['search_partitions'] = copy.deepcopy(e['candidate_groups'])
    e['evaluation_partitions'] = {'development': [2017, 2018], 'later': [2019]}
    study = pack.CDFHyperparameterStudy(config)
    provenance = {'fixture': 1}
    for partition in e['search_partitions']:
        study.run(frame, stage='search', partition=partition, provenance=provenance)
    selected = study.run(frame, stage='select', provenance=provenance)
    assert {'forest_a', 'ngboost_a', 'blend_a'}.issubset(selected['models'])
    for partition in e['evaluation_partitions']:
        study.run(frame, stage='evaluate', partition=partition, provenance=provenance)
    study.run(frame, stage='report', provenance=provenance)
    evidence = json.loads((tmp_path/'hpo/evaluate/later/equivalence.json').read_text())
    assert len(evidence) == 1
    assert evidence[0]['year'] == 2019 and evidence[0]['status'] == 'verified'
    convergence = json.loads((tmp_path/'hpo/report/convergence.json').read_text())
    assert any('blend_a' in row['file'] for row in convergence)


def test_torch_cdf_json_encoder_and_loss_seam_exists():
    assert hasattr(predictive_cdf, "TorchCDF"), "generic JSON Torch CDF missing"


def test_decision_hpo_ranks_local_score_not_global_crps(tmp_path):
    config, _ = _hpo_fixture(tmp_path)
    config["experiment"]["selection_metric"] = "decision_strike_brier"
    config["study"]["decision_context"] = "context"
    study = CDFHyperparameterStudy(config)
    rows = []
    for name, local, global_score in [("reference", .2, .2), ("candidate", .1, .4)]:
        for variant in ("raw", "calibrated"):
            rows.append(dict(unit="A", h=1, model=name, variant=variant,
                             crps=global_score, decision_strike_brier=local))
    rank = study._rank(pd.DataFrame(rows))
    assert rank[("candidate", "raw")] == pytest.approx(.5)


@pytest.mark.parametrize("kind", ["mlp", "gru", "lstm", "cnn"])
def test_torch_cdf_encoders_are_row_local_and_calibration_does_not_train(kind):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    sequence = {"sequence_indices": [[2], [1], [0]], "context_indices": [3]}
    encoder = {"mlp": {"kind": "mlp"},
               "gru": {"kind": "gru", **sequence, "hidden_size": 4, "num_layers": 1},
               "lstm": {"kind": "lstm", **sequence, "hidden_size": 4, "num_layers": 1},
               "cnn": {"kind": "cnn", **sequence, "channels": 3, "kernel_size": 2,
                       "dilations": [1, 2], "pooling": "last"}}[kind]
    losses = [{"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.},
              {"kind": "decision_log", "weight": .2}]
    x = np.random.default_rng(1).normal(size=(6, 4))
    y = np.linspace(-1, 1, 6)
    context = [{"identity": [str(i)], "thresholds": [-.5, .5], "weights": [.5, .5]}
               for i in range(6)]
    def fit(cal_y):
        model = predictive_cdf.TorchCDF(
            encoder=encoder, losses=losses, components=2, hidden=[4],
            epochs=2, batch_size=3, seeds=[7], device="cpu", deterministic=True)
        return model.fit_decision_context(context, context).fit(x, y, x, cal_y)
    model = fit(y)
    other = fit(y+100)
    np.testing.assert_allclose(model.curve(x).cdf([0]), other.curve(x).cdf([0]))
    expected = model.curve(x).cdf([-.3, .4])
    np.testing.assert_allclose(model.curve(x[::-1].copy()).cdf([-.3, .4])[::-1], expected, atol=1e-7)
    np.testing.assert_allclose(model.curve(x[:1]).cdf([-.3, .4]), expected[:1], atol=1e-7)
    report = model.loss_report(x, y, context)
    assert report["n"] == report["eligible_n"] == 6
    assert report["threshold_n"] == 12
    assert report["composite"] == pytest.approx(sum(
        term["mean"]*term["weight"] for term in report["terms"].values()))
    assert np.isfinite(report["composite"])
    # Genuine ordered sequence: flipping lag columns alters a fitted sequence forecast.
    if kind != "mlp":
        changed = x.copy()
        changed[:, :3] = changed[:, :3][:, ::-1]
        assert not np.allclose(model.curve(changed).cdf([0]), model.curve(x).cdf([0]))


def test_torch_loss_proper_scores_and_eligible_denominator():
    import torch
    y = torch.tensor([[0.], [9.]])
    logw, mu, sigma = torch.zeros((2, 1)), torch.zeros((2, 1), requires_grad=True), torch.ones((2, 1))
    context = {"thresholds": torch.zeros((2, 1)),
               "weights": torch.tensor([[1.], [0.]])}
    model = predictive_cdf.TorchCDF(
        encoder={"kind": "mlp"}, losses=[{"kind": "nll", "weight": .1},
                                       {"kind": "decision_brier", "weight": 2.},
                                       {"kind": "decision_log", "weight": 3.}],
        device="cpu")
    loss = model._objective_loss(y, logw, mu, sigma, torch.arange(2), context)
    nll = .5*np.log(2*np.pi)+81/4
    assert loss.item() == pytest.approx(.1*nll + 2*.25 + 3*np.log(2))
    loss.backward()
    assert torch.isfinite(mu.grad).all()
    assert mu.grad[0].item() != 0  # local score supplies an actual gradient


@pytest.mark.parametrize("mutation", [
    lambda e,terms: e.update(kind="transformer"),
    lambda e,terms: e.update(unknown=1),
    lambda e,terms: terms.append(dict(terms[0])),
    lambda e,terms: terms[0].update(weight=-1),
    lambda e,terms: terms[0].update(weight=float("nan")),
    lambda e,terms: terms[1].update(kind="unknown"),
])
def test_torch_cdf_refuses_invalid_json(mutation):
    encoder = {"kind": "mlp"}
    losses = [{"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}]
    mutation(encoder, losses)
    with pytest.raises(ValueError):
        predictive_cdf.TorchCDF(encoder=encoder, losses=losses)


def test_generic_decision_scores_count_excluded_and_accept_other_identity_shapes():
    scorer = predictive_cdf.DecisionRegionScores([
        {"identity": ["one"], "thresholds": [0.], "weights": [1.]},
        {"identity": ["two", "region"], "thresholds": [], "weights": []}])
    result = scorer.score(MixtureCurve([[1], [1]], [[0], [0]], [[1], [1]]), [0., 2.])
    assert result["decision_strike_brier"][0] == pytest.approx(.25)
    assert np.isnan(result["decision_strike_brier"][1])
    assert result["decision_strike_count"].tolist() == [1, 0]


def _decision_hpo_fixture(tmp_path):
    config, frame = _hpo_fixture(tmp_path)
    e, c = config["experiment"], config["study"]
    for key in ("final_seeds", "screen_seed", "candidate_labels", "axes"):
        e.pop(key)
    e["candidate_groups"] = e["search_partitions"]
    e["selection_metric"] = "decision_strike_brier"
    c["decision_context"] = "context"
    c["decision_acceptance"] = {"blocks": [1], "min_lower_bound": 0.,
                                "max_bias_increase": .01}
    e["candidates"]["candidate"] = {
        "class": "dskit.pipeline.libs.predictive_cdf:TorchCDF",
        "params": {"encoder": {"kind": "mlp"}, "losses": [
            {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}],
            "components": 1, "hidden": [3], "epochs": 1, "seeds": [11], "device": "cpu"},
        "calibrate": False}
    contexts = []
    for row in frame.itertuples():
        eligible = not row.date.endswith("01")
        contexts.append({"identity": [row.unit, row.date, row.expiry],
                         "thresholds": [-.3, .3] if eligible else [],
                         "weights": [.5, .5] if eligible else []})
    frame["context"] = contexts
    return config, frame


def test_decision_hpo_end_to_end_keeps_exclusions_and_telemetry(tmp_path):
    import json
    config, frame = _decision_hpo_fixture(tmp_path)
    study = CDFHyperparameterStudy(config)
    provenance = {"fixture": "causal"}
    study.run(frame, stage="search", partition="separate", provenance=provenance)
    chosen = study.run(frame, stage="select", provenance=provenance)
    assert chosen["selection_metric"] == "decision_strike_brier"
    rows = [json.loads(line) for line in
            (tmp_path/"hpo/selection/candidates.jsonl").read_text().splitlines()]
    assert {r["candidate"] for r in rows} == {"candidate"}
    assert sum(r["winner"] for r in rows) == 1 and all(r["n_features"] > 0 for r in rows)
    assert all(len(r["feature_names"]) == r["n_features"] for r in rows)
    for partition in ("development", "later"):
        study.run(frame, stage="evaluate", partition=partition, provenance=provenance)
    report = study.run(frame, stage="report", provenance=provenance)
    local = next(r for r in report["metrics"] if r["model"] == "candidate"
                 and r["metric"] == "decision_strike_brier")
    assert local["n"] == 8 and local["total_n"] == 10 and local["excluded_n"] == 2
    assert local["threshold_n"] == 16
    assert "candidate" in report["decision_acceptance"]
    counts = json.loads((tmp_path/"hpo/evaluate/later/counts.json").read_text())
    for band in ("training", "calibration", "validation"):
        values = counts[0]["candidate_losses"][band]
        assert values["composite"] > 0
        assert values["n"] > values["eligible_n"] > 0
        assert values["decision_skill_pct"] is not None
    assert "candidate_training_nll_by_seed" not in counts[0]
    flat = pd.read_csv(tmp_path/"hpo/evaluate/later"/ChronologicalCDFStudy.FOLD_LOSSES_FILE)
    assert set(flat.model) == {"candidate"} and flat.validation_composite.notna().all()
    assert (flat.epochs_run_by_seed.map(json.loads).map(len) == 1).all()
    scores = pd.read_parquet(tmp_path/"hpo/report/scores.parquet")
    scores.loc[scores.model == "candidate", ["crps", "tail_crps"]] *= 1000
    scores.loc[scores.model == "candidate", ["below_05", "above_95"]] = .99
    destination = tmp_path/"perturbed"
    destination.mkdir()
    altered = ChronologicalCDFStudy({
        **config["study"], "models": chosen["models"], "output": str(destination)})
    second = altered.summarize(scores, chosen["variants"])
    assert second["decision_acceptance"] == report["decision_acceptance"]



@pytest.mark.parametrize("defect", ["eligibility", "missing", "zero_reference"])
def test_decision_pairing_and_denominator_refuse(tmp_path, defect):
    config, frame = _decision_hpo_fixture(tmp_path)
    study = CDFHyperparameterStudy(config)
    expected = frame[frame.date.str.startswith("2017") & (frame.end < "2018-01-01")]
    rows = []
    for name in ("reference", "candidate"):
        for variant in ("raw", "calibrated"):
            for row in expected.itertuples():
                rows.append(dict(unit=row.unit, date=row.date, expiry=row.expiry,
                                 end=row.end, h=row.h, year=2017, model=name, variant=variant,
                                 crps=.5, decision_strike_brier=.2, decision_strike_count=2))
    scores = pd.DataFrame(rows)
    if defect == "eligibility":
        scores.loc[0, "decision_strike_count"] = 0
        scores.loc[0, "decision_strike_brier"] = np.nan
    elif defect == "missing":
        scores.loc[0, "decision_strike_brier"] = np.nan
    else:
        scores.loc[scores.model == "reference", "decision_strike_brier"] = 0
    with pytest.raises(ValueError):
        study._check_scores(scores, expected, ["reference", "candidate"])
        study._rank(scores)


@pytest.mark.parametrize("loss_kind", ["brier", "log"])
@pytest.mark.parametrize("threshold", [.7, -.7, .1])
@pytest.mark.parametrize("direction", [-1, 0, 1])
def test_decision_threshold_precision_at_equality_and_neighbors(threshold, direction, loss_kind):
    import torch
    y = np.nextafter(threshold, -np.inf if direction < 0 else np.inf) if direction else threshold
    scorer = predictive_cdf.DecisionRegionScores([
        {"identity": ["row"], "thresholds": [threshold], "weights": [1.]}])
    curve = MixtureCurve([[1]], [[threshold-1.2815515655446004]], [[1]])
    truth = float(y <= threshold)
    p = curve.cdf([[threshold]])[0, 0]
    score = scorer.score(curve, [y])
    assert score["decision_strike_brier"][0] == pytest.approx((p-truth)**2, abs=1e-12)
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=[
        {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}],
        device="cpu")
    model.fit_decision_context([{"identity": ["row"], "thresholds": [threshold],
                                 "weights": [1.]}], [])
    target = model._target_tensor(np.array([y]))
    context = model._training_context(np.zeros((1, 1)))
    loss_class = predictive_cdf._CDFDecisionBrier if loss_kind == "brier" else predictive_cdf._CDFDecisionLog
    values, eligible = loss_class(model.family).values(
        target, torch.zeros((1,1)), torch.tensor([[threshold-1.2815515655446004]]),
        torch.ones((1,1)), context)
    assert eligible.item()
    expected_loss = (p-truth)**2 if loss_kind == "brier" else -np.log(p if truth else 1-p)
    assert values.item() == pytest.approx(expected_loss, abs=1e-7)


@pytest.mark.parametrize("candidate_pooled,reference_pooled", [(True,False),(False,True)])
def test_torch_telemetry_reuses_configured_reference_population(
        tmp_path, candidate_pooled, reference_pooled):
    import json
    config, frame = _decision_hpo_fixture(tmp_path)
    c = config["study"]
    c["models"]["reference"]["pooled"] = reference_pooled
    candidate = config["experiment"]["candidates"]["candidate"]
    candidate["pooled"] = candidate_pooled
    # Reference order must not be an undeclared dependency.
    c["models"] = {"candidate": candidate, **c["models"]}
    frame.loc[frame.unit == "B", "y"] += 5
    study = ChronologicalCDFStudy(c)
    scores = study.run(frame)
    counts = json.loads((tmp_path/"unused/counts.json").read_text())
    for row in counts:
        actual = scores[(scores.unit==row["group"]) & (scores.year==row["year"])
                        & (scores.model=="reference") & (scores.variant=="raw")]
        report = row["candidate_losses"]["validation"]
        assert report["reference_decision_brier"] == pytest.approx(actual.decision_strike_brier.mean())
        if actual.decision_strike_brier.mean() == 0:
            assert report["decision_skill_pct"] is None
        else:
            candidate_rows = scores[(scores.unit==row["group"]) & (scores.year==row["year"])
                        & (scores.model=="candidate") & (scores.variant=="raw")]
            assert report["decision_skill_pct"] == pytest.approx(
                100*(1-candidate_rows.decision_strike_brier.mean()/actual.decision_strike_brier.mean()))


@pytest.mark.parametrize("defect", ["duplicate", "missing", "negative", "ragged", "width"])
def test_torch_gru_refuses_invalid_feature_partitions(defect):
    encoder = {"kind": "gru", "sequence_indices": [[2], [1], [0]],
               "context_indices": [3], "hidden_size": 4, "num_layers": 1}
    if defect == "duplicate":
        encoder["context_indices"] = [0, 3]
    elif defect == "missing":
        encoder["context_indices"] = []
    elif defect == "negative":
        encoder["sequence_indices"][0] = [-1]
    elif defect == "ragged":
        encoder["sequence_indices"][0] = [2, 4]
    else:
        encoder["hidden_size"] = 0
    with pytest.raises(ValueError):
        model = predictive_cdf.TorchCDF(encoder=encoder, losses=[
            {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}],
            device="cpu")
        model._build_module(4)


_SUBSET_LOSSES = [{"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}]
_SUBSET_GRU = {"kind": "gru", "sequence_indices": [[2], [1], [0]],
               "context_indices": [3], "hidden_size": 4, "num_layers": 1}


def _subset_fit(encoder, feature_indices, x, y):
    """Fit a one-seed CPU TorchCDF on the rows with the given subset (ADR-0224)."""
    context = [{"identity": [str(i)], "thresholds": [-.5, .5], "weights": [.5, .5]}
               for i in range(len(x))]
    extra = {} if feature_indices is None else {"feature_indices": feature_indices}
    model = predictive_cdf.TorchCDF(
        encoder=encoder, losses=_SUBSET_LOSSES, components=2, hidden=[4], epochs=2,
        batch_size=3, seeds=[7], device="cpu", deterministic=True, **extra)
    return model.fit_decision_context(context, context).fit(x, y, x, y)


@pytest.mark.parametrize("encoder, subset", [
    ({"kind": "mlp"}, [0, 2, 3]),
    # GRU positions are WITHIN the subset: the four kept columns, in subset order.
    (_SUBSET_GRU, [5, 3, 1, 0])])
def test_torch_cdf_feature_subset_ignores_excluded_columns_and_keeps_absent_digest(
        encoder, subset):
    pytest.importorskip("torch")
    x = np.random.default_rng(3).normal(size=(6, 6))
    y = np.linspace(-1, 1, 6)
    model = _subset_fit(encoder, subset, x, y)
    changed = x.copy()
    changed[:, [i for i in range(6) if i not in subset]] += 1000.
    np.testing.assert_array_equal(model.curve(x).cdf([-.3, .4]),
                                  model.curve(changed).cdf([-.3, .4]))
    assert model._equivalence_settings()["feature_indices"] == tuple(subset)
    full = _subset_fit(encoder, None, x[:, subset], y)
    assert "feature_indices" not in full._equivalence_settings()
    assert model._equivalence_state() != full._equivalence_state()
    # The subset is a column pick: the same columns fed whole give the same network.
    np.testing.assert_allclose(model.curve(x).cdf([-.3, .4]),
                               full.curve(x[:, subset]).cdf([-.3, .4]), atol=1e-7)


def test_torch_cdf_feature_subset_refuses_mixed_encoder_positions_and_bad_indices():
    pytest.importorskip("torch")
    x = np.random.default_rng(3).normal(size=(6, 6))
    y = np.linspace(-1, 1, 6)
    # Encoder positions read as raw columns (0..5) are not a partition of the 4 kept ones.
    raw = {**_SUBSET_GRU, "sequence_indices": [[5], [4], [3]], "context_indices": [0, 1, 2]}
    with pytest.raises(ValueError, match="within feature_indices"):
        _subset_fit(raw, [5, 3, 1, 0], x, y)
    with pytest.raises(ValueError, match="feature indices"):
        _subset_fit({"kind": "mlp"}, [0, 0], x, y)
    with pytest.raises(ValueError, match="feature indices outside input"):
        _subset_fit({"kind": "mlp"}, [0, 9], x, y)
    # The legacy left-tail penalty stays refused beside the subset (ADR-0236 lifts
    # the head refusal; a head column inside the subset is refused instead).
    with pytest.raises(ValueError, match="left_cdf_weight"):
        predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=_SUBSET_LOSSES,
                                feature_indices=[2, 3], device="cpu", left_cdf_weight=.5)
    with pytest.raises(ValueError, match="excluded from feature_indices"):
        predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=_SUBSET_LOSSES,
                                feature_indices=[2, 3], device="cpu", head_features=[3, 4])


@pytest.mark.parametrize("global_kind", ["nll", "crps"])
@pytest.mark.parametrize("local_kind", ["decision_brier", "decision_log", "wing_twcrps"])
def test_torch_composite_gradient_is_invariant_to_batch_eligibility(local_kind, global_kind):
    import torch
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=[
        {"kind": global_kind, "weight": .1}, {"kind": local_kind, "weight": 1.}],
        device="cpu")
    column = lambda *values: torch.tensor([[v] for v in values], dtype=torch.float64)
    context = {"thresholds": column(0., 0., 0., 0.), "weights": column(1., 0., 0., 0.),
               "lower": column(-.5, 0., 0., 0.), "upper": column(.5, 0., 0., 0.),
               "density": column(1., 0., 0., 0.)}
    def evaluate(partitions):
        mean = torch.tensor(0., requires_grad=True)
        total = mean*0
        for indices in partitions:
            ix = torch.tensor(indices)
            y = torch.zeros((len(ix), 1), dtype=torch.float64)
            logw, mu, sigma = torch.zeros_like(y), mean.expand_as(y), torch.ones_like(y)
            total = total + len(ix)/4*model._objective_loss(y, logw, mu, sigma, ix, context)
        total.backward()
        return total.item(), mean.grad.item()
    expected = evaluate([[0,1,2,3]])
    assert evaluate([[0],[1],[2],[3]]) == pytest.approx(expected)
    assert evaluate([[0,1],[2,3]]) == pytest.approx(expected)


@pytest.mark.parametrize("outcomes", [[0.], [[0.], [1.]], [0., float("nan")]])
def test_generic_decision_scorer_refuses_unpaired_outcomes(outcomes):
    scorer = predictive_cdf.DecisionRegionScores([
        {"identity": [str(i)], "thresholds": [0.], "weights": [1.]} for i in range(2)])
    with pytest.raises(ValueError, match="outcome"):
        scorer.score(MixtureCurve([[1],[1]], [[0],[0]], [[1],[1]]), outcomes)


def test_torch_loss_report_refuses_unpaired_feature_rows_before_prediction():
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=[
        {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}],
        device="cpu")
    context = [{"identity": [str(i)], "thresholds": [0.], "weights": [1.]} for i in range(2)]
    with pytest.raises(ValueError, match="paired"):
        model.loss_report(np.zeros((3, 1)), np.zeros(2), context)



# ---- ADR-0218: CRPS and condor-wing twCRPS ---------------------------------

_GAUSSIAN = {"kind": "gaussian"}
_STUDENT = {"kind": "student", "degrees": 5}


def _family(name, degrees=5):
    if name == "gaussian":
        return predictive_cdf._GaussianFamily(dict(_GAUSSIAN))
    return predictive_cdf._StudentFamily({"kind": "student", "degrees": degrees})


def _family_curve(name, w, m, s, degrees=5):
    if name == "gaussian":
        return MixtureCurve(w, m, s)
    return predictive_cdf.StudentMixtureCurve(w, m, s, degrees=degrees)


def _draw_mixture(rows=4, comps=3, seed=5):
    rng = np.random.default_rng(seed)
    w = rng.dirichlet(np.ones(comps), rows)
    m = rng.normal(0, 1.2, (rows, comps))
    s = np.exp(rng.uniform(np.log(.15), np.log(1.5), (rows, comps)))
    return w, m, s, rng.normal(0, 1.5, rows)


def _reference_cdf(name, w, m, s, degrees=5):
    from scipy.special import ndtr, stdtr

    def cdf(z):
        c = (z-m)/s
        return float((w*(ndtr(c) if name == "gaussian" else stdtr(degrees, c))).sum())
    return cdf


def _quad(function, lo, hi, knots=()):
    from scipy.integrate import quad
    if not hi > lo:
        return 0.
    inside = sorted(k for k in knots if lo < k < hi)
    return quad(function, lo, hi, points=inside or None, limit=500,
                epsabs=1e-13, epsrel=1e-12)[0]


def _reference_wing(name, w, m, s, y, segments):
    cdf = _reference_cdf(name, w, m, s)
    total = 0.
    for lo, hi, density in segments:
        cut = min(max(y, lo), hi)
        total += density*(_quad(lambda z: cdf(z)**2, lo, cut, m)
                          + _quad(lambda z: (1-cdf(z))**2, cut, hi, m))
    return total


def _reference_crps(name, w, m, s, y, degrees=5):
    cdf = _reference_cdf(name, w, m, s, degrees)
    return (_quad(lambda z: cdf(z)**2, -np.inf, y)
            + _quad(lambda z: (1-cdf(z))**2, y, np.inf))


def _wing_record(name, thresholds, intervals):
    n = len(thresholds)
    return {"identity": [name], "thresholds": thresholds,
            "weights": [1./n]*n if n else [], "intervals": intervals}


def _wing_context():
    return [
        _wing_record("a", [-1.2, -.8, .6, 1.], [[-1.2, -.8], [.6, 1.]]),
        _wing_record("b", [-1.5, -1., -.7, .5, .9, 1.4],
                     [[-1.5, -1.], [-1., -.7], [.5, .9], [.9, 1.4]]),
        _wing_record("c", [-2., -1.5, -1., .4, .8],
                     [[-2., -1.], [-1.5, -1.], [.4, .8]]),
        _wing_record("null", [], []),
    ]


# Hand-derived from the records above: each side's union carries mass 1/2,
# uniform on that union, so density = 1/(2 * union length).
_WING_SEGMENTS = [
    [(-1.2, -.8, 1.25), (.6, 1., 1.25)],
    [(-1.5, -.7, .625), (.5, 1.4, .5/.9)],
    [(-2., -1., .5), (.4, .8, 1.25)],
    [],
]


def _torch_context(scorer):
    import torch
    lower, upper, density, _ = scorer.segment_arrays()
    thresholds, weights, _ = scorer.arrays()
    return {key: torch.as_tensor(value, dtype=torch.float64) for key, value in
            dict(lower=lower, upper=upper, density=density,
                 thresholds=thresholds, weights=weights).items()}


def test_wing_vocabulary_has_one_owner_and_matches_scorer_outputs():
    owner = predictive_cdf.DecisionRegionScores
    scorer = owner(_wing_context())
    curve = MixtureCurve(*[a[:4] for a in _draw_mixture(4)[:3]])
    produced = {*scorer.score(curve, np.zeros(4)), *scorer.wing_score(curve, np.zeros(4))}
    assert produced == {*owner.METRIC_COUNTS, *owner.METRIC_COUNTS.values()}
    assert set(owner.PROPER_METRICS) <= set(owner.METRIC_COUNTS)
    assert set(owner.WING_METRICS) <= set(owner.PROPER_METRICS)
    assert "decision_strike_brier" in owner.PROPER_METRICS
    assert set(scorer.wing_score(curve, np.zeros(4))) == {
        *owner.WING_METRICS, *(owner.METRIC_COUNTS[m] for m in owner.WING_METRICS)}


def test_wing_groups_split_by_side_of_zero_and_refuse_straddling_intervals():
    owner = predictive_cdf.DecisionRegionScores
    lower, upper = owner.wing_groups([[-2., -1.], [.5, 1.], [-1., 0.], [0., .2]])
    assert lower == [[-2., -1.], [-1., 0.]] and upper == [[.5, 1.], [0., .2]]
    assert owner.wing_groups([]) == [[], []]
    with pytest.raises(ValueError, match="straddl"):
        owner.wing_groups([[-1., 1.]])


def test_segments_from_groups_unions_each_group_and_splits_mass_evenly():
    owner = predictive_cdf.DecisionRegionScores
    got = owner.segments_from_groups([[[-2., -1.], [-1.5, -1.], [-1., -.5]], [[.4, .8]]])
    assert got == [[-2., -.5, pytest.approx(1/(2*1.5))], [.4, .8, pytest.approx(1/(2*.4))]]
    assert sum(d*(hi-lo) for lo, hi, d in got) == pytest.approx(1.)
    assert owner.segments_from_groups([[], [[.4, .8]]]) == [[.4, .8, pytest.approx(2.5)]]
    assert owner.segments_from_groups([]) == [] == owner.segments_from_groups([[], []])
    touching = owner.segments_from_groups([[[0., 1.]], [[1., 2.]]])
    assert [row[:2] for row in touching] == [[0., 1.], [1., 2.]]
    with pytest.raises(ValueError, match="overlap"):
        owner.segments_from_groups([[[0., 1.]], [[.9, 2.]]])


@pytest.mark.parametrize("mutate,match", [
    (lambda r: r.pop("intervals"), "intervals"),
    (lambda r: r.update(thresholds=[], weights=[]), "need listed thresholds"),
    (lambda r: r.update(intervals=[[-1.2, .6]]), "straddl"),
    (lambda r: r.update(intervals=[[-1.2, -.79]]), "listed threshold"),
    (lambda r: r.update(intervals=[[-.8, -1.2]]), "invalid"),
    (lambda r: r.update(intervals=[[-1.2, float("nan")]]), "invalid"),
    (lambda r: r.update(intervals=[[-1.2]]), "invalid"),
])
def test_wing_consumers_refuse_bad_intervals_but_other_uses_stay_valid(mutate, match):
    record = _wing_context()[0]
    mutate(record)
    scorer = predictive_cdf.DecisionRegionScores([record])
    scorer.arrays()
    curve = MixtureCurve([[1.]], [[0.]], [[1.]])
    if record.get("thresholds"):
        scorer.score(curve, [0.])
    with pytest.raises(ValueError, match=match):
        scorer.segment_arrays()
    with pytest.raises(ValueError, match=match):
        scorer.wing_score(curve, [0.])


def test_segment_arrays_derive_from_intervals_without_mutating_contexts():
    context = _wing_context()
    before = copy.deepcopy(context)
    lower, upper, density, counts = predictive_cdf.DecisionRegionScores(context).segment_arrays()
    assert context == before
    assert counts.tolist() == [2, 2, 2, 0] and lower.shape == (4, 2)
    for row, expected in enumerate(_WING_SEGMENTS):
        for column, (lo, hi, d) in enumerate(expected):
            assert (lower[row, column], upper[row, column]) == (lo, hi)
            assert density[row, column] == pytest.approx(d)
        assert (density[row, len(expected):] == 0).all()
        assert (upper-lower)[row, len(expected):].tolist() == [0.]*(2-len(expected))
        assert (density*(upper-lower)).sum(1)[row] == pytest.approx(1. if expected else 0.)


def test_a_record_with_thresholds_and_no_intervals_is_a_legal_null_wing_that_still_scores_strikes():
    record = _wing_record("t", [-1.2, .6], [])  # two strikes straddling zero: no wing
    scorer = predictive_cdf.DecisionRegionScores([_wing_context()[0], record, _wing_context()[3]])
    lower, upper, density, counts = scorer.segment_arrays()
    assert counts.tolist() == [2, 0, 0] and lower.shape == (3, 2)
    assert (lower[1:] == 0).all() and (upper[1:] == 0).all() and (density[1:] == 0).all()
    curve = MixtureCurve([[1.]]*3, [[0.]]*3, [[1.]]*3)
    wing = scorer.wing_score(curve, [0., 0., 0.])
    assert np.isfinite(wing["decision_wing_twcrps"][0]) and np.isnan(wing["decision_wing_twcrps"][1:]).all()
    assert wing["decision_wing_segment_count"].tolist() == [2, 0, 0]
    brier = scorer.score(curve, [0., 0., 0.])
    assert np.isfinite(brier["decision_strike_brier"][:2]).all() and np.isnan(brier["decision_strike_brier"][2])
    assert brier["decision_strike_count"].tolist() == [4, 2, 0]


def test_intervals_without_thresholds_stay_refused_and_empty_intervals_need_the_key():
    scorer = predictive_cdf.DecisionRegionScores([_wing_record("i", [], [[-1.2, -.8]])])
    with pytest.raises(ValueError, match="need listed thresholds"):
        scorer.segment_arrays()
    bare = {k: v for k, v in _wing_record("t", [-1.2, .6], []).items() if k != "intervals"}
    with pytest.raises(ValueError, match="missing"):
        predictive_cdf.DecisionRegionScores([bare]).segment_arrays()


def test_all_null_context_pads_to_one_empty_segment_and_scores_nan():
    scorer = predictive_cdf.DecisionRegionScores([_wing_record("n", [], [])])
    lower, upper, density, counts = scorer.segment_arrays()
    assert lower.shape == (1, 1) and counts.tolist() == [0]
    result = scorer.wing_score(MixtureCurve([[1.]], [[0.]], [[1.]]), [0.])
    assert np.isnan(result["decision_wing_twcrps"]).all()
    assert result["decision_wing_segment_count"].tolist() == [0]


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_wing_twcrps_matches_quadrature_scorer_and_sample_rule(name):
    torch = pytest.importorskip("torch")
    from dskit.pipeline.distribution_scores import SampleDistribution, ThresholdWeightedCrps
    w, m, s, y = _draw_mixture(rows=4)
    scorer = predictive_cdf.DecisionRegionScores(_wing_context())
    curve = _family_curve(name, w, m, s)
    got = scorer.wing_score(curve, y)
    assert got["decision_wing_segment_count"].tolist() == [2, 2, 2, 0]
    assert np.isnan(got["decision_wing_twcrps"][3])
    value = got["decision_wing_twcrps"][:3]
    reference = [_reference_wing(name, w[i], m[i], s[i], y[i], _WING_SEGMENTS[i])
                 for i in range(3)]
    np.testing.assert_allclose(value, reference, rtol=0, atol=1e-10)
    # Torch term and evaluation-side scorer are one quantity on one CDF.
    family = _family(name)
    term = predictive_cdf._CDFWingTwCRPS(family)
    tensors = [torch.tensor(a, dtype=torch.float64) for a in (y[:, None], np.log(w), m, s)]
    values, eligible = term.values(*tensors, _torch_context(scorer))
    assert eligible.tolist() == [True, True, True, False]
    np.testing.assert_allclose(values.numpy()[:3], value, rtol=0, atol=1e-10)
    # The sample-set twCRPS on the same curve's midpoint quantiles agrees.
    quantiles = curve.quantile((np.arange(20000)+.5)/20000)
    for i in range(3):
        sample = sum(d*ThresholdWeightedCrps([[lo, hi]]).score(
            SampleDistribution(quantiles[i]), y[i]) for lo, hi, d in _WING_SEGMENTS[i])
        assert value[i] == pytest.approx(sample, abs=1e-6)


# Measured at pin time against scipy quad (200 mixtures): Gaussian 1e-15,
# Student nu=3 8e-7, nu=5 2e-8, nu=8 9e-11 worst relative error.
@pytest.mark.parametrize("name,degrees,rtol", [
    ("gaussian", 5, 1e-12), ("student", 3, 1e-5), ("student", 5, 2e-7), ("student", 8, 1e-8)])
def test_crps_matches_quadrature_and_evaluation_side_crps(name, degrees, rtol):
    torch = pytest.importorskip("torch")
    from dskit.pipeline.distribution_scores import Crps, SampleDistribution
    w, m, s, y = _draw_mixture(rows=4, comps=4, seed=8)
    y[0] = m[0, 0]  # at a component mean: the diagonal/kink case
    tensors = [torch.tensor(a, dtype=torch.float64) for a in (y[:, None], np.log(w), m, s)]
    got = _family(name, degrees).crps(*tensors).numpy()
    reference = [_reference_crps(name, w[i], m[i], s[i], y[i], degrees) for i in range(len(y))]
    np.testing.assert_allclose(got, reference, rtol=rtol, atol=0)
    quantiles = _family_curve(name, w, m, s, degrees).quantile((np.arange(20000)+.5)/20000)
    sample = [Crps().score(SampleDistribution(quantiles[i]), y[i]) for i in range(len(y))]
    np.testing.assert_allclose(got, sample, rtol=0, atol=2e-5)


@pytest.mark.parametrize("degrees", [3, 4, 5, 8, 9, 30, 31])
def test_student_cdf_series_matches_scipy_and_gradient_is_the_density(degrees):
    torch = pytest.importorskip("torch")
    from scipy.special import stdtr
    from scipy.stats import t as student
    family = _family("student", degrees)
    t = np.r_[-np.logspace(-3, 8, 300)[::-1], 0., np.logspace(-3, 8, 300)]
    got = family.standard_cdf(torch.tensor(t, dtype=torch.float64)).numpy()
    want = stdtr(degrees, t)
    assert np.max(np.abs(got-want)) <= 1e-14
    lower = t < 0
    assert np.max(np.abs(got[lower]-want[lower])/want[lower]) <= 1e-9
    grid = np.r_[np.linspace(-40, 40, 321), 0., -np.sqrt(degrees), np.sqrt(degrees)]
    x = torch.tensor(grid, dtype=torch.float64, requires_grad=True)
    family.standard_cdf(x).sum().backward()
    np.testing.assert_allclose(x.grad.numpy(), student.pdf(grid, degrees),
                               rtol=1e-9, atol=1e-14)
    log_pdf = family.standard_log_pdf(torch.tensor(grid, dtype=torch.float64)).numpy()
    np.testing.assert_allclose(log_pdf, student.logpdf(grid, degrees), rtol=1e-12)
    log_cdf = family.standard_log_cdf(torch.tensor(t, dtype=torch.float64)).numpy()
    np.testing.assert_allclose(log_cdf, np.log(want), rtol=1e-9, atol=1e-13)


def test_gaussian_family_keeps_the_legacy_density_and_cdf_expressions():
    torch = pytest.importorskip("torch")
    import math
    y = torch.tensor([[.3], [-1.]], dtype=torch.float64)
    mu = torch.tensor([[0., .5], [.2, -.4]], dtype=torch.float64)
    sigma = torch.tensor([[1., 2.], [.5, 1.5]], dtype=torch.float64)
    legacy = -.5*((y-mu)/sigma)**2 - sigma.log() - .5*math.log(2*math.pi)
    family = _family("gaussian")
    assert torch.equal(family.log_density(y, mu, sigma), legacy)
    model = MixtureMLPCDF(device="cpu")
    assert torch.equal(model._logp(y, mu, sigma), legacy)
    t = torch.linspace(-3, 3, 7, dtype=torch.float64)
    assert torch.equal(family.standard_cdf(t), torch.special.ndtr(t))
    assert torch.equal(family.standard_log_cdf(t), torch.special.log_ndtr(t))


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_node_constant_is_one_owner_for_training_and_evaluation(name, monkeypatch):
    torch = pytest.importorskip("torch")
    w, m, s, y = _draw_mixture(rows=3)
    scorer = predictive_cdf.DecisionRegionScores(_wing_context()[:3])
    curve = _family_curve(name, w, m, s)
    tensors = [torch.tensor(a, dtype=torch.float64) for a in (y[:, None], np.log(w), m, s)]

    def both():
        term = predictive_cdf._CDFWingTwCRPS(_family(name))
        values, _ = term.values(*tensors, _torch_context(scorer))
        return values.numpy(), scorer.wing_score(curve, y)["decision_wing_twcrps"]

    fine = both()
    np.testing.assert_allclose(*fine, rtol=0, atol=1e-10)
    monkeypatch.setattr(predictive_cdf, "_QUADRATURE_NODES", 1)
    coarse = both()
    np.testing.assert_allclose(*coarse, rtol=0, atol=1e-10)
    assert np.max(np.abs(coarse[0]-fine[0])) > 1e-6
    nodes, weights = predictive_cdf._gauss_legendre(5)
    assert len(nodes) == len(weights) == 5 and weights.sum() == pytest.approx(2.)
    nodes[:] = 0.
    assert predictive_cdf._gauss_legendre(5)[0].any()


def test_grid_curve_wing_integral_is_exact_for_piecewise_linear_and_atoms():
    uniform = GridCurve([[0., 1.]], [[0., 1.]])
    # y inside: int_.2^.3 z^2 + int_.3^.7 (1-z)^2
    inside = (.3**3-.2**3)/3 + ((1-.3)**3-(1-.7)**3)/3
    got = uniform._segment_integrals(np.array([[.2]]), np.array([[.7]]), np.array([.3]))
    assert got[0, 0] == pytest.approx(inside, abs=1e-15)
    atom = GridCurve([[0., .5, .5, 1.]], [[0., 0., 1., 1.]])
    assert atom._segment_integrals(
        np.array([[.2]]), np.array([[.8]]), np.array([.6]))[0, 0] == pytest.approx(.1)
    # y outside the segment on either side; zero-width padding contributes nothing.
    left = uniform._segment_integrals(np.array([[.2, 0.]]), np.array([[.7, 0.]]), np.array([-1.]))
    assert left[0].tolist() == [pytest.approx(((1-.2)**3-(1-.7)**3)/3), 0.]
    right = uniform._segment_integrals(np.array([[.2]]), np.array([[.7]]), np.array([5.]))
    assert right[0, 0] == pytest.approx((.7**3-.2**3)/3)
    kinked = GridCurve([[-1., 0., 2.]], [[0., .25, 1.]])
    got = kinked._segment_integrals(np.array([[-.5]]), np.array([[1.5]]), np.array([.5]))[0, 0]
    cdf = lambda z: float(np.interp(z, [-1., 0., 2.], [0., .25, 1.]))
    reference = (_quad(lambda z: cdf(z)**2, -.5, .5, [0.])
                 + _quad(lambda z: (1-cdf(z))**2, .5, 1.5, [0.]))
    assert got == pytest.approx(reference, abs=1e-12)


# Measured at pin time: segment/scale 200 gives worst abs error 5e-9 (Gaussian)
# and 1e-10 (Student); at 1000 it is 8e-6. Standardized wings are far wider
# than min_scale allows, so training sits many orders below these bounds.
@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_wing_twcrps_stays_accurate_for_components_narrow_against_the_segment(name):
    torch = pytest.importorskip("torch")
    rng = np.random.default_rng(1)
    term = predictive_cdf._CDFWingTwCRPS(_family(name))
    context = {"lower": torch.tensor([[-10.]]), "upper": torch.tensor([[0.]]),
               "density": torch.tensor([[1.]])}
    for _ in range(6):
        w, m = rng.dirichlet(np.ones(3)), rng.uniform(-11, 1, 3)
        s, y = np.r_[.05, rng.uniform(.05, 2, 2)], rng.uniform(-11, 1)
        got = term.values(
            torch.tensor([[y]], dtype=torch.float64), torch.tensor(np.log(w))[None],
            torch.tensor(m)[None], torch.tensor(s)[None], context)[0].item()
        want = _reference_wing(name, w, m, s, y, [(-10., 0., 1.)])
        assert abs(got-want) <= 5e-8


def _dense_wing(curve, lower, upper, y, points=200_000):
    """Midpoint-rule reference, valid for any curve with a rowwise cdf."""
    out = np.zeros(len(y))
    for i in range(len(y)):
        cut = min(max(y[i], lower), upper)
        for lo, hi, left in ((lower, cut, True), (cut, upper, False)):
            if hi <= lo:
                continue
            z = lo + (np.arange(points)+.5)*(hi-lo)/points
            f = np.interp(z, *curve_grid(curve, i, lo, hi))
            out[i] += ((f if left else 1-f)**2).mean()*(hi-lo)
    return out


def curve_grid(curve, row, lo, hi, points=400_001):
    z = np.linspace(lo, hi, points)
    queries = np.broadcast_to(z, (len(curve.cdf([[0.]])), points))
    return z, curve.cdf(queries)[row]


def test_other_curves_use_documented_gauss_legendre_with_bounded_error():
    w, m, s, y = _draw_mixture(rows=3)
    base = MixtureCurve(w, m, s)
    other = MixtureCurve(w[::-1].copy(), m[::-1].copy(), s[::-1].copy())
    pit = np.array([.05, .2, .35, .5, .65, .9])
    curves = {"convex": ConvexCurve(base, other, .3),
              "calibrated": CalibratedCurve(base, pit, 5),
              "beta": predictive_cdf.BetaTransformedCurve(base, 1.7, .8)}
    lower, upper = np.full((3, 1), -2.), np.full((3, 1), -.4)
    for name, curve in curves.items():
        got = curve._segment_integrals(lower, upper, y)[:, 0]
        want = _dense_wing(curve, -2., -.4, y)
        np.testing.assert_allclose(got, want, rtol=1e-3, err_msg=name)


def test_grid_curve_wing_integral_matches_a_dense_rule_on_random_curves():
    rng = np.random.default_rng(4)
    values = np.sort(rng.normal(size=(4, 7)), 1)
    values[1, 3] = values[1, 4]  # an atom
    probabilities = np.sort(rng.uniform(size=(4, 7)), 1)
    probabilities[:, 0], probabilities[:, -1] = 0., 1.
    curve = GridCurve(values, probabilities)
    y = rng.normal(size=4)
    got = curve._segment_integrals(np.full((4, 1), -1.5), np.full((4, 1), .9), y)[:, 0]
    want = _dense_wing(curve, -1.5, .9, y)
    np.testing.assert_allclose(got, want, rtol=1e-5)


def _force_row_loop(*args):
    raise FloatingPointError("force the row loop")


def _wing_query(rng, rows=40, knots=41, segments=3, atoms=False):
    values = np.sort(rng.standard_normal((rows, knots)), 1)
    if atoms:
        values = np.sort(np.round(values, 1), 1)
    probabilities = np.sort(rng.random((rows, knots)), 1)
    probabilities[:, 0], probabilities[:, -1] = 0., 1.
    lower = rng.standard_normal((rows, segments))*2
    upper = lower + rng.random((rows, segments))*3
    lower[::7, -1] = upper[::7, -1] = 0.  # zero-width padding
    on_knots = np.arange(rows)[:, None], rng.integers(0, knots, (rows, segments))
    lower[::2], upper[1::2] = values[on_knots][::2], values[on_knots][1::2]  # bounds on knots
    upper = np.maximum(upper, lower)
    y = rng.standard_normal(rows)
    y[::5] = lower[::5, 0]  # outcome on a bound
    return GridCurve(values, probabilities), lower, upper, y


@pytest.mark.parametrize("atoms", [False, True])
def test_grid_curve_wing_integral_is_bit_identical_to_its_row_loop(monkeypatch, atoms):
    curve, lower, upper, y = _wing_query(np.random.default_rng(9), atoms=atoms)
    blocked = curve._segment_integrals(lower, upper, y)
    monkeypatch.setattr(GridCurve, "_block_integrals", staticmethod(_force_row_loop),
                        raising=False)
    looped = curve._segment_integrals(lower, upper, y)
    assert blocked.tobytes() == looped.tobytes() and blocked.any()


def test_grid_curve_wing_integral_reports_floating_point_events_per_segment():
    curve, lower, upper, y = _wing_query(np.random.default_rng(3), rows=4)
    upper[1, 0] = np.inf
    with np.errstate(all="raise"), pytest.raises(FloatingPointError):
        curve._segment_integrals(lower, upper, y)
    with pytest.warns(RuntimeWarning):
        curve._segment_integrals(lower, upper, y)


def test_horizon_empirical_cdf_compares_object_keys_with_equality():
    x = np.empty((4, 2), dtype=object)
    x[:, 0], x[:, 1] = [1, 2, pd.NA, 1], 1.
    with pytest.raises(TypeError, match="NA"):
        HorizonEmpiricalCDF(0, 1, 3).fit(x, np.arange(1., 5.), None, None)


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_wing_and_crps_gradients_match_finite_differences(name):
    torch = pytest.importorskip("torch")
    w, m, s, y = _draw_mixture(rows=2, comps=2, seed=2)
    family = _family(name)
    scorer = predictive_cdf.DecisionRegionScores(_wing_context()[:2])
    context = _torch_context(scorer)
    yy = torch.tensor(y[:, None], dtype=torch.float64)
    inputs = [torch.tensor(a, dtype=torch.float64, requires_grad=True)
              for a in (np.log(w), m, s)]
    wing = predictive_cdf._CDFWingTwCRPS(family)
    assert torch.autograd.gradcheck(
        lambda logw, mu, sigma: wing.values(yy, logw, mu, sigma, context)[0],
        inputs, eps=1e-6, atol=1e-6, rtol=1e-5)
    assert torch.autograd.gradcheck(
        lambda logw, mu, sigma: family.crps(yy, logw, mu, sigma), inputs,
        eps=1e-6, atol=1e-6, rtol=1e-5)


def test_losses_registry_adds_crps_and_wing_with_declared_scopes():
    registry = predictive_cdf.TorchCDF._LOSSES
    assert {"nll", "crps", "decision_brier", "decision_log", "wing_twcrps"} <= set(registry)
    assert {k: registry[k].scope for k in registry} == {
        "nll": "global", "crps": "global", "decision_brier": "local",
        "decision_log": "local", "wing_twcrps": "local", "tail_crps": "local"}
    assert registry["wing_twcrps"].context_keys == ("lower", "upper", "density")
    assert registry["tail_crps"].context_keys == registry["wing_twcrps"].context_keys
    assert registry["decision_brier"].context_keys == ("thresholds", "weights")
    assert registry["nll"].context_keys == () == registry["crps"].context_keys


@pytest.mark.parametrize("losses", [
    [{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": .5}],
    [{"kind": "crps", "weight": 1.}, {"kind": "decision_log", "weight": .5}],
    [{"kind": "nll", "weight": 1.}, {"kind": "crps", "weight": 1.},
     {"kind": "decision_brier", "weight": .5}, {"kind": "wing_twcrps", "weight": .5}],
])
def test_torch_cdf_requires_one_global_and_one_local_term_not_a_named_nll(losses):
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu")
    assert [t["kind"] for t in model.loss_config] == [t["kind"] for t in losses]


@pytest.mark.parametrize("losses", [
    [{"kind": "nll", "weight": 1.}, {"kind": "crps", "weight": 1.}],
    [{"kind": "decision_brier", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.}],
    [{"kind": "wing_twcrps", "weight": 1.}],
    [{"kind": "nll", "weight": 1.}, {"kind": "wing_twcrps", "weight": 0.}],
    [{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.},
     {"kind": "wing_twcrps", "weight": 1.}],
    [{"kind": "crps", "weight": 1., "lambda": 2}, {"kind": "wing_twcrps", "weight": 1.}],
])
def test_torch_cdf_refuses_missing_scope_zero_weight_duplicates_and_extra_keys(losses):
    with pytest.raises(ValueError, match="composite loss"):
        predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu")


@pytest.mark.parametrize("family", [
    {"kind": "student"}, {"kind": "student", "degrees": 2},
    {"kind": "student", "degrees": 5.}, {"kind": "student", "degrees": 5.5},
    {"kind": "student", "degrees": True}, {"kind": "student", "degrees": "5"},
    {"kind": "gaussian", "degrees": 5}, {"kind": "cauchy"}, {}, "student", [],
])
def test_torch_cdf_family_is_default_deny(family):
    with pytest.raises(ValueError, match="family"):
        predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, family=family, losses=[
            {"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.}],
            device="cpu")


def test_torch_cdf_family_selects_curve_and_keeps_default_state_unchanged():
    losses = [{"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.}]
    default = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu")
    named = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu",
                                    family=dict(_GAUSSIAN))
    student = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu",
                                      family=dict(_STUDENT))
    assert default.family_config is None and named.family_config == _GAUSSIAN
    assert student.family_config == _STUDENT
    args = ([[1.]], [[0.]], [[1.]])
    assert type(default._curve(*args)) is MixtureCurve
    assert type(named._curve(*args)) is MixtureCurve
    curve = student._curve(*args)
    assert type(curve) is predictive_cdf.StudentMixtureCurve and curve.degrees == 5
    # Digest settings: byte-identical to the legacy literal unless a family is configured.
    assert default._equivalence_settings() == {
        "components": 3, "hidden": (32, 32), "epochs": 20, "batch_size": 1024,
        "seeds": [11, 29], "device": "cpu", "learning_rate": .001,
        "weight_decay": .01, "min_scale": .1, "activation": "tanh", "dropout": 0.,
        "head_features": (), "deterministic": False}
    assert "family" not in default._equivalence_settings()
    assert named._equivalence_settings()["family"] == _GAUSSIAN
    assert student._equivalence_settings()["family"] == _STUDENT
    for model in (default, named, student):
        model.losses = []  # unfitted: the research state only adds the configuration
    assert "family" not in default._research_state()
    assert student._research_state()["family"] == _STUDENT
    assert MixtureMLPCDF(device="cpu")._equivalence_settings() == default._equivalence_settings()


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_wing_term_null_rows_add_only_global_terms_and_keep_lambda_undiluted(name):
    torch = pytest.importorskip("torch")
    family_config = dict(_GAUSSIAN if name == "gaussian" else _STUDENT)
    model = predictive_cdf.TorchCDF(
        encoder={"kind": "mlp"}, family=family_config, device="cpu",
        losses=[{"kind": "crps", "weight": .7}, {"kind": "wing_twcrps", "weight": .3}])
    context = _wing_context()
    model.fit_decision_context(context, context)
    training = model._training_context(np.zeros((4, 1)))
    w, m, s, y = _draw_mixture(rows=4)
    tensors = [torch.tensor(a, dtype=torch.float64) for a in (y[:, None], np.log(w), m, s)]
    family = _family(name)
    crps = family.crps(*tensors).numpy()
    wing = np.array([_reference_wing(name, w[i], m[i], s[i], y[i], _WING_SEGMENTS[i])
                     for i in range(3)])
    # A minibatch of {eligible row 0, null row 3}: lambda is scaled by N/|E|, never by batch.
    ix = torch.tensor([0, 3])
    batch = [t[ix] for t in tensors]
    got = model._objective_loss(*batch, ix, training).item()
    expected = .7*crps[[0, 3]].mean() + .3*wing[0]/2*4/3
    assert got == pytest.approx(expected, rel=1e-6)
    # An all-null batch contributes the global term only.
    null_only = model._objective_loss(*[t[[3]] for t in tensors], torch.tensor([3]), training)
    assert null_only.item() == pytest.approx(.7*crps[3], rel=1e-9)


def test_wing_term_refuses_missing_intervals_when_the_context_is_attached():
    model = predictive_cdf.TorchCDF(
        encoder={"kind": "mlp"}, device="cpu",
        losses=[{"kind": "nll", "weight": 1.}, {"kind": "wing_twcrps", "weight": .5}])
    good = _wing_context()
    bare = [{k: v for k, v in r.items() if k != "intervals"} for r in good]
    with pytest.raises(ValueError, match="intervals"):
        model.fit_decision_context(bare, good)
    with pytest.raises(ValueError, match="intervals"):
        model.fit_decision_context(good, bare)
    straddle = copy.deepcopy(good)
    straddle[0]["intervals"] = [[-1.2, .6]]
    with pytest.raises(ValueError, match="straddl"):
        model.fit_decision_context(straddle, good)
    model.fit_decision_context(good, good)
    model._training_context(np.zeros((4, 1)))
    with pytest.raises(ValueError, match="no eligible training rows for wing_twcrps"):
        model.fit_decision_context([good[3]], [good[3]])
        model._training_context(np.zeros((1, 1)))
    # Without a wing term the same bare contexts remain valid.
    plain = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, device="cpu", losses=[
        {"kind": "nll", "weight": 1.}, {"kind": "decision_brier", "weight": 1.}])
    plain.fit_decision_context(bare, bare)
    plain._training_context(np.zeros((4, 1)))


@pytest.mark.parametrize("name", ["gaussian", "student"])
@pytest.mark.parametrize("kind", ["nll", "crps", "decision_brier", "decision_log", "wing_twcrps"])
def test_every_family_and_term_has_finite_gradients_and_independent_reference(name, kind):
    torch = pytest.importorskip("torch")
    from scipy.stats import norm, t as student
    w, m, s, y = _draw_mixture(rows=3)
    family = _family(name)
    scorer = predictive_cdf.DecisionRegionScores(_wing_context()[:3])
    context = _torch_context(scorer)
    mu = torch.tensor(m, dtype=torch.float64, requires_grad=True)
    sigma = torch.tensor(s, dtype=torch.float64, requires_grad=True)
    logw = torch.tensor(np.log(w), dtype=torch.float64, requires_grad=True)
    term = predictive_cdf.TorchCDF._LOSSES[kind](family)
    values, eligible = term.values(torch.tensor(y[:, None]), logw, mu, sigma, context)
    assert eligible.tolist() == [True]*3
    values.sum().backward()
    assert all(torch.isfinite(t.grad).all() and t.grad.abs().sum() > 0
               for t in (mu, sigma, logw))
    dist = norm if name == "gaussian" else student(5)
    cdf = lambda z: (w[:, None, :]*(dist.cdf((np.asarray(z)[:, :, None]-m[:, None, :])
                                              / s[:, None, :]))).sum(2)
    if kind == "nll":
        pdf = (w*dist.pdf((y[:, None]-m)/s)/s).sum(1)
        want = -np.log(pdf)
    elif kind == "crps":
        want = [_reference_crps(name, w[i], m[i], s[i], y[i]) for i in range(3)]
    elif kind == "wing_twcrps":
        want = [_reference_wing(name, w[i], m[i], s[i], y[i], _WING_SEGMENTS[i])
                for i in range(3)]
    else:
        thresholds, weights, _ = scorer.arrays()
        p = cdf(thresholds)
        truth = (y[:, None] <= thresholds)
        want = (((p-truth)**2*weights).sum(1) if kind == "decision_brier" else
                -((np.where(truth, np.log(p), np.log(1-p)))*weights).sum(1))
    np.testing.assert_allclose(values.detach().numpy(), want, rtol=1e-7, atol=1e-9)


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_torch_cdf_wing_and_crps_train_report_and_curve_end_to_end(name):
    torch = pytest.importorskip("torch")
    family = dict(_GAUSSIAN if name == "gaussian" else _STUDENT)
    context = _wing_context() + _wing_context()
    for i, record in enumerate(context):
        record["identity"] = [str(i)]
    x = np.random.default_rng(1).normal(size=(8, 3))
    y = np.linspace(-1.5, 1.5, 8)
    model = predictive_cdf.TorchCDF(
        encoder={"kind": "mlp"}, family=family, components=2, hidden=[4], epochs=2,
        batch_size=4, seeds=[3], device="cpu", deterministic=True,
        losses=[{"kind": "crps", "weight": 1.}, {"kind": "nll", "weight": .1},
                {"kind": "wing_twcrps", "weight": .5}])
    model.fit_decision_context(context, context).fit(x, y, x, y)
    assert np.isfinite(model.losses).all()
    curve = model.curve(x)
    assert type(curve) is (MixtureCurve if name == "gaussian"
                           else predictive_cdf.StudentMixtureCurve)
    report = model.loss_report(x, y, context)
    assert set(report["terms"]) == {"crps", "nll", "wing_twcrps"}
    assert report["terms"]["crps"]["n"] == 8 and report["terms"]["wing_twcrps"]["n"] == 6
    assert report["eligible_n"] == 6 and report["threshold_n"] == 2*(4+6+5)
    assert report["composite"] == pytest.approx(sum(
        t["mean"]*t["weight"] for t in report["terms"].values()))
    scorer = predictive_cdf.DecisionRegionScores(context)
    wing = scorer.wing_score(curve, y)["decision_wing_twcrps"]
    assert report["terms"]["wing_twcrps"]["mean"] == pytest.approx(np.nanmean(wing), rel=1e-9)
    bare = [{k: v for k, v in r.items() if k != "intervals"} for r in context]
    with pytest.raises(ValueError, match="intervals"):
        model.loss_report(x, y, bare)


def test_gaussian_default_training_loss_is_unchanged_by_the_family_seam():
    """Legacy decision objective reproduced from its documented formula."""
    torch = pytest.importorskip("torch")
    from scipy.stats import norm
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, device="cpu", losses=[
        {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 2.},
        {"kind": "decision_log", "weight": 3.}])
    context = _wing_context()
    model.fit_decision_context(context, context)
    training = model._training_context(np.zeros((4, 1)))
    w, m, s, y = _draw_mixture(rows=4)
    ix = torch.tensor([0, 1, 3])
    tensors = [torch.tensor(a, dtype=torch.float64)[ix] for a in (y[:, None], np.log(w), m, s)]
    got = model._objective_loss(*tensors, ix, training).item()
    thresholds, weights, _ = predictive_cdf.DecisionRegionScores(context).arrays()
    nll = -np.log((w*norm.pdf((y[:, None]-m)/s)/s).sum(1))
    p = np.stack([(w[i, :, None]*norm.cdf((thresholds[i]-m[i][:, None])/s[i][:, None])).sum(0)
                  for i in range(4)])
    truth = y[:, None] <= thresholds
    brier = ((p-truth)**2*weights).sum(1)
    log = -((np.where(truth, np.log(p), np.log(1-p)))*weights).sum(1)
    batch = [0, 1, 3]
    expected = (.1*nll[batch].mean() + 2*brier[[0, 1]].sum()/3*4/3
                + 3*log[[0, 1]].sum()/3*4/3)
    assert got == pytest.approx(expected, rel=1e-6)


# --- study wiring: wing_metrics ------------------------------------------------

def _wing_hpo_fixture(tmp_path):
    config, frame = _decision_hpo_fixture(tmp_path)
    contexts = []
    for row in frame.itertuples():
        eligible = not row.date.endswith("01")
        contexts.append(
            {"identity": [row.unit, row.date, row.expiry],
             "thresholds": [-.6, -.3, .3, .6] if eligible else [],
             "weights": [.25]*4 if eligible else [],
             "intervals": [[-.6, -.3], [.3, .6]] if eligible else []})
    frame["context"] = contexts
    config["study"]["wing_metrics"] = True
    config["experiment"]["candidates"]["candidate"]["params"]["losses"] = [
        {"kind": "nll", "weight": .1}, {"kind": "decision_brier", "weight": 1.},
        {"kind": "wing_twcrps", "weight": .5}]
    return config, frame


@pytest.mark.parametrize("value", [1, "yes", None, 0.])
def test_wing_metrics_flag_is_a_strict_bool(tmp_path, value):
    config, _ = _wing_hpo_fixture(tmp_path)
    config["study"]["wing_metrics"] = value
    with pytest.raises(ValueError, match="wing"):
        ChronologicalCDFStudy(config["study"])


def test_wing_metrics_requires_decision_context_and_selection_requires_the_flag(tmp_path):
    config, _ = _wing_hpo_fixture(tmp_path)
    del config["study"]["decision_context"], config["study"]["decision_acceptance"]
    with pytest.raises(ValueError, match="wing"):
        ChronologicalCDFStudy(config["study"])
    config, _ = _wing_hpo_fixture(tmp_path)
    config["experiment"]["selection_metric"] = "decision_wing_twcrps"
    CDFHyperparameterStudy(copy.deepcopy(config))
    config["study"]["wing_metrics"] = False
    with pytest.raises(ValueError, match="selection metric"):
        CDFHyperparameterStudy(copy.deepcopy(config))
    del config["study"]["wing_metrics"]
    with pytest.raises(ValueError, match="selection metric"):
        CDFHyperparameterStudy(copy.deepcopy(config))


def test_without_wing_metrics_scores_contexts_and_config_are_unchanged(tmp_path):
    config, frame = _decision_hpo_fixture(tmp_path)
    before = copy.deepcopy(frame["context"].tolist())
    scores = ChronologicalCDFStudy(config["study"]).run(frame)
    assert not any("wing" in column for column in scores.columns)
    assert frame["context"].tolist() == before
    assert "wing_metrics" not in ChronologicalCDFStudy(config["study"]).to_obj()


def test_decision_selection_guards_accept_only_the_decision_vocabulary(tmp_path):
    config, _ = _wing_hpo_fixture(tmp_path)
    e = config["experiment"]
    e["selection_metric"] = "decision_wing_twcrps"
    e["selection_guard"] = {"reference": "reference", "variant": "raw",
                            "metrics": ["decision_bias"],
                            "cell_improvement_metrics": ["decision_wing_twcrps"],
                            "target": 0., "tolerance": 0.}
    CDFHyperparameterStudy(copy.deepcopy(config))
    e["selection_guard"]["metrics"] = ["crps"]
    with pytest.raises(ValueError, match="decision regions"):
        CDFHyperparameterStudy(copy.deepcopy(config))


@pytest.mark.parametrize("family", [None, {"kind": "student", "degrees": 5}])
def test_wing_hpo_end_to_end_reports_pairs_and_telemetry(tmp_path, family):
    config, frame = _wing_hpo_fixture(tmp_path)
    config["experiment"]["selection_metric"] = "decision_wing_twcrps"
    if family:
        config["experiment"]["candidates"]["candidate"]["params"]["family"] = family
    study = CDFHyperparameterStudy(config)
    provenance = {"fixture": "wing"}
    identity = config["study"]["identity"]
    hash_before = study._frame_hash(frame, identity)
    study.run(frame, stage="search", partition="separate", provenance=provenance)
    chosen = study.run(frame, stage="select", provenance=provenance)
    assert chosen["selection_metric"] == "decision_wing_twcrps"
    for partition in ("development", "later"):
        study.run(frame, stage="evaluate", partition=partition, provenance=provenance)
    report = study.run(frame, stage="report", provenance=provenance)
    assert study._frame_hash(frame, identity) == hash_before
    wing = next(r for r in report["metrics"] if r["model"] == "candidate"
                and r["metric"] == "decision_wing_twcrps")
    strike = next(r for r in report["metrics"] if r["model"] == "candidate"
                  and r["metric"] == "decision_strike_brier")
    assert wing["n"] == strike["n"] == 8 and wing["excluded_n"] == 2
    assert wing["threshold_n"] == 16 and strike["threshold_n"] == 32
    assert wing["equal_cell_skill"] is not None
    pairs = [r for r in report["paired_block_intervals"]
             if r["metric"] == "decision_wing_twcrps"]
    assert pairs and {r["model"] for r in pairs} >= {"candidate"}
    scores = pd.read_parquet(tmp_path/"hpo/report/scores.parquet")
    assert scores.decision_wing_segment_count.isin([0, 2]).all()
    assert scores.loc[scores.decision_wing_segment_count == 0, "decision_wing_twcrps"].isna().all()
    counts = json.loads((tmp_path/"hpo/evaluate/later/counts.json").read_text())
    for band in ("training", "calibration", "validation"):
        values = counts[0]["candidate_losses"][band]
        assert values["wing_twcrps"] > 0 and values["reference_wing_twcrps"] > 0
        assert "wing_twcrps_skill_pct" in values and "wing_twcrps" in values["terms"]
        assert values["terms"]["wing_twcrps"]["n"] == values["eligible_n"]


def test_wing_study_treats_thresholds_without_intervals_like_an_empty_record(tmp_path):
    config, frame = _wing_hpo_fixture(tmp_path)
    config["experiment"]["selection_metric"] = "decision_wing_twcrps"
    only = frame.date.str.endswith("02")  # strikes listed, no wing interval: legal, NaN wing, scored strikes
    assert only.any()
    frame["context"] = [{**c, "intervals": []} if flag else c for c, flag in zip(frame.context, only)]
    study = CDFHyperparameterStudy(config)
    provenance = {"fixture": "wing"}
    study.run(frame, stage="search", partition="separate", provenance=provenance)
    study.run(frame, stage="select", provenance=provenance)
    for partition in ("development", "later"):
        study.run(frame, stage="evaluate", partition=partition, provenance=provenance)
    report = study.run(frame, stage="report", provenance=provenance)
    wing = next(r for r in report["metrics"] if r["model"] == "candidate" and r["metric"] == "decision_wing_twcrps")
    strike = next(r for r in report["metrics"] if r["model"] == "candidate"
                  and r["metric"] == "decision_strike_brier")
    assert 0 < wing["n"] < strike["n"]
    scores = pd.read_parquet(tmp_path/"hpo/report/scores.parquet")
    flagged = scores[(scores.decision_wing_segment_count == 0) & (scores.decision_strike_count > 0)]
    assert len(flagged)
    assert flagged.decision_wing_twcrps.isna().all() and flagged.decision_strike_brier.notna().all()
    counts = json.loads((tmp_path/"hpo/evaluate/later/counts.json").read_text())
    for band in ("training", "calibration", "validation"):
        values = counts[0]["candidate_losses"][band]
        assert values["wing_twcrps"] is None or np.isfinite(values["wing_twcrps"])
        assert values["decision_brier"] is not None


def test_a_validation_band_of_thresholds_only_rows_reports_no_wing_instead_of_nan(tmp_path):
    config, frame = _wing_hpo_fixture(tmp_path)
    frame["context"] = [{**c, "intervals": []} if date >= "2019" else c for c, date in zip(frame.context, frame.date)]
    study = CDFHyperparameterStudy(config)
    provenance = {"fixture": "wing"}
    study.run(frame, stage="search", partition="separate", provenance=provenance)
    study.run(frame, stage="select", provenance=provenance)
    study.run(frame, stage="evaluate", partition="later", provenance=provenance)
    counts = json.loads((tmp_path/"hpo/evaluate/later/counts.json").read_text())
    validation = counts[0]["candidate_losses"]["validation"]
    assert validation["decision_brier"] is not None and validation["eligible_n"] > 0
    assert validation["wing_twcrps"] is None and validation["reference_wing_twcrps"] is None


def test_study_refuses_bad_wing_context_before_fitting_any_model(tmp_path):
    config, frame = _wing_hpo_fixture(tmp_path)
    row = next(i for i, record in enumerate(frame.context) if record["thresholds"])
    frame.at[row, "context"] = {**frame.at[row, "context"], "intervals": [[-.6, -.2]]}
    study = ChronologicalCDFStudy(config["study"])
    with pytest.raises(ValueError, match="listed threshold"):
        study.run(frame)
    assert not (tmp_path/"unused/scores.parquet").exists()


def test_decision_score_pairing_covers_wing_counts_and_eligibility(tmp_path):
    config, frame = _wing_hpo_fixture(tmp_path)
    models = {"candidate": config["experiment"]["candidates"]["candidate"],
              **config["study"]["models"]}
    study = ChronologicalCDFStudy({**config["study"], "models": models})
    scores = study.run(frame)
    study._validate_decision_scores(scores)
    counted = scores.decision_wing_segment_count > 0
    broken = scores.copy()
    row = broken[(broken.model == "reference") & counted].index[0]
    broken.loc[row, "decision_wing_segment_count"] = 0
    with pytest.raises(ValueError):
        study._validate_decision_scores(broken)
    broken = scores.copy()
    row = broken[(broken.model == "candidate") & counted].index[0]
    broken.loc[row, "decision_wing_twcrps"] = np.nan
    with pytest.raises(ValueError, match="eligibility"):
        study._validate_decision_scores(broken)
    broken = scores.drop(columns="decision_wing_segment_count")
    with pytest.raises(ValueError, match="counts missing"):
        study._validate_decision_scores(broken)


def test_option_conversion_nodes_exist():
    for name in ("OptionPriceCDF", "ExpiryCloseLabels", "OptionCDFPanel"):
        assert hasattr(predictive_cdf, name), (
            "raw options cannot yet produce the standard CDF panel: "+name)


def _option_curve_params():
    return {"probabilities": [.01, .05, .1, .25, .5, .75, .9, .95, .99],
            "min_forward_pairs": 3, "min_wing_nodes": 3, "max_inner_gap": .08,
            "max_outer_gap": .12, "max_projection_distance": None,
            "max_forward_dispersion": None}


def _priced_options():
    from scipy.stats import norm
    rows = []
    for strike in np.arange(70., 131., 5.):
        d1 = (np.log(100/strike)+.02)/.2
        call = 100*norm.cdf(d1)-strike*norm.cdf(d1-.2)
        for right, mark in (("call", call), ("put", call-100+strike)):
            rows.append({"strike": strike, "type": right, "mark": mark})
    return pd.DataFrame(rows)


def test_option_price_cdf_exports_exact_inverse_grid_and_known_distribution():
    proxy = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(_priced_options(), 100)
    assert proxy["eligible"]
    assert proxy["forward_ratio"] == pytest.approx(1)
    assert proxy["forward_dispersion"] < 1e-14
    np.testing.assert_array_equal(proxy["quantiles"], np.interp(
        _option_curve_params()["probabilities"], proxy["probabilities"], proxy["log_returns"]))
    assert np.all(np.diff(proxy["probabilities"]) > 0)
    assert proxy["probabilities"][0] == 0 and proxy["probabilities"][-1] == 1
    assert proxy["quantiles"][4] == pytest.approx(-.02, abs=.004)


def test_option_price_cdf_parity_forwards_are_the_step_the_estimate_uses():
    frame = _priced_options()
    forwards = predictive_cdf.OptionPriceCDF.parity_forwards(frame)
    np.testing.assert_allclose(forwards, 100.0)
    assert len(forwards) == frame.strike.nunique()
    # one strike with a put worth more than strike + call gives a non-positive forward: dropped
    broken = frame.copy()
    broken.loc[(broken.strike == 70.) & (broken.type == "put"), "mark"] = 500.
    assert len(predictive_cdf.OptionPriceCDF.parity_forwards(broken)) == len(forwards) - 1
    # discounted parity: marks of an option pair priced at rate r on forward 100 give 100 once grown by e^(rT)
    growth = float(np.exp(0.05 * 0.5))
    calls = frame[frame.type == "call"].set_index("strike").mark
    puts = (calls - (100.0 - calls.index.to_numpy()) / growth).rename("mark").reset_index().assign(type="put")
    pair = pd.concat([frame[frame.type == "call"], puts[["strike", "type", "mark"]]])
    np.testing.assert_allclose(predictive_cdf.OptionPriceCDF.parity_forwards(pair, growth), 100.0)
    assert not np.allclose(predictive_cdf.OptionPriceCDF.parity_forwards(pair), 100.0)
    # no strike with both sides: no pairs at all, said as None (not an empty array)
    assert predictive_cdf.OptionPriceCDF.parity_forwards(frame[frame.type == "call"]) is None
    only = pd.concat([frame[(frame.type == "call") & (frame.strike < 100)],
                      frame[(frame.type == "put") & (frame.strike >= 100)]])
    assert predictive_cdf.OptionPriceCDF.parity_forwards(only) is None


class _ReferenceOptionPriceCDF(predictive_cdf.OptionPriceCDF):
    """The pre-vectorization ``parity_forwards`` and ``estimate``, kept verbatim as the oracle (ADR-0270).

    The pandas ``pivot_table`` / ``groupby`` implementations ``OptionPriceCDF`` had before the
    numpy rewrite; the property tests below compare the live methods against them.
    """

    @staticmethod
    def parity_forwards(rows, growth=1.0):
        """Return the per-strike parity forwards ``strike + growth * (call - put)`` (ADR-0213).

        The ONE forward step: ``estimate`` takes its median, and the option-chain
        features (ADR-0265) take theirs, so the two can never disagree.

        Parameters
        ----------
        rows : pandas.DataFrame
            ``strike``, ``type`` (``"call"`` / ``"put"``) and ``mark`` columns of
            validated, positive, finite numbers; duplicates are medians per side.
        growth : float
            ``exp(rate * years)``, the factor that undoes discounting in the call-put difference
            (ADR-0265); the default 1.0 is the undiscounted parity this class has always used.

        Returns
        -------
        numpy.ndarray or None
            The finite positive forwards, one per strike quoted on both sides
            (possibly empty); ``None`` when no strike has both sides.
        """
        import numpy as np
        paired = rows.pivot_table(index="strike", columns="type", values="mark",
                                  aggfunc="median").dropna()
        if paired.empty or not {"call", "put"}.issubset(paired.columns):
            return None
        forwards = paired.index.to_numpy()+growth*(paired.call.to_numpy()-paired.put.to_numpy())
        return forwards[np.isfinite(forwards) & (forwards > 0)]

    def estimate(self, rows, spot, growth=1.0):
        """Recover a proxy using consistently undiscounted option prices.

        Parameters
        ----------
        rows : pandas.DataFrame
            Validated strike, type and discounted mark observations.
        spot : float
            Positive underlying price on the same share basis.
        growth : float, default 1.0
            Positive finite exp(rate * years). Applied once to marks before
            parity and price-slope recovery; one preserves legacy behavior.

        Returns
        -------
        dict
            Eligible proxy diagnostics, or explicit rejection reasons.
        """
        import numpy as np
        from numbers import Real
        if (isinstance(growth, (bool, np.bool_)) or not isinstance(growth, Real)
                or not np.isfinite(growth) or growth <= 0):
            return {"eligible": False, "reasons": ["invalid_growth"]}
        clean = rows.copy()
        if (not {"strike", "type", "mark"}.issubset(clean.columns)
                or not len(clean)):
            return {"eligible": False, "reasons": ["missing_price_rows"]}
        try:
            numeric = clean[["strike", "mark"]].to_numpy(dtype=float)
        except (TypeError, ValueError):
            return {"eligible": False, "reasons": ["nonnumeric_prices"]}
        if (not np.isfinite(numeric).all()
                or not (numeric > 0).all()
                or not clean.type.isin(["call", "put"]).all()
                or clean.duplicated(["strike", "type"]).any()):
            return {"eligible": False, "reasons": ["invalid_or_duplicate_prices"]}
        from numbers import Real
        if (isinstance(spot, (bool, np.bool_)) or not isinstance(spot, Real)
                or not np.isfinite(spot) or spot <= 0):
            return {"eligible": False, "reasons": ["invalid_spot"]}
        if np.max(numeric[:, 0]) > np.finfo(float).max*min(float(spot), 1.):
            return {"eligible": False, "reasons": ["nonfinite_return_coordinates"]}
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            numeric[:, 1] *= growth
        if not np.isfinite(numeric).all() or not (numeric[:, 1] > 0).all():
            return {"eligible": False, "reasons": ["invalid_grown_prices"]}
        clean[["strike", "mark"]] = numeric
        forwards = self.parity_forwards(clean)
        if forwards is None:
            return {"eligible": False, "reasons": ["missing_forward_pairs"]}
        if len(forwards) < self.min_forward_pairs:
            return {"eligible": False, "reasons": ["insufficient_forward_pairs"]}
        forward = float(np.median(forwards))
        if not np.isfinite(forward):
            return {"eligible": False, "reasons": ["nonfinite_forward"]}
        dispersion = float(np.subtract(*np.percentile(forwards, [75, 25]))/spot)
        clean["call_equivalent"] = np.where(clean.type.eq("call"), clean.mark,
                                             clean.mark+forward-clean.strike)
        otm = clean[((clean.type == "put") & (clean.strike <= forward))
                    | ((clean.type == "call") & (clean.strike >= forward))]
        calls = otm.groupby("strike", as_index=False).call_equivalent.median().sort_values("strike")
        strike, price = calls.strike.to_numpy(), calls.call_equivalent.to_numpy()
        if not np.isfinite(price).all():
            return {"eligible": False, "reasons": ["nonfinite_call_equivalents"]}
        if len(strike) < 2*self.min_wing_nodes+1:
            return {"eligible": False, "reasons": ["insufficient_strikes"]}
        left, right = strike < forward, strike > forward
        logk = np.log(strike/forward)
        if not np.isfinite(logk).all():
            return {"eligible": False, "reasons": ["nonfinite_strike_geometry"]}
        if (left.sum() < self.min_wing_nodes or right.sum() < self.min_wing_nodes
                or -logk[left].max() > self.max_inner_gap
                or logk[right].min() > self.max_inner_gap
                or (np.diff(logk) > self.max_outer_gap).any()):
            return {"eligible": False, "reasons": ["inadequate_wing_support"]}
        raw_slope = np.diff(price)/np.diff(strike)
        if not np.isfinite(raw_slope).all():
            return {"eligible": False, "reasons": ["nonfinite_price_slopes"]}
        from sklearn.isotonic import IsotonicRegression
        slope = IsotonicRegression(increasing=True, y_min=-1., y_max=0.,
                                   out_of_bounds="clip").fit_transform(
                                       (strike[:-1]/2+strike[1:]/2), raw_slope,
                                       sample_weight=np.diff(strike))
        cdf = np.clip(1+slope, 0, 1)
        if not (np.isfinite(cdf).all() and (np.diff(cdf) >= -1e-12).all()):
            return {"eligible": False, "reasons": ["invalid_cdf"]}
        informative = np.flatnonzero((cdf > 1e-4) & (cdf < 1-1e-4))
        if len(informative) < 3:
            return {"eligible": False, "reasons": ["insufficient_interior_knots"]}
        first, last = informative[0], informative[-1]
        cdf = cdf[first:last+1]
        midpoint = (strike[:-1]/2+strike[1:]/2)
        midpoint = midpoint[first:last+1]
        p = np.r_[0., cdf, 1.]
        values = np.r_[np.log(strike[first]/spot), np.log(midpoint/spot),
                       np.log(strike[last+1]/spot)]
        # Flat probability stretches are atoms; np.interp requires a stable
        # increasing inverse grid, so retain the first occurrence explicitly.
        keep = np.r_[True, np.diff(p) > 1e-12]
        p, values = p[keep], values[keep]
        if p[-1] < 1:
            p, values = np.r_[p, 1.], np.r_[values, np.log(strike[-1]/spot)]
        quantiles = np.interp(self.proxy_probabilities, p, values)
        projected = price[0]+np.r_[0., np.cumsum(slope*np.diff(strike))]
        distance = float(np.sqrt(np.mean((projected-price)**2))/spot)
        if (not np.isfinite([distance, dispersion, forward/spot]).all()
                or not np.isfinite(values).all() or not np.isfinite(quantiles).all()):
            return {"eligible": False, "reasons": ["nonfinite_curve_diagnostics"]}
        reasons = []
        for name, value, limit in (
                ("projection_distance", distance, self.max_projection_distance),
                ("forward_dispersion", dispersion, self.max_forward_dispersion)):
            if limit is not None and value > limit:
                reasons.append(name+"_exceeded")
        return {"eligible": not reasons, "reasons": reasons,
                "forward_ratio": forward/spot, "projection_distance": distance,
                "forward_dispersion": dispersion, "forward_pairs": len(forwards),
                "mass": float(cdf[-1]-cdf[0]), "quantiles": quantiles.tolist(),
                "probabilities": p.tolist(), "log_returns": values.tolist(),
                "raw_projected_probabilities": (1+slope).tolist(),
                "raw_midpoint_log_returns": np.log(
                    (strike[:-1]/2+strike[1:]/2)/spot).tolist(),
                "tail_completion": "finite_support_endpoint_completion"}



def _random_option_rows(rng):
    """Return ``(rows, spot, growth)`` of one random, often invalid, option chain."""
    from scipy.stats import norm
    spot = float(rng.choice([100., 50., 3000.]))
    sigma, rate = rng.uniform(.1, .4), rng.uniform(-.01, .03)
    strikes = spot*np.exp(np.sort(rng.choice(np.linspace(-.3, .3, 61), rng.integers(0, 50), replace=False)))
    forward = spot*np.exp(rate)
    d1 = (np.log(forward/strikes)+sigma**2/2)/sigma
    call = np.exp(-rate)*(forward*norm.cdf(d1)-strikes*norm.cdf(d1-sigma))
    put = call-np.exp(-rate)*(forward-strikes)
    rows = pd.DataFrame({"strike": np.r_[strikes, strikes], "type": ["call"]*len(strikes)+["put"]*len(strikes),
                         "mark": np.r_[call, put]})
    rows["mark"] = np.maximum(rows.mark*(1+rng.normal(0, rng.choice([0, 1e-4, 1e-2]), len(rows))), 1e-6)
    rows = rows.iloc[rng.permutation(len(rows))].reset_index(drop=True)
    flaw = rng.choice(["none", "none", "none", "duplicate", "nan_mark", "nonpositive", "odd_type", "int_strike",
                       "empty", "no_mark_column", "string_mark", "huge_strike", "one_sided", "nan_strike"])
    if flaw == "duplicate" and len(rows):
        rows = pd.concat([rows, rows.iloc[:2]], ignore_index=True)
    elif flaw == "nan_mark" and len(rows):
        rows.loc[rng.integers(len(rows)), "mark"] = np.nan
    elif flaw == "nan_strike" and len(rows):
        rows.loc[rng.integers(len(rows)), "strike"] = np.nan
    elif flaw == "nonpositive" and len(rows):
        rows.loc[rng.integers(len(rows)), rng.choice(["strike", "mark"])] = rng.choice([0., -1.])
    elif flaw == "odd_type" and len(rows):
        rows.loc[rng.integers(len(rows)), "type"] = "other"
    elif flaw == "int_strike":
        rows["strike"] = np.round(rows.strike).astype(int)
    elif flaw == "empty":
        rows = rows.iloc[:0]
    elif flaw == "no_mark_column":
        rows = rows.drop(columns="mark")
    elif flaw == "string_mark" and len(rows):
        rows["mark"] = rows.mark.astype(str)
    elif flaw == "huge_strike" and len(rows):
        rows.loc[0, "strike"] = 1e308
    elif flaw == "one_sided":
        rows = rows[rows.type == "call"]
    growth = float(rng.choice([1., 1., np.exp(rate), np.nan, 0., -1., 1e308]))
    spot = float(rng.choice([spot]*6+[np.nan, 0., -5.]))
    return rows, spot, growth


def _assert_estimates_equal(live, reference):
    """Assert two ``estimate`` results agree: reasons and flags exactly, numbers to 1e-12."""
    assert live.keys() == reference.keys()
    for key, expected in reference.items():
        if key != "reasons" and isinstance(expected, (list, float)):
            np.testing.assert_allclose(live[key], expected, rtol=1e-12, atol=0, equal_nan=True, err_msg=key)
        else:
            assert live[key] == expected, key


@pytest.mark.parametrize("seed", range(60))
def test_option_price_cdf_estimate_equals_the_pre_vectorization_reference(seed):
    rng = np.random.default_rng(seed)
    params = dict(_option_curve_params(), min_forward_pairs=int(rng.integers(1, 5)),
                  max_projection_distance=rng.choice([None, 1e-3, 1.]),
                  max_forward_dispersion=rng.choice([None, 1e-4, 1.]))
    live = predictive_cdf.OptionPriceCDF(**params)
    reference = _ReferenceOptionPriceCDF(**params)
    for _ in range(12):
        rows, spot, growth = _random_option_rows(rng)
        before = rows.copy()
        expected = reference.estimate(rows, spot, growth)
        _assert_estimates_equal(live.estimate(rows, spot, growth), expected)
        pd.testing.assert_frame_equal(rows, before)            # the caller's frame is never touched


def test_random_option_rows_reach_the_full_solve_and_the_refusals():
    reference = _ReferenceOptionPriceCDF(**_option_curve_params())
    results = [reference.estimate(*_random_option_rows(np.random.default_rng(seed))[:2])
               for seed in range(150)]
    reasons = {reason for result in results for reason in result["reasons"]}
    assert sum(result["eligible"] for result in results) >= 15
    assert {"missing_price_rows", "invalid_or_duplicate_prices", "missing_forward_pairs",
            "insufficient_strikes"} <= reasons


@pytest.mark.parametrize("seed", range(40))
def test_option_price_cdf_parity_forwards_equal_the_reference_with_duplicate_medians(seed):
    rng = np.random.default_rng(1000+seed)
    strikes = rng.choice(np.arange(80., 121., 2.5), 14)
    rows = pd.DataFrame({"strike": np.repeat(strikes, rng.integers(1, 5, 14)),
                         "type": "call"})
    rows["mark"] = rng.uniform(.5, 20, len(rows))
    puts = rows.assign(type="put", mark=rng.uniform(.5, 20, len(rows)))
    rows = pd.concat([rows, puts.iloc[rng.permutation(len(puts))[:len(puts)-int(rng.integers(0, 6))]]])
    if seed % 4 == 0:
        rows.loc[rows.index[::7], "mark"] = np.nan
    if seed % 8 == 1:
        rows["type"] = rows.type.where(rng.random(len(rows)) > .2, "other")
    growth = float(rng.choice([1., .97, 1.03]))
    expected = _ReferenceOptionPriceCDF.parity_forwards(rows, growth)
    got = predictive_cdf.OptionPriceCDF.parity_forwards(rows, growth)
    if expected is None:
        assert got is None
    else:
        np.testing.assert_allclose(got, expected, rtol=1e-12, atol=0)
        assert got.dtype == expected.dtype


def test_option_price_cdf_parity_forwards_take_the_pandas_median_of_duplicates():
    rows = pd.DataFrame({"strike": [100.]*7, "type": ["put"]*4+["call"]*3,
                         "mark": [10., 1., 3., 2., 5., 9., 7.]})
    # even count: the midpoint of the middle two (2 and 3); odd count: the middle value (7)
    np.testing.assert_array_equal(predictive_cdf.OptionPriceCDF.parity_forwards(rows), [100.+7.-2.5])
    assert rows.pivot_table(index="strike", columns="type", values="mark", aggfunc="median").put.iloc[0] == 2.5


def test_option_price_cdf_admission_and_optional_guards():
    frame = _priced_options()
    helper = predictive_cdf.OptionPriceCDF(**_option_curve_params())
    assert not helper.estimate(frame[frame.type == "call"], 100)["eligible"]
    assert not helper.estimate(frame[frame.strike > 95], 100)["eligible"]
    frame.loc[(frame.type == "call") & (frame.strike == 100), "mark"] += 5
    proxy = predictive_cdf.OptionPriceCDF(
        **dict(_option_curve_params(), max_projection_distance=0)).estimate(frame, 100)
    assert "projection_distance_exceeded" in proxy["reasons"]


def test_expiry_close_labels_holiday_pending_and_unit_guards():
    bars = [{"symbol": "XYZ", "quote_date": "2024-03-22", "expiry": expiry,
             "price_basis": "trade_close"} for expiry in ("2024-03-29", "2024-05-03")]
    prices = [{"symbol": "XYZ", "quote_date": day, "close": close, "adjusted_close": close/2,
               "close_complete": True, "post_session_split": False, "unit_history_verified": True}
              for day, close in (("2024-03-22", 100), ("2024-03-28", 110))]
    node = predictive_cdf.ExpiryCloseLabels("labels", {"calendar": "XNYS", "asof": "2024-04-01T20:00:00Z"})
    inputs = {"bars": bars, "snapshots": [], "prices": prices}
    records = node.run(None, inputs)["records"]
    assert records[0]["settlement_date"] == "2024-03-28"
    assert records[0]["actual_calendar_dte"] == 6
    assert records[0]["terminal_return"] == pytest.approx(np.log(1.1))
    assert records[1]["terminal_return"] is None
    prices[0]["post_session_split"] = True
    assert node.run(None, inputs)["records"][0]["spot"] is None
    prices[0]["post_session_split"] = False
    prices[0]["close_complete"] = False
    assert node.run(None, inputs)["records"][0]["spot"] is None
    prices[0]["close_complete"] = True
    prices[0]["unit_history_verified"] = False
    rejected = node.run(None, inputs)["records"][0]
    assert rejected["spot"] is None and rejected["unit_check"] == "unverified_or_changed_units"


def test_option_panel_retains_rejected_observations_and_current_clock():
    params = {**_option_curve_params(), "required_multiplier": 100,
              "required_style": "american", "max_quote_age_seconds": 900}
    node = predictive_cdf.OptionCDFPanel("panel", params)
    base = {"symbol": "XYZ", "root_symbol": "XYZ", "quote_date": "2024-03-22",
            "expiry": "2024-05-03", "price_basis": "indicative_quote",
            "multiplier": 100, "contract_size": 100, "style": "american",
            "contract_terms_status": "metadata_present", "observation_reasons": [],
            "quote_timestamp": "2024-03-22T19:59:00Z"}
    rows = [dict(base, **r, contract=str(i)) for i, r in enumerate(_priced_options().to_dict("records"))]
    label = {"symbol": "XYZ", "quote_date": base["quote_date"], "expiry": base["expiry"],
             "price_basis": base["price_basis"], "spot": 100, "entry_close_at": "2024-03-22T20:00:00Z",
             "terminal_return": .02, "actual_calendar_dte": 42}
    inputs = {"bars": [], "snapshots": rows, "labels": [label], "contracts": []}
    out = node.run(None, inputs)
    assert out["records"][0]["rn_proxy_eligible"] == 1
    assert out["records"][0]["asof_ms"] == 1711065600000
    rows[0]["quote_timestamp"] = "2024-03-22T20:01:00Z"
    rows[1]["quote_timestamp"] = "2024-03-22T19:00:00Z"
    rows[2]["contract_terms_status"] = "unverified_contract_terms"
    out = node.run(None, inputs)
    observed = out["options"].value["observations"]
    assert len(observed) == len(rows)
    assert "quote_outside_close_window" in observed[0]["admission_reasons"]
    assert "quote_outside_close_window" in observed[1]["admission_reasons"]
    assert "unverified_contract_terms" in observed[2]["admission_reasons"]
    label["spot"] = None
    assert node.run(None, inputs)["summary"]["eligible_cdfs"] == 0


def test_option_cdf_flat_projection_has_canonical_deduplicated_grid():
    frame = _priced_options()
    frame.loc[(frame.type == "call") & (frame.strike == 105), "mark"] += 3
    proxy = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(frame, 100)
    assert proxy["eligible"]
    assert (np.diff(proxy["raw_projected_probabilities"]) == 0).any()
    assert (np.diff(proxy["probabilities"]) > 0).all()
    np.testing.assert_array_equal(proxy["quantiles"], np.interp(
        _option_curve_params()["probabilities"], proxy["probabilities"], proxy["log_returns"]))


@pytest.mark.parametrize("knob,value", [
    ("min_forward_pairs", 0), ("min_wing_nodes", True),
    ("max_inner_gap", None), ("max_outer_gap", float("nan")),
    ("max_projection_distance", -1), ("probabilities", [.5, .5])])
def test_option_cdf_refuses_invalid_admission_policy(knob, value):
    with pytest.raises(ValueError):
        predictive_cdf.OptionPriceCDF(**dict(_option_curve_params(), **{knob: value}))


@pytest.mark.parametrize("spot", [None, "100", True, 1e-320])
def test_option_price_cdf_refuses_invalid_or_nonfinite_result_spot(spot):
    proxy = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(_priced_options(), spot)
    assert not proxy["eligible"]


def test_option_price_cdf_refuses_nonnumeric_price_record():
    frame = _priced_options().astype({"mark": object})
    frame.loc[0, "mark"] = "invalid"
    assert not predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(frame, 100)["eligible"]


def _block_chain(strikes, only=None, tilt=0.):
    """Black-Scholes marks on forward 100 at ``strikes``; ``only`` maps a strike to its single side."""
    from scipy.stats import norm
    only = only or {}
    rows = []
    for strike in strikes:
        d1 = (np.log(100/strike)+.02)/.2
        marks = {"call": 100*norm.cdf(d1)-strike*norm.cdf(d1-.2),
                 "put": strike*norm.cdf(.2-d1)-100*norm.cdf(-d1)}
        for side in ("call", "put"):
            if only.get(strike, side) == side:
                rows.append({"strike": float(strike), "type": side,
                             "mark": marks[side]*(1+tilt*(strike-100)/100 if side == "put" else 1.)})
    return pd.DataFrame(rows)


def _inner_block(**knobs):
    return predictive_cdf.InnerBlockOptionPriceCDF(**dict(_option_curve_params(), **knobs))


def _without_cut(result):
    """Return ``result`` minus ``strikes_cut``, which must be a plain int."""
    result = dict(result)
    assert type(result.pop("strikes_cut")) is int
    return result


_BLOCK_NEAR = np.arange(70., 131., 5.)


def test_inner_block_equals_the_base_when_no_gap_is_wide():
    rows = _block_chain(_BLOCK_NEAR)
    base = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(rows, 100)
    assert base["eligible"]
    got = _inner_block().estimate(rows, 100)
    assert got["strikes_cut"] == 0
    _assert_estimates_equal(_without_cut(got), base)


@pytest.mark.parametrize("far", [{60.: "put"}, {150.: "call"}, {60.: "put", 150.: "call"}])
def test_inner_block_drops_one_sided_strikes_beyond_a_wide_gap(far):
    near = _block_chain(_BLOCK_NEAR)
    full = _block_chain(sorted(set(_BLOCK_NEAR) | set(far)), only=far)
    base = predictive_cdf.OptionPriceCDF(**_option_curve_params())
    assert base.estimate(near, 100)["eligible"]
    assert base.estimate(full, 100)["reasons"] == ["inadequate_wing_support"]
    got = _inner_block().estimate(full, 100)
    assert got["eligible"] and got["strikes_cut"] == len(far)
    _assert_estimates_equal(_without_cut(got), base.estimate(near, 100))


def test_inner_block_cuts_at_the_wide_gap_nearest_the_forward():
    far = {60.: "put", 40.: "put", 150.: "call", 220.: "call"}
    full = _block_chain(sorted(set(_BLOCK_NEAR) | set(far)), only=far)
    got = _inner_block().estimate(full, 100)
    assert got["eligible"] and got["strikes_cut"] == 4
    _assert_estimates_equal(_without_cut(got), predictive_cdf.OptionPriceCDF(
        **_option_curve_params()).estimate(_block_chain(_BLOCK_NEAR), 100))


def test_inner_block_keeps_the_forward_of_every_row():
    far = [55., 50., 45., 150., 160.]
    rows = _block_chain(sorted(set(_BLOCK_NEAR) | set(far)), tilt=.02)
    near = _block_chain(_BLOCK_NEAR, tilt=.02)
    parity = predictive_cdf.OptionPriceCDF.parity_forwards
    assert abs(np.median(parity(rows))-np.median(parity(near))) > 1e-7
    got = _inner_block().estimate(rows, 100)
    assert got["eligible"] and got["strikes_cut"] == len(far)
    assert got["forward_ratio"]*100 == pytest.approx(np.median(parity(rows)), rel=1e-12)
    assert got["forward_pairs"] == len(parity(rows))


@pytest.mark.parametrize("strikes", [
    [70, 75, 80, 85, 90, 110, 115, 120, 125, 130],             # the gap straddles the forward
    [70, 75, 80, 85, 90, 95, 100, 115, 120, 125, 130],         # nearest strike above is too far
    [70, 75, 80, 85, 100, 105, 110, 115, 120, 125, 130]])      # nearest strike below is too far
def test_inner_block_still_rejects_a_wide_gap_next_to_the_forward(strikes):
    rows = _block_chain(strikes)
    assert _inner_block().estimate(rows, 100)["reasons"] == ["inadequate_wing_support"]


def test_inner_block_cut_below_the_strike_minimum_rejects_for_the_base_reason():
    rows = _block_chain([60, 65, 70, 95, 100, 105, 110, 115])
    assert predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(
        rows, 100)["reasons"] == ["inadequate_wing_support"]
    got = _inner_block().estimate(rows, 100)
    assert got["reasons"] == ["insufficient_strikes"] and not got["eligible"]
    assert "strikes_cut" not in got                     # the extras go into the final result only


def test_inner_block_cut_that_thins_a_wing_rejects_for_the_base_reason():
    rows = _block_chain([60, 65, 70, 90, 95, 100, 105, 110, 115, 120])
    got = _inner_block().estimate(rows, 100)
    assert got["reasons"] == ["inadequate_wing_support"] and not got["eligible"]
    assert "strikes_cut" not in got


def test_inner_block_leaves_a_gap_between_the_inner_and_the_outer_limit_alone():
    knobs = _option_curve_params()
    far = {143.: "call"}                                # log(143/130) sits between the two limits
    assert knobs["max_inner_gap"] < np.log(143/130) < knobs["max_outer_gap"]
    rows = _block_chain(sorted(set(_BLOCK_NEAR) | set(far)), only=far)
    base = predictive_cdf.OptionPriceCDF(**knobs).estimate(rows, 100)
    assert base["eligible"]
    got = _inner_block().estimate(rows, 100)
    assert got["strikes_cut"] == 0
    _assert_estimates_equal(_without_cut(got), base)


def test_inner_block_a_gap_equal_to_the_limit_is_not_wide():
    strike, price = np.array([70., 80., 90., 100., 110., 150.]), np.array([31., 22., 13., 6., 2., .1])
    gap = float(np.diff(np.log(strike/100.))[-1])
    kept = _inner_block(max_outer_gap=gap)._support(strike, price, 100.)
    assert kept[2] == {"strikes_cut": 0} and len(kept[0]) == len(strike)          # equal: kept, as the base rule
    cut = _inner_block(max_outer_gap=float(np.nextafter(gap, 0.)))._support(strike, price, 100.)
    assert cut[2] == {"strikes_cut": 1} and cut[0].tolist() == strike[:-1].tolist()


def test_option_price_cdf_support_hook_returns_its_inputs_and_no_diagnostics():
    strike, price = np.array([90., 100., 110.]), np.array([12., 4., 1.])
    out = predictive_cdf.OptionPriceCDF(**_option_curve_params())._support(strike, price, 100.)
    assert out[0] is strike and out[1] is price and out[2] == {}


# ---- ADR-0330 Amendment 4: the tail-completion hook and the subclass that overrides it ----------

_BASE_COMPLETION = "finite_support_endpoint_completion"
_TAIL_COMPLETION = "end_option_capped_exponential_tails"
_SIDES = ("low", "high")


def _tail_completed(**knobs):
    return predictive_cdf.TailCompletedOptionPriceCDF(**dict(_option_curve_params(), **knobs))


def _tail_pair(rows, spot=100, **knobs):
    """Return the inner-block estimate and the tail-completed estimate of ``rows``."""
    return _inner_block(**knobs).estimate(rows, spot), _tail_completed(**knobs).estimate(rows, spot)


def _side_of(base, low):
    """Return ``(c, end knot, interior knot, interior scale)`` of one side of the base estimate's own knots."""
    p, u = np.asarray(base["probabilities"]), np.asarray(base["log_returns"])
    c = p[1] if low else 1-p[-2]
    target = min(np.e*c, .5)
    at, inward = (c, target) if low else (1-c, 1-target)
    scale = abs(np.interp(inward, p, u)-np.interp(at, p, u))/np.log(target/c)
    return float(c), float(u[0] if low else u[-1]), float(u[1] if low else u[-2]), float(scale)


def _assert_inside_the_cap(base, got, levels):
    """Assert ``|q - u_K| <= s_int log(c / b) + L`` at every level beyond the interior knot, on both sides."""
    for name, low in zip(_SIDES, (True, False)):
        c, knot, inner, scale = _side_of(base, low)
        if c >= .5:
            continue                                      # a side with c >= 1/2 is left as the base made it
        beyond = levels if low else 1-levels
        far = beyond < c
        bound = scale*np.log(c/beyond[far])+abs(inner-knot)
        assert (np.abs(np.asarray(got["quantiles"])[far]-knot) <= bound+1e-12).all(), name


def _normal_truth(levels):
    from scipy.stats import norm
    return -.02+.2*norm.ppf(levels)           # the log return of ``_block_chain``'s lognormal


def _noisy_tail_chains(count, seed):
    """Yield ``count`` Black-Scholes chains on forward 100 with bid-ask-like noise, rounded to a tick."""
    from scipy.stats import norm
    rng = np.random.default_rng(seed)
    for _ in range(count):
        vol, tick = rng.uniform(.1, .5), rng.choice([.01, .05])
        reach = rng.uniform(.12, .5)
        strikes = np.round(100*np.exp(np.linspace(-reach*rng.uniform(.5, 1.), reach, int(rng.integers(14, 30)))), 2)
        d1 = (np.log(100/strikes)+vol**2/2)/vol
        marks = {"call": 100*norm.cdf(d1)-strikes*norm.cdf(d1-vol),
                 "put": strikes*norm.cdf(vol-d1)-100*norm.cdf(-d1)}
        rows = []
        for side, value in marks.items():
            noisy = value*(1+rng.normal(0, .01, len(strikes)))+rng.normal(0, tick, len(strikes))
            rows.append(pd.DataFrame({"strike": strikes, "type": side,
                                      "mark": np.maximum(np.round(noisy/tick)*tick, tick)}))
        yield pd.concat(rows, ignore_index=True)


def test_option_price_cdf_tail_hook_returns_the_interpolated_quantiles_and_no_diagnostics():
    p, u = np.array([0., .2, .5, .8, 1.]), np.array([-.3, -.2, 0., .2, .3])
    for cls in (predictive_cdf.OptionPriceCDF, predictive_cdf.InnerBlockOptionPriceCDF):
        proxy = cls(**_option_curve_params())
        quantiles, name, extra = proxy._complete_tails(p, u, 100., (70., 1.), (130., 1.))
        np.testing.assert_array_equal(quantiles, np.interp(proxy.proxy_probabilities, p, u))
        assert name == _BASE_COMPLETION and extra == {}


def test_the_base_estimates_gain_no_tail_key_and_keep_their_key_order():
    rows = _block_chain(_BLOCK_NEAR)
    base = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(rows, 100)
    inner = _inner_block().estimate(rows, 100)
    reference = _ReferenceOptionPriceCDF(**_option_curve_params()).estimate(rows, 100)
    assert list(base) == list(reference) and base["tail_completion"] == _BASE_COMPLETION
    assert list(inner) == list(reference)+["strikes_cut"] and inner["tail_completion"] == _BASE_COMPLETION
    assert "tails" not in base and "tails" not in inner


def test_tail_completed_adds_one_diagnostics_entry_after_the_inner_block_keys():
    rows = _block_chain(_BLOCK_NEAR)
    base, got = _tail_pair(rows)
    assert list(got) == list(base)+["tails"] and got["tail_completion"] == _TAIL_COMPLETION
    assert set(got["tails"]) == set(_SIDES)
    for side in got["tails"].values():
        assert set(side) == {"probability", "scale", "rule"} and side["rule"] in ("price", "interior")
        assert 0 < side["probability"] < .5 and side["scale"] > 0


def test_tail_completed_equals_the_base_on_a_complete_chain():
    rows = _block_chain(100*np.exp(np.linspace(-1.2, 1., 90)))
    base, got = _tail_pair(rows)
    assert base["eligible"] and got["eligible"]
    assert min(base["probabilities"][1], 1-base["probabilities"][-2]) < min(_option_curve_params()["probabilities"])
    assert got["quantiles"] == base["quantiles"]
    assert {key: value for key, value in got.items() if key not in ("tails", "tail_completion")} == {
        key: value for key, value in base.items() if key != "tail_completion"}


def test_tail_completed_moves_only_the_levels_beyond_the_knots_outward_and_nearer_the_truth():
    rows = _block_chain(_BLOCK_NEAR)
    base, got = _tail_pair(rows)
    levels = np.asarray(_option_curve_params()["probabilities"])
    c_low, c_high = _side_of(base, True)[0], _side_of(base, False)[0]
    inside = (levels >= c_low) & (levels <= 1-c_high)
    low, high = levels < c_low, levels > 1-c_high
    assert inside.sum() >= 3 and low.sum() >= 1 and high.sum() >= 1 and (low | high | inside).all()
    before, after = np.asarray(base["quantiles"]), np.asarray(got["quantiles"])
    np.testing.assert_array_equal(after[inside], before[inside])
    assert (after[low] < before[low]).all() and (after[high] > before[high]).all()
    assert (np.diff(after) >= 0).all()
    truth = _normal_truth(levels)
    far = low | high
    assert (np.abs(after-truth)[far] < .5*np.abs(before-truth)[far]).all()
    assert got["quantiles"][0] == pytest.approx(_normal_truth(.01), abs=.01)
    for key in ("probabilities", "log_returns", "mass", "forward_ratio", "strikes_cut"):
        assert got[key] == base[key]


def _implied_prices(out, levels, spot=100.):
    """Return the end put's and end call's prices the completed curve implies, by numerical integration.

    The grid carries the integral down to its smallest tail probability; the exponential tail beyond it is the
    analytic remainder from the diagnostics.
    """
    price = spot*np.exp(np.asarray(out["quantiles"]))
    result = []
    for low in (True, False):
        side = out["tails"]["low" if low else "high"]
        strike = spot*np.exp(out["log_returns"][0 if low else -1])
        a, s = side["probability"], side["scale"]
        beyond, value = (levels, price) if low else ((1-levels)[::-1], price[::-1])
        payoff = np.maximum(strike-value, 0.) if low else np.maximum(value-strike, 0.)
        keep = beyond <= .5
        beyond, payoff = beyond[keep], payoff[keep]
        near = float(np.sum((payoff[1:]+payoff[:-1])/2*np.diff(beyond)))
        edge = beyond[0]
        if low:
            far = strike*edge-strike*a**-s*edge**(1+s)/(1+s)
        else:
            assert s < 1
            far = strike*a**s*edge**(1-s)/(1-s)-strike*edge
        result.append(near+far)
    return result


def test_tail_completed_reprices_the_end_options_where_the_price_scale_is_the_smaller_one():
    rows = _block_chain(_BLOCK_NEAR)
    geometric = np.geomspace(1e-10, .5, 3000)
    levels = np.unique(np.r_[geometric, 1-geometric])
    got = _tail_completed(probabilities=levels).estimate(rows, 100)
    assert got["eligible"] and [got["tails"][side]["rule"] for side in _SIDES] == ["price", "price"]
    put, call = _implied_prices(got, levels)
    low, high = 100*np.exp(got["log_returns"][0]), 100*np.exp(got["log_returns"][-1])
    want_put = rows[(rows.strike == round(low)) & (rows.type == "put")].mark.iloc[0]
    want_call = rows[(rows.strike == round(high)) & (rows.type == "call")].mark.iloc[0]
    assert put == pytest.approx(want_put, rel=1e-3) and call == pytest.approx(want_call, rel=1e-3)


def test_tail_completed_caps_the_tail_at_the_interior_scale_when_the_end_price_implies_a_fatter_one():
    rows = _block_chain(_BLOCK_NEAR)
    plain = _tail_completed().estimate(rows, 100)
    assert [plain["tails"][side]["rule"] for side in _SIDES] == ["price", "price"]
    for strike, right in ((70., "put"), (130., "call")):                  # only the two end options change
        rows.loc[(rows.strike == strike) & (rows.type == right), "mark"] *= 1.2
    base, got = _tail_pair(rows)
    assert got["eligible"]
    for name, low in zip(_SIDES, (True, False)):
        c, knot, inner, scale = _side_of(base, low)
        side = got["tails"][name]
        assert side["rule"] == "interior"
        assert side["scale"] == pytest.approx(scale, rel=1e-12)
        assert side["probability"] == pytest.approx(c*scale/(abs(inner-knot)+scale), rel=1e-12)
    _assert_inside_the_cap(base, got, np.asarray(_option_curve_params()["probabilities"]))


def test_tail_completed_with_a_tiny_end_price_is_the_base_curve():
    rows = _block_chain(_BLOCK_NEAR)
    rows.loc[(rows.strike == 70.) & (rows.type == "put"), "mark"] = 1e-12
    rows.loc[(rows.strike == 130.) & (rows.type == "call"), "mark"] = 1e-12
    base, got = _tail_pair(rows)
    assert got["eligible"] and [got["tails"][side]["rule"] for side in _SIDES] == ["price", "price"]
    np.testing.assert_allclose(got["quantiles"], base["quantiles"], rtol=0, atol=1e-6)
    assert max(got["tails"][side]["probability"] for side in _SIDES) < 1e-5


@pytest.mark.parametrize("price", [0., -1., np.nan])
@pytest.mark.parametrize("broken", [("low",), ("high",), ("low", "high")])
def test_tail_completed_leaves_a_side_with_no_positive_end_price_exactly_as_the_base(price, broken):
    rows = _block_chain(_BLOCK_NEAR)
    base = _inner_block().estimate(rows, 100)
    p, u = np.asarray(base["probabilities"]), np.asarray(base["log_returns"])
    ends = {"low": (70., rows[(rows.strike == 70.) & (rows.type == "put")].mark.iloc[0]),
            "high": (130., rows[(rows.strike == 130.) & (rows.type == "call")].mark.iloc[0])}
    ends = {side: (strike, price if side in broken else value) for side, (strike, value) in ends.items()}
    proxy = _tail_completed()
    quantiles, name, extra = proxy._complete_tails(p, u, 100., ends["low"], ends["high"])
    plain, levels = np.interp(proxy.proxy_probabilities, p, u), proxy.proxy_probabilities
    assert name == _TAIL_COMPLETION
    for side, beyond in (("low", levels), ("high", 1-levels)):
        reach = beyond < (_side_of(base, side == "low")[0])
        if side in broken:
            assert extra["tails"][side] == {"probability": 0., "scale": None, "rule": "none"}
            np.testing.assert_array_equal(quantiles[reach], plain[reach])
        else:
            assert extra["tails"][side]["rule"] != "none" and (quantiles[reach] != plain[reach]).all()
    np.testing.assert_array_equal(quantiles[(levels >= .1) & (levels <= .9)], plain[(levels >= .1) & (levels <= .9)])


_KNOTS = (np.array([0., .2, .5, .8, 1.]), np.array([-.3, -.2, 0., .2, .3]))


def test_tail_completed_gives_the_interior_scale_where_the_end_price_breaks_the_no_arbitrage_bound():
    p, u = _KNOTS
    quantiles, _, extra = _tail_completed()._complete_tails(p, u, 100., (70., .2*70.), (130., .5))
    assert extra["tails"]["low"]["rule"] == "interior"                      # V = c K: no tail reprices it
    assert extra["tails"]["high"]["rule"] == "price"                        # a call has no such bound
    quantiles, _, extra = _tail_completed()._complete_tails(p, u, 100., (70., 40.), (130., 40.))
    assert extra["tails"]["low"]["rule"] == extra["tails"]["high"]["rule"] == "interior"
    assert np.isfinite(quantiles).all()
    _, _, extra = _tail_completed()._complete_tails(p, u, 100., (70., 5e-324), (130., 5e-324))
    assert [extra["tails"][side]["rule"] for side in _SIDES] == ["interior", "interior"]     # no root: no tail
    assert min(extra["tails"][side]["probability"] for side in _SIDES) > 0


def test_tail_completed_with_a_tail_probability_of_a_half_is_left_alone_without_a_numerical_warning():
    p, u = np.array([0., .5, .7, 1.]), np.array([-.3, -.1, .1, .3])
    proxy = _tail_completed()
    with np.errstate(all="raise"):
        quantiles, _, extra = proxy._complete_tails(p, u, 100., (70., .5), (130., .5))
    assert extra["tails"]["low"] == {"probability": 0., "scale": None, "rule": "none"}
    assert extra["tails"]["high"]["rule"] != "none"
    low = proxy.proxy_probabilities < .5
    np.testing.assert_array_equal(quantiles[low], np.interp(proxy.proxy_probabilities, p, u)[low])


@pytest.mark.parametrize("values, side", [
    (np.array([-.3, -.1, -.1, .2, .3]), "low"),             # the curve is flat inward of the end knot: scale 0
    (np.array([-.3, -.3, 0., .2, .3]), "low"),              # the end and the interior knot coincide: L = 0
    (np.array([-.3, -.2, 0., .3, .3]), "high")])
def test_tail_completed_leaves_a_side_alone_when_its_scale_or_length_is_not_positive(values, side):
    proxy = _tail_completed()
    quantiles, _, extra = proxy._complete_tails(_KNOTS[0], values, 100., (70., .5), (130., .5))
    assert extra["tails"][side] == {"probability": 0., "scale": None, "rule": "none"}
    other = "high" if side == "low" else "low"
    assert extra["tails"][other]["rule"] != "none"
    levels = proxy.proxy_probabilities
    reach = (levels if side == "low" else 1-levels) < .2
    np.testing.assert_array_equal(quantiles[reach], np.interp(levels, _KNOTS[0], values)[reach])


def test_tail_completed_gives_nan_quantiles_for_a_curve_that_is_not_nondecreasing():
    p, u = _KNOTS
    proxy = _tail_completed()
    quantiles, name, extra = proxy._complete_tails(p, np.array([-.1, -.2, 0., .2, .3]), 100., (70., .5), (130., .5))
    assert np.isnan(quantiles).all() and name == _TAIL_COMPLETION and extra["tails"]["low"]["rule"] != "none"
    bent = np.array([-.2, -.2005, 0., .2, .3])                              # the end knot barely above the interior one
    a = proxy._complete_tails(p, bent, 100., (70., .5), (130., .5))[2]["tails"]["low"]["probability"]
    inside = np.linspace(a, .2, 5)[1:-1]                                    # levels on the straight piece
    quantiles = _tail_completed(probabilities=inside)._complete_tails(p, bent, 100., (70., .5), (130., .5))[0]
    assert np.isnan(quantiles).all()                                        # a decrease of 1e-4 is still a decrease


def test_a_nonfinite_completed_curve_is_refused_by_the_estimates_own_rule(monkeypatch):
    monkeypatch.setattr(predictive_cdf._TailSide, "apply", lambda self, levels, quantiles: quantiles.fill(np.inf))
    got = _tail_completed().estimate(_block_chain(_BLOCK_NEAR), 100)
    assert got == {"eligible": False, "reasons": ["nonfinite_curve_diagnostics"]}


def test_tail_completed_leaves_a_side_alone_when_its_tail_probability_is_at_least_a_half():
    rows = _block_chain([97., 100., 103., 106.])
    base, got = _tail_pair(rows, min_wing_nodes=1, min_forward_pairs=3)
    assert base["eligible"] and got["eligible"]
    c_low, c_high = _side_of(base, True)[0], _side_of(base, False)[0]
    assert c_low >= .5 > c_high
    levels = np.asarray(_option_curve_params()["probabilities"])
    before, after = np.asarray(base["quantiles"]), np.asarray(got["quantiles"])
    np.testing.assert_array_equal(after[levels < c_low], before[levels < c_low])
    assert got["tails"]["low"] == {"probability": 0., "scale": None, "rule": "none"}
    assert got["tails"]["high"]["rule"] != "none" and (after[levels > 1-c_high] > before[levels > 1-c_high]).all()


def _plateau_chain():
    """``_block_chain`` to 115, then calls alone at 120, 125 and 130 on a line: the last slopes are equal."""
    rows = _block_chain(np.arange(70., 116., 5.))
    last = rows[(rows.strike == 115.) & (rows.type == "call")].mark.iloc[0]
    tail = pd.DataFrame({"strike": [120., 125., 130.], "type": "call", "mark": [last-.25, last-.5, last-.75]})
    return pd.concat([rows, tail], ignore_index=True)


def test_tail_completed_uses_the_estimators_own_interior_knot_on_a_high_side_plateau():
    rows = _plateau_chain()
    base, got = _tail_pair(rows)
    assert got["eligible"] and len(base["probabilities"]) < len(base["raw_midpoint_log_returns"])+2
    assert base["log_returns"][-2] != base["raw_midpoint_log_returns"][-1]       # the plateau dropped later knots
    c, knot, inner, scale = _side_of(base, False)
    assert inner == base["log_returns"][-2] and got["tails"]["high"]["rule"] != "none"
    a = got["tails"]["high"]["probability"]
    levels = np.linspace(1-c, 1-a, 7)[1:-1]
    for level in levels:
        want = knot+(inner-knot)*((1-level)-a)/(c-a)
        assert _tail_completed(probabilities=[level]).estimate(rows, 100)["quantiles"][0] == pytest.approx(
            want, abs=1e-12)
    dense = np.linspace(1-c-2e-4, 1-c+2e-4, 401)
    quantiles = np.asarray(_tail_completed(probabilities=dense).estimate(rows, 100)["quantiles"])
    assert np.diff(quantiles).max() < 1e-3 and (np.diff(quantiles) >= 0).all()    # no jump at 1 - c


def test_tail_completed_is_finite_nondecreasing_and_inside_the_cap_on_noisy_chains():
    levels = np.asarray(_option_curve_params()["probabilities"])
    checked = completed = 0
    for rows in _noisy_tail_chains(80, 20261128):
        base, got = _tail_pair(rows)
        assert base["eligible"] == got["eligible"] and base["reasons"] == got["reasons"]
        if not base["eligible"]:
            continue
        checked += 1
        quantiles = np.asarray(got["quantiles"])
        assert np.isfinite(quantiles).all() and (np.diff(quantiles) >= 0).all()
        _assert_inside_the_cap(base, got, levels)
        completed += sum(got["tails"][side]["rule"] != "none" for side in _SIDES)
    assert checked >= 40 and completed >= 40


def test_tail_completed_equals_the_study_class_on_a_seeded_batch(monkeypatch):
    folder = Path("/home/russell/data/index_options/runs/tail-completion-study/v20261128")
    monkeypatch.syspath_prepend(str(folder))
    study = pytest.importorskip("tail_study")
    reference = study.TailCappedCDF(**_option_curve_params())
    live = _tail_completed()
    compared = 0
    for rows in _noisy_tail_chains(80, 7):
        want, got = reference.estimate(rows, 100), live.estimate(rows, 100)
        assert got["eligible"] == want["eligible"]
        if "quantiles" in want:
            np.testing.assert_allclose(got["quantiles"], want["quantiles"], rtol=0, atol=1e-9)
            assert got["tail_completion"] == want["tail_completion"]
            compared += 1
    assert compared >= 40


def test_option_panel_refuses_quantile_field_collisions_and_missing_close_clock():
    params = {**_option_curve_params(), "required_multiplier": 100,
              "required_style": "american", "max_quote_age_seconds": 900}
    assert predictive_cdf.OptionCDFPanel.validate_params(dict(params, probabilities=[.5, .50001]))
    row = {"contract": "XYZ", "symbol": "XYZ", "root_symbol": "XYZ",
           "multiplier": 100, "contract_size": 100, "style": "american",
           "contract_terms_status": "metadata_present", "mark": 2, "strike": 100,
           "price_basis": "indicative_quote", "quote_timestamp": "2024-03-22T10:00:00Z"}
    node = predictive_cdf.OptionCDFPanel("panel", params)
    assert "unverified_entry_clock" in node._admission(row, {"spot": 100, "entry_close_at": None})
    assert "unverified_entry_clock" in node._admission(row, {"spot": 100})
    for stamp in ("NaT", "invalid", "2024-03-22T19:59:00"):
        malformed = dict(row, quote_timestamp=stamp)
        reasons = node._admission(malformed, {"spot": 100, "entry_close_at": "2024-03-22T20:00:00Z"})
        assert "invalid_quote_clock" in reasons


@pytest.mark.parametrize("day,expiry,reason", [
    ("2024-03-23", "2024-03-29", "non_session_entry"),
    ("2024-03-22", "2024-03-22", "nonpositive_horizon")])
def test_expiry_labels_retain_boundary_calendar_rejections(day, expiry, reason):
    node = predictive_cdf.ExpiryCloseLabels("labels", {"calendar": "XNYS", "asof": "2024-06-01T20:00:00Z"})
    out = node.run(None, {"bars": [{"symbol": "XYZ", "quote_date": day, "expiry": expiry,
                                   "price_basis": "trade_close"}], "snapshots": [], "prices": []})
    assert reason in out["records"][0]["label_reasons"]


# ---- ADR-0223: count-sized fold tables and the patience stop ---------------

HOLDOUT = '2020-02-24'  # day 54 of a 60-day daily panel: the last six days are held out


def _fold_rows(groups=('A',), n=60, lag=1):
    """Daily rows over ``n`` calendar days whose labels settle ``lag`` days later."""
    from datetime import date, timedelta
    rows = []
    for unit in groups:
        for i in range(n):
            day, settle = date(2020, 1, 1)+timedelta(days=i), date(2020, 1, 1)+timedelta(days=i+lag)
            rows.append({'unit': unit, 'date': day.isoformat(), 'end': settle.isoformat(),
                         'expiry': settle.isoformat(), 'h': 1, 'scale': 1., 't': float(i),
                         'y': ((i*7) % 11-5)/5, 'is_A': int(unit == 'A'),
                         'is_B': int(unit == 'B')})
    return rows


def _fold_table(tmp_path, rows, lag, **over):
    """Run the real ``rolling-origin-plan`` on the dev rows and pin its jsonl."""
    from dskit.pipeline.kinds_split import RollingOriginPlan
    params = {'date_field': 'date', 'end_field': 'end', 'holdout_start': HOLDOUT,
              'embargo_days': lag, 'val_n': 5, 'step_n': 5, 'train_n': 20,
              'warmup_folds': 1, **over}
    out = RollingOriginPlan('plan', params).run(
        None, {'records': [r for r in rows if r['end'] < HOLDOUT]})
    path = tmp_path/'folds.jsonl'
    path.write_text(''.join(json.dumps(r, sort_keys=True, separators=(',', ':'))+'\n'
                            for r in out['records']))
    spec = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'holdout_start': HOLDOUT, 'cal_n': 5, 'roles': ['warmup', 'scored']}
    return spec, out


def _fold_config(tmp_path, spec, name='out'):
    return {'features': ['h', 'scale', 't'], 'group': 'unit', 'date': 'date', 'end': 'end',
            'horizon': 'h', 'target': 'y', 'reference': 'scale', 'fold_table': spec,
            'output': str(tmp_path/name), 'samples': 41, 'tail_intervals': [[-2, -1], [1, 2]],
            'tail_points': 41, 'calibration_knots': 5,
            'bootstrap': {'blocks': [3], 'replicates': 10, 'seed': 4},
            'reference_model': 'reference', 'comparison_references': ['reference'],
            'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
            'models': {'reference': {
                'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
                'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
                'calibrate': True}}}


def _fold_setup(tmp_path, lag=1, **over):
    rows = _fold_rows(lag=lag)
    spec, plan = _fold_table(tmp_path, rows, lag, **over)
    return [r for r in rows if r['end'] < HOLDOUT], spec, plan


def test_year_study_config_identity_is_unchanged_by_the_fold_table_keys():
    from dskit.pipeline.base import config_hash
    c = {'features': ['h', 'scale'], 'group': 'unit', 'date': 'date', 'end': 'end',
         'horizon': 'h', 'target': 'y', 'reference': 'scale', 'years': [2017, 2019],
         'output': 'out', 'samples': 41, 'tail_intervals': [[-2, -1], [1, 2]],
         'tail_points': 41, 'calibration_knots': 5, 'development_end': 2017,
         'bootstrap': {'blocks': [3], 'replicates': 10, 'seed': 4},
         'reference_model': 'reference', 'comparison_references': ['reference'],
         'identity': ['unit', 'date', 'expiry'], 'series_identity': ['unit', 'expiry'],
         'models': {'reference': {
             'class': 'dskit.pipeline.libs.predictive_cdf:HorizonEmpiricalCDF',
             'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
             'calibrate': True}}}
    # Golden taken on 6394a41, before the fold-table keys existed.
    assert config_hash(ChronologicalCDFStudy(c), exclude=()) == (
        '095b0ebdc2d3c620c6e139b0ac90204ab30d3b54f50a627cc5d98136a6acca7a')


def test_year_hpo_document_is_not_rewritten_by_construction(tmp_path):
    config, _ = _hpo_fixture(tmp_path)
    assert CDFHyperparameterStudy(copy.deepcopy(config)).to_obj() == config


def test_fold_table_bands_follow_the_table_with_a_calibration_tail_and_label_purge(tmp_path):
    frame, spec, plan = _fold_setup(tmp_path)
    scores = ChronologicalCDFStudy(_fold_config(tmp_path, spec)).run(pd.DataFrame(frame))
    counts = json.loads((tmp_path/'out/counts.json').read_text())
    folds, seam = plan['records'], plan['metrics']['scored_start']
    assert [c['fold'] for c in counts] == [f['fold'] for f in folds]
    assert 'year' not in scores and set(scores.fold) == {f['fold'] for f in folds}
    days = sorted({r['date'] for r in frame})
    ends = {r['date']: r['end'] for r in frame}
    for count, fold in zip(counts, folds):
        train = [d for d in days if fold['train_start'] <= d <= fold['train_end']]
        tail = train[-5:]
        fit = [d for d in train[:-5] if ends[d] < tail[0]]
        cal = [d for d in tail if ends[d] < fold['val_start']]
        val = [d for d in days if fold['val_start'] <= d <= fold['val_end']]
        if fold['role'] == 'warmup':
            val = [d for d in val if ends[d] < seam]
        assert len(val) < 5 if fold['role'] == 'warmup' else len(val) == 5
        for name, want in (('fit', fit), ('cal', cal), ('val', val)):
            got = count[name]
            assert (got['n'], got['first'], got['last']) == (len(want), want[0], want[-1]), name
        assert count['fit']['latest_label'] < tail[0]
        assert count['cal']['latest_label'] < fold['val_start']
        assert set(scores[scores.fold == fold['fold']].date) == set(val)


def test_fold_table_purges_a_calibration_row_whose_label_reaches_the_validation_window(tmp_path):
    # The sha pins the table, not the frame: a re-read panel may carry labels that outrun the
    # plan's embargo, so the study's own cal-vs-val purge is what keeps val out of the monitor.
    frame, spec, plan = _fold_setup(tmp_path)
    last = plan['records'][-1]
    late = [r for r in frame if r['date'] == last['train_end']]
    assert len(late) == 1 and late[0]['end'] < last['val_start']  # the plan's embargo held
    late[0]['end'] = late[0]['expiry'] = last['val_start']  # now its label settles on val_start
    ChronologicalCDFStudy(_fold_config(tmp_path, spec)).run(pd.DataFrame(frame))
    cal = json.loads((tmp_path/'out/counts.json').read_text())[-1]['cal']
    days = sorted({r['date'] for r in frame})
    tail = [d for d in days if d <= last['train_end']][-5:]
    assert (cal['n'], cal['last']) == (4, tail[-2])  # the train_end day is gone, not just late
    assert cal['last'] < last['train_end'] and cal['latest_label'] < last['val_start']


def test_fold_table_drops_warmup_val_rows_whose_label_reaches_the_scored_seam(tmp_path):
    frame, spec, plan = _fold_setup(tmp_path, lag=3)
    scores = ChronologicalCDFStudy(_fold_config(tmp_path, spec)).run(pd.DataFrame(frame))
    seam = plan['metrics']['scored_start']
    warmup = scores[scores.fold == 1]
    assert len(warmup) and (warmup.end < seam).all()  # a label settling on the seam is cut
    first_scored = scores[scores.fold == 2]
    assert first_scored.date.min() == seam and len(first_scored.date.unique()) == 5


def test_fold_table_roles_choose_which_folds_are_fitted(tmp_path):
    frame, spec, plan = _fold_setup(tmp_path)
    spec['roles'] = ['scored']
    scores = ChronologicalCDFStudy(_fold_config(tmp_path, spec)).run(pd.DataFrame(frame))
    assert set(scores.fold) == {f['fold'] for f in plan['records'] if f['role'] == 'scored'}


@pytest.mark.parametrize(('mutate', 'match'), [
    (lambda c: c.update(years=[2017]), 'exactly one'),
    (lambda c: c.pop('fold_table'), 'missing keys'),
    (lambda c: c.update(development_end=1), 'development_end'),
    (lambda c: c['fold_table'].update(sha256='0'*64), 'sha256'),
    (lambda c: c['fold_table'].pop('cal_n'), 'cal_n'),
    (lambda c: c['fold_table'].update(cal_n=0), 'cal_n'),
    (lambda c: c['fold_table'].update(cal_n=True), 'cal_n'),
    (lambda c: c['fold_table'].update(roles=[]), 'roles'),
    (lambda c: c['fold_table'].update(roles=['validation']), 'roles'),
    (lambda c: c['fold_table'].update(roles=['scored', 'scored']), 'roles'),
    (lambda c: c['fold_table'].update(holdout_start='2020-02-30'), 'holdout_start'),
    (lambda c: c['fold_table'].update(holdout_start='2020-02-10'), 'holdout'),
    (lambda c: c['fold_table'].update(surprise=1), 'fold_table'),
])
def test_fold_table_config_is_default_deny_and_pins_the_file(tmp_path, mutate, match):
    _, spec, _ = _fold_setup(tmp_path)
    config = _fold_config(tmp_path, spec)
    mutate(config)
    with pytest.raises(ValueError, match=match):
        ChronologicalCDFStudy(config)


def test_fold_table_refuses_a_table_edited_after_it_was_pinned(tmp_path):
    _, spec, _ = _fold_setup(tmp_path)
    path = tmp_path/'folds.jsonl'
    path.write_text(path.read_text().replace('"warmup"', '"scored"', 1))
    with pytest.raises(ValueError, match='sha256'):
        ChronologicalCDFStudy(_fold_config(tmp_path, spec))


@pytest.mark.parametrize('late', [
    {'date': HOLDOUT, 'end': '2020-02-25'},          # entered on the first holdout day
    {'date': '2020-02-23', 'end': HOLDOUT},          # label settles on the first holdout day
])
def test_fold_table_refuses_holdout_rows_before_any_output(tmp_path, late):
    frame, spec, _ = _fold_setup(tmp_path)
    frame = pd.DataFrame(frame + [{**frame[0], **late, 'expiry': late['end']}])
    with pytest.raises(ValueError, match='holdout'):
        ChronologicalCDFStudy(_fold_config(tmp_path, spec)).run(frame)
    assert not (tmp_path/'out').exists()


class _SpyCDF(HorizonEmpiricalCDF):
    """Records what the fit was given: the training rows and the monitor rows."""
    seen = []

    def fit(self, x, y, cal_x, cal_y):
        type(self).seen.append((np.array(x)[:, 2], np.array(cal_x)[:, 2]))
        return super().fit(x, y, cal_x, cal_y)


def test_fit_receives_the_calibration_slice_never_the_scored_window(tmp_path, monkeypatch):
    frame, spec, plan = _fold_setup(tmp_path)
    monkeypatch.setattr(predictive_cdf, '_SpyCDF', _SpyCDF, raising=False)
    _SpyCDF.seen = []
    config = _fold_config(tmp_path, spec)
    config['models']['spy'] = {'class': 'dskit.pipeline.libs.predictive_cdf:_SpyCDF',
                               'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
                               'calibrate': False}
    ChronologicalCDFStudy(config).run(pd.DataFrame(frame))
    index = {r['date']: r['t'] for r in frame}
    assert len(_SpyCDF.seen) == len(plan['records'])
    for (train_t, monitor_t), fold in zip(_SpyCDF.seen, plan['records']):
        window = [index[d] for d in index if fold['train_start'] <= d <= fold['train_end']]
        assert set(monitor_t) <= set(window) and len(set(monitor_t)) <= 5
        assert max(train_t) < min(monitor_t)
        assert max(monitor_t) < index[fold['val_start']]


def _fold_hpo_fixture(tmp_path, lag=1):
    rows = _fold_rows(groups=('A', 'B'), lag=lag)
    spec, plan = _fold_table(tmp_path, rows, lag)
    config = _fold_config(tmp_path, spec, 'unused')
    config['features'] = ['h', 'scale', 'is_A', 'is_B']
    candidate = {'class': 'dskit.pipeline.libs.predictive_cdf:MixtureMLPCDF',
                 'params': {'components': 1, 'hidden': [3], 'epochs': 1, 'seeds': [11],
                            'device': 'cpu'}, 'calibrate': True, 'pooled': False}
    experiment = {
        'output': str(tmp_path/'hpo'), 'final_seeds': [11, 29], 'screen_seed': 11,
        'max_candidates': 1, 'candidates': {'candidate': candidate},
        'candidate_labels': {'candidate': {'sharing': 'separate', 'family': 'normal',
                                           'bundle': 'a'}},
        'axes': {'sharing': ['separate'], 'family': ['normal'], 'bundle': ['a']},
        'task_features': {'A': 'is_A', 'B': 'is_B'},
        'resolutions': {'screen_samples': 21, 'final_samples': 41, 'tail_points': 41,
                        'integration_points': 21, 'audit_samples': [21, 41, 81],
                        'audit_rows': 2},
        'expected_cells': {k: {'A': [1], 'B': [1]} for k in ['development', 'evaluation']},
        'search_partitions': {'separate': ['candidate']}}
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    return {'study': config, 'experiment': experiment}, frame, plan


def test_hpo_selects_on_warmup_folds_and_evaluates_on_scored_folds_only(tmp_path):
    config, frame, plan = _fold_hpo_fixture(tmp_path)
    study = CDFHyperparameterStudy(config)
    seam = plan['metrics']['scored_start']
    warm = {f['fold'] for f in plan['records'] if f['role'] == 'warmup'}
    scored = {f['fold'] for f in plan['records'] if f['role'] == 'scored'}
    provenance = {'sources': {'test': 'pinned'}, 'readers': {'fixture': 1}}
    study.run(frame, stage='search', partition='separate', provenance=provenance)
    search = pd.read_parquet(tmp_path/'hpo/search/separate/scores.parquet')
    assert set(search.fold) == warm and (search.end < seam).all()
    selected = study.run(frame, stage='select', provenance=provenance)
    assert selected['variants']['reference'] == 'raw'
    study.run(frame, stage='evaluate', partition='development', provenance=provenance)
    study.run(frame, stage='evaluate', partition='later', provenance=provenance)
    development = pd.read_parquet(tmp_path/'hpo/evaluate/development/scores.parquet')
    later = pd.read_parquet(tmp_path/'hpo/evaluate/later/scores.parquet')
    assert set(development.fold) == warm and set(later.fold) == scored
    assert later.date.min() == seam and (development.end < seam).all()
    report = study.run(frame, stage='report', provenance=provenance)
    assert report['selected_variants_from_development'] == selected['variants']
    assert (tmp_path/'hpo/report/skill_by_index_fold.csv').exists()


@pytest.mark.parametrize(('mutate', 'match'), [
    (lambda c: c['experiment'].update(development_years=[2017]), 'derived'),
    (lambda c: c['experiment'].update(label_cutoff='2020-02-01'), 'derived'),
    (lambda c: c['experiment'].update(
        evaluation_partitions={'development': [1], 'later': [2]}), 'derived'),
    (lambda c: c['study']['fold_table'].update(roles=['warmup']), 'both'),
    (lambda c: c['study']['fold_table'].update(roles=['scored']), 'both'),
])
def test_hpo_fold_table_derives_partitions_and_refuses_year_keys(tmp_path, mutate, match):
    config, _, _ = _fold_hpo_fixture(tmp_path)
    mutate(config)
    with pytest.raises(ValueError, match=match):
        CDFHyperparameterStudy(config)


def test_hpo_needs_warmup_folds_to_select_on(tmp_path):
    config, _, _ = _fold_hpo_fixture(tmp_path)
    spec, _ = _fold_table(tmp_path, _fold_rows(groups=('A', 'B')), 1, warmup_folds=0)
    config['study']['fold_table'] = spec
    with pytest.raises(ValueError, match='warmup'):
        CDFHyperparameterStudy(config)


def test_hpo_refuses_a_frame_holding_holdout_rows_at_every_stage(tmp_path):
    config, frame, _ = _fold_hpo_fixture(tmp_path)
    late = {**frame.iloc[0].to_dict(), 'date': HOLDOUT, 'end': '2020-02-25',
            'expiry': '2020-02-25'}
    frame = pd.concat([frame, pd.DataFrame([late])], ignore_index=True)
    study = CDFHyperparameterStudy(config)
    for stage, partition in (('search', 'separate'), ('select', None), ('report', None)):
        with pytest.raises(ValueError, match='holdout'):
            study.run(frame, stage=stage, partition=partition, provenance={'x': 1})


def _patience_model(**over):
    settings = dict(components=1, hidden=[3], epochs=6, batch_size=4, seeds=[3],
                    device='cpu', deterministic=True, patience=2)
    return MixtureMLPCDF(**{**settings, **over})


def _training_rows(n=12):
    x = np.linspace(-1, 1, n)[:, None]
    return x, np.sin(3*x[:, 0])


def _script_monitor(monkeypatch, values):
    """Replace the monitor loss by a script, keeping each epoch's weights."""
    snapshots, script = [], iter(values)

    def scripted(self, model, monitor):
        snapshots.append({k: v.detach().clone() for k, v in model.state_dict().items()})
        return next(script)
    monkeypatch.setattr(MixtureMLPCDF, '_monitor_loss', scripted)
    return snapshots


@pytest.mark.parametrize('bad', [0, -1, True, 1.5, '3'])
def test_patience_is_default_deny(bad):
    with pytest.raises(ValueError, match='patience'):
        _patience_model(patience=bad)


def test_patience_stops_after_the_wait_and_restores_the_best_weights(monkeypatch):
    pytest.importorskip('torch')
    import torch
    snapshots = _script_monitor(monkeypatch, [5., 4., 3., 3.5, 3.2, 9.])
    x, y = _training_rows()
    model = _patience_model().fit(x, y, x, y)
    assert len(model.losses[0]) == 5 and model.best_epochs == [3]  # strict improvement only
    assert len(snapshots) == 5
    for name, value in model.models[0].state_dict().items():
        assert torch.equal(value, snapshots[2][name])


def test_reaching_the_epoch_ceiling_before_the_wait_is_exhausted_raises(monkeypatch):
    pytest.importorskip('torch')
    x, y = _training_rows()
    _script_monitor(monkeypatch, [3., 2., 1.])  # still improving at the ceiling
    with pytest.raises(ValueError, match='patience'):
        _patience_model(epochs=3).fit(x, y, x, y)
    _script_monitor(monkeypatch, [1., 2., 2.])  # stalled, but the wait is not over
    with pytest.raises(ValueError, match='patience'):
        _patience_model(epochs=3, patience=3).fit(x, y, x, y)


def test_monitor_loss_is_the_likelihood_of_the_calibration_rows_only():
    pytest.importorskip('torch')
    from scipy.stats import norm
    x, y = _training_rows()
    cal_x, cal_y = x[::2]+.05, y[::2]+3.  # a different population: it must be the one watched
    model = _patience_model(epochs=60, patience=3).fit(x, y, cal_x, cal_y)
    curve = model.curve(cal_x)
    density = (curve.weights*norm.pdf(cal_y[:, None], curve.means, curve.scales)).sum(1)
    assert min(model.monitor_losses[0]) == pytest.approx(-np.log(density).mean(), rel=1e-4)
    assert len(model.losses[0]) == model.best_epochs[0]+3 < 60


def test_absent_patience_keeps_fixed_epochs_and_the_equivalence_digest():
    torch = pytest.importorskip('torch')
    del torch
    from dskit.pipeline.libs.predictive_cdf import TorchCDF
    params = {'encoder': {'kind': 'mlp'},
              'losses': [{'kind': 'nll', 'weight': .1}, {'kind': 'decision_brier', 'weight': 1.}],
              'components': 2, 'hidden': [4], 'epochs': 2, 'batch_size': 4, 'seeds': [3],
              'device': 'cpu', 'deterministic': True}
    settings = TorchCDF(**params)._equivalence_settings()
    assert 'patience' not in settings  # state digests of existing models are unchanged
    assert hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest() == (
        'cb0130d0d6a4bb353ba21f535b38e06f742b4727278defc8966983117458d759')
    assert TorchCDF(**params, patience=2)._equivalence_settings()['patience'] == 2
    x, y = _training_rows()
    assert len(MixtureMLPCDF(components=1, hidden=[3], epochs=4, seeds=[3], device='cpu')
               .fit(x, y, x, y).losses[0]) == 4


def test_torch_cdf_monitors_the_composite_on_the_attached_calibration_context():
    pytest.importorskip('torch')
    context = _wing_context()+_wing_context()+_wing_context()
    for i, record in enumerate(context):
        record['identity'] = [str(i)]
    cal_context = context[:8]
    x = np.random.default_rng(1).normal(size=(12, 3))
    y = np.linspace(-1.5, 1.5, 12)
    model = predictive_cdf.TorchCDF(
        encoder={'kind': 'mlp'}, components=2, hidden=[4], epochs=400, batch_size=5,
        seeds=[3], device='cpu', deterministic=True, patience=3, learning_rate=.05,
        losses=[{'kind': 'crps', 'weight': 1.}, {'kind': 'wing_twcrps', 'weight': .5}])
    with pytest.raises(ValueError, match='context'):
        model.fit(x, y, x[:8], y[:8])  # no context attached: nothing to train or monitor
    model.fit_decision_context(context, cal_context).fit(x, y, x[:8], y[:8]+.4)
    report = model.loss_report(x[:8], y[:8]+.4, cal_context)
    assert min(model.monitor_losses[0]) == pytest.approx(report['composite'], rel=1e-4)
    state = model._research_state()
    assert state['patience'] == 3 and state['best_epoch_by_seed'] == model.best_epochs
    assert state['epochs_run_by_seed'] == [len(model.losses[0])] and state['stopped_by_patience'] is True
    short = _wing_context()
    for i, record in enumerate(short):
        record['identity'] = [f'c{i}']
    with pytest.raises(ValueError, match='calibration'):
        model.fit_decision_context(context, short).fit(x, y, x[:8], y[:8])


def test_patience_is_refused_where_it_cannot_monitor():
    pytest.importorskip('torch')
    x, y = _training_rows()
    contexts = [_decision_context(('SPY', f'2020-01-{i+1:02}', '2020-02-21')) for i in range(12)]
    with pytest.raises(ValueError, match='patience'):
        DecisionWeightedMixtureMLPCDF(
            components=1, hidden=[3], epochs=2, seeds=[3], device='cpu', patience=1
        ).fit_decision_context(contexts, contexts).fit(x, y, x, y)
    with pytest.raises(ValueError, match='patience'):
        SetMixtureCDF(nodes=1, node_features=1, tensor_indices=[0], mask_indices=[1],
                      context_indices=[2], device='cpu', patience=1)


def test_study_refuses_patience_with_a_second_calibration_map(tmp_path):
    _, spec, _ = _fold_setup(tmp_path)
    config = _fold_config(tmp_path, spec)
    config['models']['net'] = {
        'class': 'dskit.pipeline.libs.predictive_cdf:MixtureMLPCDF',
        'params': {'components': 1, 'hidden': [3], 'epochs': 4, 'seeds': [3], 'device': 'cpu',
                   'patience': 2}, 'calibrate': True}
    with pytest.raises(ValueError, match='second map'):
        ChronologicalCDFStudy(config)
    config['models']['net']['calibrate'] = False
    ChronologicalCDFStudy(config)


def test_fold_roles_agree_with_the_plan_kind():
    from dskit.pipeline import kinds_split
    assert predictive_cdf._FoldPlan.ROLES == (kinds_split._ROLE_WARMUP, kinds_split._ROLE_SCORED)


@pytest.mark.parametrize(('edit', 'match'), [
    (lambda rows: [{**r, 'role': 'warmup'} for r in rows], 'scored fold'),
    (lambda rows: [{**rows[0], 'role': 'scored'}]+[{**r, 'role': 'warmup'} for r in rows[1:]],
     'every warmup fold before it'),
    (lambda rows: rows+rows[:1], 'unique folds'),
    (lambda rows: [{k: v for k, v in rows[0].items() if k != 'val_end'}]+rows[1:], 'plan fold'),
    (lambda rows: [{**rows[0], 'val_start': rows[0]['train_start']}]+rows[1:], 'plan fold'),
])
def test_fold_table_refuses_rows_that_are_not_an_ordered_plan(tmp_path, edit, match):
    _, spec, plan = _fold_setup(tmp_path)
    path = tmp_path/'folds.jsonl'
    path.write_text(''.join(json.dumps(r, sort_keys=True)+'\n' for r in edit(plan['records'])))
    spec['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match=match):
        ChronologicalCDFStudy(_fold_config(tmp_path, spec))


def test_fold_table_pooled_models_fit_once_per_fold_on_the_pooled_bands(tmp_path, monkeypatch):
    rows = _fold_rows(groups=('A', 'B'))
    spec, plan = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_SpyCDF', _SpyCDF, raising=False)
    _SpyCDF.seen = []
    config = _fold_config(tmp_path, spec)
    config['models']['spy'] = {'class': 'dskit.pipeline.libs.predictive_cdf:_SpyCDF',
                               'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
                               'calibrate': False, 'pooled': True}
    ChronologicalCDFStudy(config).run(frame)
    assert len(_SpyCDF.seen) == len(plan['records'])  # once per fold, not per group and fold
    for train_t, monitor_t in _SpyCDF.seen:
        assert max(train_t) < min(monitor_t)


# ---- ADR-0236 amendment (owner option B, 2026-10-04): a task enters once seen ----------------

LATE = '2020-01-24'  # fold 1's val_start: B lists here, so folds 1-2 hold no B fit row


def _late_rows(start=LATE, missing=()):
    """Group A on every day; group B only from ``start``, and never on the ``missing`` days."""
    return [r for r in _fold_rows(groups=('A', 'B'))
            if r['unit'] == 'A' or (r['date'] >= start and r['date'] not in missing)]


def _restated_bands(fold, days, ends, seam, cal_n=5):
    """A fold's fit, calibration and evaluation dates, restated from ADR-0223's rule."""
    train = [d for d in days if fold['train_start'] <= d <= fold['train_end']]
    tail = train[-cal_n:]
    fit = [d for d in train[:-cal_n] if ends[d] < tail[0]]
    cal = [d for d in tail if ends[d] < fold['val_start']]
    val = [d for d in days if fold['val_start'] <= d <= fold['val_end']]
    if fold['role'] == 'warmup':
        val = [d for d in val if ends[d] < seam]
    return fit, cal, val


class _TaskSpyCDF(HorizonEmpiricalCDF):
    """Records the task flag (the last input) of every fit and monitor row it is given."""
    seen = []

    def fit(self, x, y, cal_x, cal_y):
        type(self).seen.append((set(np.array(x)[:, -1]), set(np.array(cal_x)[:, -1])))
        return super().fit(x, y, cal_x, cal_y)


def _admission_config(tmp_path, spec, minimum=None, calibrate=False):
    config = _fold_config(tmp_path, spec)
    config['features'] = ['h', 'scale', 't', 'is_B']
    config['models']['reference']['calibrate'] = calibrate
    config['models']['spy'] = {'class': 'dskit.pipeline.libs.predictive_cdf:_TaskSpyCDF',
                               'params': {'horizon_index': 0, 'reference_index': 1, 'knots': 41},
                               'calibrate': False, 'pooled': True}
    if minimum is not None:
        config['min_task_fit_rows'] = minimum
    return config


def test_an_undeclared_minimum_keeps_the_every_band_refusal(tmp_path, monkeypatch):
    # Owner: the default keeps today's behaviour. A late task's empty fit band refuses,
    # and so does an empty calibration band.
    rows = _late_rows()
    spec, _ = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_TaskSpyCDF', _TaskSpyCDF, raising=False)
    with pytest.raises(ValueError, match='empty band: B 1'):
        ChronologicalCDFStudy(_admission_config(tmp_path, spec)).run(frame)
    holes = {f'2020-01-{d}' for d in (28, 29, 30, 31)} | {'2020-02-01'}
    rows = _late_rows(start='2020-01-01', missing=holes)   # fold 3: no B calibration row
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    config = _admission_config(tmp_path, spec)
    config['output'] = str(tmp_path/'cal-hole')
    with pytest.raises(ValueError, match='empty band: B 3'):
        ChronologicalCDFStudy(config).run(frame)


@pytest.mark.parametrize(('minimum', 'waits'), [(1, [1, 2]), (4, [1, 2, 3])])
def test_a_late_task_waits_until_its_fit_band_holds_min_task_fit_rows(
        tmp_path, monkeypatch, minimum, waits):
    rows = _late_rows()
    spec, plan = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_TaskSpyCDF', _TaskSpyCDF, raising=False)
    _TaskSpyCDF.seen = []
    scores = ChronologicalCDFStudy(_admission_config(tmp_path, spec, minimum)).run(frame)
    days, ends = sorted(frame.date.unique()), dict(zip(frame.date, frame.end))
    late = set(frame[frame.unit == 'B'].date)
    seam, floor = plan['metrics']['scored_start'], minimum or 1
    want, ledger = [], json.loads((tmp_path/'out/admission.json').read_text())
    assert len(_TaskSpyCDF.seen) == len(plan['records'])  # the pooled fit still runs once a fold
    for fold, (fit_flags, monitor_flags) in zip(plan['records'], _TaskSpyCDF.seen):
        fit, cal, val = [[d for d in band if d in late]
                         for band in _restated_bands(fold, days, ends, seam)]
        joined = len(fit) >= floor
        got = scores[(scores.fold == fold['fold']) & (scores.unit == 'B')]
        assert set(got.date) == (set(val) if joined else set()), fold['fold']
        assert set(got.model) == ({'reference', 'spy'} if joined and val else set())
        assert (1 in monitor_flags) == (joined and bool(cal))   # the monitor waits too
        assert (1 in fit_flags) == (joined and bool(fit))      # it sits the fold out
        if not joined:
            want.append({'group': 'B', 'fold': fold['fold'], 'reason': 'waiting',
                         'fit_rows': len(fit), 'calibration_rows': len(cal),
                         'evaluation_rows': len(val), 'dropped_fit_rows': len(fit),
                         'dropped_calibration_rows': len(cal),
                         'dropped_evaluation_rows': len(val)})
    assert [w['fold'] for w in want] == waits                   # the fixture exercises the rule
    assert any(w['fit_rows'] for w in want) or floor == 1      # a waiting fit band is dropped
    assert ledger == {'min_task_fit_rows': floor, 'split': 'fold', 'not_evaluated': want,
                      'dropped_rows': {band: sum(w[f'dropped_{band}_rows'] for w in want)
                                       for band in ('fit', 'calibration', 'evaluation')}}
    assert not (scores.unit == 'A').groupby(scores.fold).sum().eq(0).any()  # A never waits


@pytest.mark.parametrize('value', [0, -1, True, 1.5, '4', None])
def test_min_task_fit_rows_is_an_integer_of_at_least_one(tmp_path, value):
    _, spec, _ = _fold_setup(tmp_path)
    config = _fold_config(tmp_path, spec)
    config['min_task_fit_rows'] = value
    with pytest.raises(ValueError, match='min_task_fit_rows'):
        ChronologicalCDFStudy(config)
    config['min_task_fit_rows'] = 1
    ChronologicalCDFStudy(config)


def test_an_admitted_task_without_evaluation_rows_is_skipped_and_without_calibration_is_scored(
        tmp_path, monkeypatch):
    # B misses 01-28..02-02: fold 2 holds no B evaluation row; fold 3 holds no B calibration row.
    missing = {f'2020-01-{d}' for d in (28, 29, 30, 31)} | {'2020-02-01', '2020-02-02'}
    rows = _late_rows(start='2020-01-01', missing=missing)
    spec, plan = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_TaskSpyCDF', _TaskSpyCDF, raising=False)
    _TaskSpyCDF.seen = []
    scores = ChronologicalCDFStudy(_admission_config(tmp_path, spec, 4)).run(frame)
    b = scores[scores.unit == 'B']
    assert 2 not in set(b.fold) and set(b[b.fold == 3].date) == {
        '2020-02-03', '2020-02-04', '2020-02-05', '2020-02-06', '2020-02-07'}
    text = (tmp_path/'out/counts.json').read_text()
    counts = json.loads(text)
    entry = next(c for c in counts if c['group'] == 'B' and c['fold'] == 3)
    assert entry['cal']['n'] == 0 and entry['val']['n'] == 5
    assert entry['cal']['first'] is None and 'NaN' not in text   # strict JSON
    ledger = json.loads((tmp_path/'out/admission.json').read_text())
    assert ledger['not_evaluated'] == [{
        'group': 'B', 'fold': 2, 'reason': 'no_evaluation_rows', 'fit_rows': 14,
        'calibration_rows': 5, 'evaluation_rows': 0, 'dropped_fit_rows': 0,
        'dropped_calibration_rows': 0, 'dropped_evaluation_rows': 0}]
    calibrated = _admission_config(tmp_path, spec, 4, calibrate=True)
    calibrated['output'] = str(tmp_path/'calibrated')
    with pytest.raises(ValueError, match='empty calibration band: B 3'):
        ChronologicalCDFStudy(calibrated).run(frame)
    # A per-group fit is handed its calibration rows unless its class declares it ignores
    # them: ScaledEmpiricalCDF learns its shape there, flagged or not.
    scaled = _admission_config(tmp_path, spec, 4)
    scaled['output'] = str(tmp_path/'scaled')
    scaled['models']['scaled'] = {
        'class': 'dskit.pipeline.libs.predictive_cdf:ScaledEmpiricalCDF',
        'params': {'alpha': 1., 'floor': .01, 'knots': 11}, 'calibrate': False}
    with pytest.raises(ValueError, match=r"empty calibration band: B 3, which \['scaled'\]"):
        ChronologicalCDFStudy(scaled).run(frame)


def test_the_ledger_lists_a_task_with_no_row_in_a_fold(tmp_path, monkeypatch):
    # B lists after fold 1's bands: it holds no row there, nothing is dropped, it is listed.
    rows = _late_rows(start='2020-02-10')
    spec, _ = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_TaskSpyCDF', _TaskSpyCDF, raising=False)
    ChronologicalCDFStudy(_admission_config(tmp_path, spec, 4)).run(frame)
    ledger = json.loads((tmp_path/'out/admission.json').read_text())
    assert ledger['not_evaluated'][0] == {
        'group': 'B', 'fold': 1, 'reason': 'waiting', 'fit_rows': 0, 'calibration_rows': 0,
        'evaluation_rows': 0, 'dropped_fit_rows': 0, 'dropped_calibration_rows': 0,
        'dropped_evaluation_rows': 0}


def test_a_waiting_task_with_a_row_or_two_never_reaches_a_pooled_booster(tmp_path):
    # Review round 3: LightGBM cannot bin a task under three rows, and a waiting ticker's
    # few fit rows used to train the pooled fit; it now sits the fold out entirely.
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    rows = _late_rows(start='2020-01-20')          # fold 2 holds B's first two fit rows
    spec, _ = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    config = _fold_config(tmp_path, spec)
    config.update(features=['h', 'scale', 't', 'is_A', 'is_B'], min_task_fit_rows=4)
    config['models']['reference']['calibrate'] = False
    config['models']['boost'] = {
        'class': 'dskit.pipeline.libs.predictive_cdf:BoostedTorchCDF', 'calibrate': False,
        'pooled': True, 'params': {
            'losses': [{'kind': 'crps', 'weight': 1.}, {'kind': 'tail_crps', 'weight': 1.}],
            'components': 1, 'n_estimators': 3, 'num_leaves': 2, 'min_data_in_leaf': 2,
            'device': 'cpu', 'head_features': [3, 4], 'feature_indices': [2]}}
    scores = ChronologicalCDFStudy(config).run(frame)
    ledger = json.loads((tmp_path/'out/admission.json').read_text())
    fold2 = next(r for r in ledger['not_evaluated'] if r['fold'] == 2)
    assert (fold2['group'], fold2['fit_rows'], fold2['dropped_fit_rows']) == ('B', 2, 2)
    assert set(scores[scores.unit == 'B'].fold) == {3, 4, 5, 6}


def test_the_year_grammar_admits_a_task_by_the_same_rule(tmp_path):
    config, frame = _hpo_fixture(tmp_path)
    study = dict(config['study'], output=str(tmp_path/'years'), min_task_fit_rows=1)
    frame = frame[(frame.unit == 'A') | (frame.date >= '2016-01-01')]
    scores = ChronologicalCDFStudy(study).run(frame)
    assert set(scores[scores.unit == 'B'].year) == {2019}
    ledger = json.loads((tmp_path/'years/admission.json').read_text())
    assert ledger['not_evaluated'] == [{
        'group': 'B', 'year': 2017, 'reason': 'waiting', 'fit_rows': 0,
        'calibration_rows': 5, 'evaluation_rows': 5, 'dropped_fit_rows': 0,
        'dropped_calibration_rows': 5, 'dropped_evaluation_rows': 5}]


def test_a_run_writes_its_scores_and_counts_once(tmp_path, monkeypatch):
    # ADR-0236 amendment 2: rewriting both after every group made a pooled run quadratic.
    rows = _late_rows(start='2020-01-01')
    spec, plan = _fold_table(tmp_path, rows, 1)
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    monkeypatch.setattr(predictive_cdf, '_TaskSpyCDF', _TaskSpyCDF, raising=False)
    import pathlib
    written, write, text = [], pd.DataFrame.to_parquet, pathlib.Path.write_text
    monkeypatch.setattr(pd.DataFrame, 'to_parquet',
                        lambda self, path, **kw: written.append(str(path).rsplit('/', 1)[-1])
                        or write(self, path, **kw))
    monkeypatch.setattr(pathlib.Path, 'write_text',
                        lambda self, data, **kw: written.append(self.name) or text(self, data, **kw))
    scores = ChronologicalCDFStudy(_admission_config(tmp_path, spec, 4)).run(frame)
    assert written.count('scores.parquet') == written.count('counts.json') == 1
    stored = pd.read_parquet(tmp_path/'out/scores.parquet')
    pd.testing.assert_frame_equal(stored, scores.reset_index(drop=True))
    counts = json.loads((tmp_path/'out/counts.json').read_text())
    assert len(counts) == 2*len(plan['records'])  # every group and fold, in loop order


def test_a_composite_fit_drops_its_attached_contexts_and_a_refit_needs_them_again():
    # ADR-0236 amendment 2: a pooled study keeps every fold's model; the per-row
    # inventories must not ride along.
    pytest.importorskip("torch")
    n = 24
    x, y = np.random.default_rng(3).normal(size=(n, 4)), np.random.default_rng(4).normal(size=n)
    context = _zoo_context(n)
    for model in (_zoo_torch("mlp"), _boosted()):
        fitted = model.fit_decision_context(context, context).fit(x, y, x, y)
        assert fitted._fit_context is None and fitted._cal_context is None
        assert fitted.curve(x).cdf(np.zeros((n, 1))).shape == (n, 1)
        with pytest.raises(ValueError, match="context was not attached"):
            fitted.fit(x, y, x, y)


def test_a_mixture_curve_never_runs_a_full_garbage_collection(monkeypatch):
    # It cost ~0.1 s a call, seven calls per model and ticker-fold in a pooled study.
    import gc
    pytest.importorskip("torch")
    n = 24
    x, y = np.random.default_rng(3).normal(size=(n, 4)), np.random.default_rng(4).normal(size=n)
    model = _zoo_torch("mlp").fit_decision_context(_zoo_context(n), _zoo_context(n))
    model.fit(x, y, x, y)
    calls = []
    monkeypatch.setattr(gc, "collect", lambda *a: calls.append(1) or 0)
    model.curve(x)
    assert calls == []


def test_hpo_expected_cells_stage_outputs_and_report_carry_the_admission(tmp_path):
    config, _, plan = _fold_hpo_fixture(tmp_path)
    rows = _late_rows()
    frame = pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])
    config['study']['min_task_fit_rows'] = 4
    config['experiment']['expected_cells'] = {'development': {'A': [1]},
                                              'evaluation': {'A': [1], 'B': [1]}}
    study = CDFHyperparameterStudy(config)
    provenance = {'sources': {'test': 'pinned'}}
    for stage, partition in (('search', 'separate'), ('select', None),
                             ('evaluate', 'development'), ('evaluate', 'later'),
                             ('report', None)):
        study.run(frame, stage=stage, partition=partition, provenance=provenance)
    search = json.loads((tmp_path/'hpo/search/separate/admission.json').read_text())
    assert [(r['group'], r['fold']) for r in search['not_evaluated']] == [('B', 1)]
    report = json.loads((tmp_path/'hpo/report/admission.json').read_text())
    assert {name: [(r['group'], r['fold'], r['reason']) for r in part['not_evaluated']]
            for name, part in report.items()} == {
        'development': [('B', 1, 'waiting')],
        'later': [('B', 2, 'waiting'), ('B', 3, 'waiting')]}
    later = pd.read_parquet(tmp_path/'hpo/evaluate/later/scores.parquet')
    assert set(later[later.unit == 'B'].fold) == {4, 5, 6}
    config['experiment']['expected_cells']['development']['B'] = [1]
    config['experiment']['output'] = str(tmp_path/'hpo-stale-cells')
    with pytest.raises(ValueError, match='development cell set mismatch'):
        CDFHyperparameterStudy(config).run(frame, stage='search', partition='separate',
                                           provenance=provenance)


WINGS = [[-2.5, -.5], [.5, 2.5]]


def _context_study(**config):
    study = object.__new__(predictive_cdf.ChronologicalCDFStudy)
    study.config = {"identity": ["symbol", "day"], "tail_intervals": WINGS, **config}
    return study


def _context_frame(**extra):
    import pandas as pd
    return pd.DataFrame({"symbol": ["A", "A"], "day": ["d1", "d2"], **extra})


def test_without_a_declared_decision_context_each_row_gets_the_configured_wings():
    rows = _context_study()._decision_context_rows(_context_frame())
    assert rows == [{"identity": ("A", day), "thresholds": [-2.5, -.5, .5, 2.5],
                     "weights": [.25]*4, "intervals": WINGS} for day in ("d1", "d2")]
    assert predictive_cdf.DecisionRegionScores(rows).arrays()[2].tolist() == [4, 4]


def test_a_declared_decision_context_missing_from_the_frame_still_refuses():
    with pytest.raises(ValueError, match="lacks frozen context"):
        _context_study(decision_context="ctx")._decision_context_rows(_context_frame())


def test_the_fixed_wing_context_trains_the_composite_loss():
    rows = _context_study()._decision_context_rows(_context_frame())
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, device="cpu",
                                    losses=[{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.}])
    model.fit_decision_context(rows, rows)
    assert model._training_context(np.zeros((2, 1)))["weights"].shape[0] == 2


# ---- ADR-0236: the pooled zoo -- heads, lstm/cnn, tail_crps, BoostedTorchCDF,
# ---- and the weighted_crps selection metric ---------------------------------

_ZOO_LOSSES = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]
_ZOO_SEQUENCE = {"sequence_indices": [[2], [1], [0]], "context_indices": [3]}
_ZOO_ENCODERS = {
    "mlp": {"kind": "mlp"},
    "gru": {"kind": "gru", **_ZOO_SEQUENCE, "hidden_size": 4, "num_layers": 1},
    "lstm": {"kind": "lstm", **_ZOO_SEQUENCE, "hidden_size": 4, "num_layers": 2},
    "cnn": {"kind": "cnn", **_ZOO_SEQUENCE, "channels": 3, "kernel_size": 2,
            "dilations": [1, 2], "pooling": "last"},
}


def _zoo_context(n, prefix="r"):
    """The study's own rows with no decision_context: every row gets the fixed WINGS."""
    frame = pd.DataFrame({"symbol": ["A"]*n, "day": [f"{prefix}{i}" for i in range(n)]})
    return _context_study()._decision_context_rows(frame)


def _zoo_torch(kind, **settings):
    return predictive_cdf.TorchCDF(
        encoder=copy.deepcopy(_ZOO_ENCODERS[kind]), losses=_ZOO_LOSSES, **{
            "components": 2, "hidden": [4], "epochs": 3, "batch_size": 6, "seeds": [7],
            "device": "cpu", "deterministic": True, **settings})


@pytest.mark.parametrize(("kind", "digest"), [
    ("mlp", "2a54fe5bbcf143aae3133d9ec3daf605898ff583d029a6d0662bc2cb2d1979d3"),
    ("gru", "92b5fe465fa7aad250bfa02188dccb1d8860c539c04150a4e6270c6649692038")])
def test_torch_cdf_without_heads_fits_byte_identically_to_before_the_zoo(kind, digest):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    encoder = {"kind": "mlp"} if kind == "mlp" else {
        "kind": "gru", "sequence_indices": [[2], [1], [0]], "context_indices": [3, 4],
        "hidden_size": 4, "num_layers": 1}
    x = np.random.default_rng(5).normal(size=(12, 5))
    y = np.random.default_rng(6).normal(size=12)
    context = [{"identity": [str(i)], "thresholds": [-2.5, -.5, .5, 2.5], "weights": [.25]*4,
                "intervals": WINGS} for i in range(12)]
    model = predictive_cdf.TorchCDF(
        encoder=encoder, components=2, hidden=[4], epochs=3, batch_size=5, seeds=[7],
        device="cpu", deterministic=True,
        losses=[{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.}])
    model.fit_decision_context(context, context).fit(x, y, x, y)
    # Recorded on base f9f2f905, before heads, lstm/cnn and the recurrent base
    # existed (CPU, one thread): every fitted tensor is unchanged.
    assert model._equivalence_state() == digest


# ---- ADR-0270 speed-ups: every one must leave the fitted bytes untouched -------

_EXTERNAL_ENCODER = {"kind": "external", **_ZOO_SEQUENCE, "adapter": {
    "class": "dskit.pipeline.libs.torch_ts:ArchSequenceEncoder",
    "params": {"arch": "gru", "width": 4}}}
_HF_ENCODER = {"kind": "external", **_ZOO_SEQUENCE, "adapter": {
    "class": "dskit.pipeline.libs.transformers:HFSequenceEncoder",
    "params": {"model": "PatchTST", "config": {
        "d_model": 8, "patch_length": 2, "patch_stride": 1, "num_hidden_layers": 1,
        "num_attention_heads": 1, "ffn_dim": 8, "attention_dropout": .1, "ff_dropout": .1,
        "norm_type": "layernorm", "scaling": None}}}}
_SPEED_ENCODERS = {**_ZOO_ENCODERS, "external": _EXTERNAL_ENCODER, "hf": _HF_ENCODER}
#: Recorded on base c83aa44d (CPU, one thread, before any speed-up): the per-epoch
#: losses and the sha256 of every seed's sorted state_dict bytes.
_SPEED_PINS = {
    "hf": ([[1.4460871297149855, 1.4394778415214458, 1.4342028192696046],
            [1.292168810717612, 1.287908544310881, 1.2832124889615082]],
           "1da4e7d612a430feb89d3f415ac0df6366a12d7ff7065e0033b79d014d5e8320"),
    "mlp": ([[1.3091473666333842, 1.3049739031367495, 1.3019186828110527],
             [1.3128058534211762, 1.3109710680262852, 1.3087437731631102]],
            "7c656e03c303e4eb0f3ffde4f7fe526e75b1f91d4df39683cbd6b2838d7ec5ed"),
    "gru": ([[1.4052899377607344, 1.4002157826481774, 1.3971967542763675],
             [1.3586016313482354, 1.3539249324509721, 1.349007240616059]],
            "0a02403b656a4972d0e7d93ec4dd287839fa0d21f9e7564d8314d68505764b39"),
    "lstm": ([[1.2261541191839176, 1.2226429400811334, 1.2210103064547633],
              [1.498999836325016, 1.4949377068966587, 1.4911351392748675]],
             "6d3ec490261d1971f5d8d9c8d81659f306fa01cabfd8ef9d7756ca337a39f4af"),
    "cnn": ([[1.278551148390374, 1.2755845259650187, 1.2737046414621747],
             [1.220251486143427, 1.2171794541636298, 1.2165721849718345]],
            "a98558f3a2d00914581c99bbf250c63965ddbb2a898a01c17a05175d28395e32"),
    "external": ([[1.2147017215244074, 1.2123763449394427, 1.2096619643570319],
                  [1.4290597648481682, 1.4151967242319947, 1.406708342440859]],
                 "dc663ca928c6bb9bd4f6bd71a86f2825c6b2a34ab8c9834923d7392798d76af3"),
}


def _speed_model(kind, device="cpu", **settings):
    """Return the unfitted pinned crps + tail_crps model (batch 5, two seeds, 3 epochs)."""
    return predictive_cdf.TorchCDF(encoder=copy.deepcopy(_SPEED_ENCODERS[kind]), **{
        "components": 2, "hidden": [4], "epochs": 3, "batch_size": 5, "seeds": [7, 8],
        "device": device, "deterministic": True, "losses": _ZOO_LOSSES, **settings})


def _speed_rows(target_scale=1.):
    """Return 14 training rows (a partial last batch of 4) and 9 calibration rows."""
    rng = np.random.default_rng(3)
    x, y = rng.normal(size=(14, 4)), target_scale*rng.normal(size=14)
    cal = np.random.default_rng(4)
    return x, y, cal.normal(size=(9, 4)), 3*target_scale*cal.normal(size=9)


def _speed_fit(kind, device="cpu", target_scale=1., **settings):
    """Fit the pinned model on the pinned rows."""
    model = _speed_model(kind, device, **settings)
    model.fit_decision_context(_zoo_context(14), _zoo_context(9, "c"))
    return model.fit(*_speed_rows(target_scale))


def _weights_sha256(model):
    digest = hashlib.sha256()
    for module in model.models:
        for name, value in sorted(module.state_dict().items()):
            digest.update(name.encode()+value.detach().cpu().numpy().tobytes())
    return digest.hexdigest()


@pytest.mark.parametrize("kind", sorted(_SPEED_PINS))
def test_torch_cdf_fit_matches_the_recorded_losses_and_weights_before_the_speed_ups(kind):
    torch = pytest.importorskip("torch")
    if kind == "hf":
        pytest.importorskip("transformers")
    torch.set_num_threads(1)
    model = _speed_fit(kind)
    losses, digest = _SPEED_PINS[kind]
    assert model.losses == losses
    assert _weights_sha256(model) == digest


def test_torch_cdf_patience_fit_matches_the_recorded_monitor_history():
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    model = _speed_fit("mlp", epochs=60, patience=2, learning_rate=.05, seeds=[7],
                       training_telemetry=True)
    assert model.losses == [[
        1.293962551162133, 1.1681953477719629, 1.1289322101016641, 1.1279736467667474,
        1.1241441378700046, 1.1229623244403473, 1.114967363999451]]
    assert model.monitor_losses == [[
        2.8828016036281334, 2.717049938913472, 2.6473900145277667, 2.5774690723593716,
        2.5557242414106747, 2.5638564477836163, 2.5782657431035014]]
    assert model.best_epochs == [5]
    assert _weights_sha256(model) == (
        "201274c34552ae8b3874558fed97cf578fcb2e42a9901455d00c6e09394465c1")
    diagnostics = model.training_diagnostics[0]
    assert (diagnostics["parameters"], diagnostics["optimizer_steps"]) == (50, 21)
    assert diagnostics["parameter_delta_l2"] == 1.8799848864233686
    assert diagnostics["epoch_zero_monitor_loss"] == 3.1380678117522347
    assert diagnostics["finite_gradients"] is True


def test_torch_cdf_population_counts_are_computed_once_per_fit_not_per_step():
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    calls = []
    original = predictive_cdf._CDFLossTerm.population_count

    def spy(self, context):
        calls.append(1)
        return original(self, context)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(predictive_cdf._CDFLossTerm, "population_count", spy)
        _speed_fit("mlp", epochs=1, seeds=[7])
        one_epoch = len(calls)
        calls.clear()
        _speed_fit("mlp", epochs=4, seeds=[7])
    assert len(calls) == one_epoch


def test_torch_cdf_training_reads_the_host_once_per_epoch_not_per_step():
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)

    def host_reads(epochs):
        reads = []
        patches = {}
        for name in ("item", "__bool__", "__float__"):
            original = getattr(torch.Tensor, name)

            def wrapper(self, *args, __original=original, **kwargs):
                # Only reads the CDF module itself makes; the optimizer's own are not its.
                if sys._getframe(1).f_code.co_filename == predictive_cdf.__file__:
                    reads.append(1)
                return __original(self, *args, **kwargs)
            patches[name] = original
            setattr(torch.Tensor, name, wrapper)
        try:
            _speed_fit("mlp", epochs=epochs, seeds=[7])
        finally:
            for name, original in patches.items():
                setattr(torch.Tensor, name, original)
        return len(reads)
    one, four = host_reads(1), host_reads(4)
    # Three steps per epoch: a per-step read would add at least 3 per extra epoch.
    assert four - one <= 2*3


@pytest.mark.parametrize(("poison", "message"), [
    ("loss", "nonfinite mixture likelihood"), ("gradient", "nonfinite mixture gradient")])
def test_torch_cdf_refuses_a_nonfinite_step_within_its_epoch(poison, message, monkeypatch):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    steps = []
    if poison == "loss":
        original = predictive_cdf.TorchCDF._objective_loss

        def objective(self, *args):
            loss = original(self, *args)
            steps.append(1)
            return loss*float("nan") if len(steps) == 2 else loss
        monkeypatch.setattr(predictive_cdf.TorchCDF, "_objective_loss", objective)
    else:
        original = torch.nn.utils.clip_grad_norm_

        def clip(*args, **kwargs):
            norm = original(*args, **kwargs)
            steps.append(1)
            return norm*float("inf") if len(steps) == 2 else norm
        monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", clip)
    model = predictive_cdf.TorchCDF(
        encoder={"kind": "mlp"}, losses=_ZOO_LOSSES, components=2, hidden=[4], epochs=5,
        batch_size=5, seeds=[7], device="cpu", deterministic=True)
    model.fit_decision_context(_zoo_context(14), _zoo_context(9, "c"))
    rng = np.random.default_rng(3)
    with pytest.raises(ValueError, match=message):
        model.fit(rng.normal(size=(14, 4)), rng.normal(size=14),
                  rng.normal(size=(9, 4)), rng.normal(size=9))
    assert len(steps) <= 3 + 3  # the epoch (3 batches) that holds step 2, at most
    assert model._checkpoint_ready is False


@pytest.mark.parametrize("kind", ["gru", "lstm", "cnn", "external"])
def test_sequence_encoders_gather_with_index_tensors_built_once_and_kept_out_of_the_weights(kind):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    model = _speed_fit(kind, seeds=[7], epochs=1)
    module = model.models[0]
    sequence, context = _ZOO_SEQUENCE["sequence_indices"], _ZOO_SEQUENCE["context_indices"]
    assert module.sequence_index.tolist() == sequence and module.sequence_index.dtype == torch.long
    assert module.context_index.tolist() == context and module.context_index.dtype == torch.long
    assert not [k for k in module.state_dict() if k.endswith("_index")]
    assert module.sequence_index.device == next(module.parameters()).device


def test_sequence_encoder_index_tensors_live_on_the_cuda_device(monkeypatch):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA device")
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    module = _speed_fit("external", device="cuda", seeds=[7], epochs=1).models[0]
    assert module.sequence_index.is_cuda and module.context_index.is_cuda


def test_sequence_encoder_with_no_context_columns_still_gathers_an_empty_context():
    torch = pytest.importorskip("torch")
    encoder = {"kind": "gru", "sequence_indices": [[3], [2], [1], [0]], "context_indices": [],
               "hidden_size": 4, "num_layers": 1}
    model = predictive_cdf.TorchCDF(
        encoder=encoder, losses=_ZOO_LOSSES, components=2, hidden=[4], epochs=1,
        batch_size=5, seeds=[7], device="cpu", deterministic=True)
    module = model._build_module(4)
    assert module.context_index.shape == (0,)
    assert module(torch.zeros(3, 4)).shape == (3, 6)


#: Recorded on base c83aa44d, on this CUDA host (deterministic, CUBLAS_WORKSPACE_CONFIG=:4096:8),
#: dropout .25: the eager loop's losses and weights, which the graph path must reproduce.
_CUDA_SPEED_PINS = {
    "hf": ([[1.4725884219720229, 1.4117794952873557, 1.4281792500412422],
            [1.300127794256967, 1.2872012269983562, 1.2969100490224719]],
           "5657ef4635547790e214efcbc7c9f10c3ae5c385df0812d770a70243c436e796"),
    "mlp": ([[1.294210297612375, 1.343161981249635, 1.365307945740081],
             [1.2605658677508285, 1.2435619389899597, 1.3120699208326838]],
            "13541ec226d55625a872c5a7f8143aa77ebcb25ed09b9c7301036140df504643"),
    "external": ([[1.1757442280708972, 1.2178181549880223, 1.2246420176566646],
                  [1.4210244021650726, 1.407562251093061, 1.4141844152463874]],
                 "d3c005056d480e9dc20c22fd1ebad90b828e925cd70624dc099203dd86094f31"),
}
#: Clipping engaged (every step's gradient norm far above 5): nll + tail_crps on targets of scale 10.
_CLIP_LOSSES = [{"kind": "nll", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]
_CLIP_PINS = {
    "cpu": ([[88.12247020081239, 87.06240953940967, 86.22521688388555],
             [118.99454117060067, 117.83393482620055, 116.29175854970082]],
            "1d397b7ea70cea580b0c884f5168c89916b289ef54e96acb9c68471ccac855ac"),
    "cuda": ([[88.0216864463036, 87.09371405605134, 86.36568482607322],
              [119.06394028550233, 117.60575390095141, 116.27192051436292]],
             "247c03527113f018691a69a69ee7fc359b2867d9cdf848225075cada3fdf99c6"),
}


def _cuda_or_skip(monkeypatch):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA device")
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    return torch


def _eager_and_graph(monkeypatch, kind="mlp", **settings):
    """Fit the same model on CUDA with the graph path forced off, then left on."""
    torch = _cuda_or_skip(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf.MixtureMLPCDF, "_graph_capable", lambda self, model: False)
        eager = _speed_fit(kind, device="cuda", training_telemetry=True, **settings)
    graph = _speed_fit(kind, device="cuda", training_telemetry=True, **settings)
    assert torch.cuda.is_available()
    return eager, graph


def _assert_same_fit(eager, graph):
    assert graph.losses == eager.losses
    assert graph.monitor_losses == eager.monitor_losses
    assert _weights_sha256(graph) == _weights_sha256(eager)
    assert graph._equivalence_state() == eager._equivalence_state()


@pytest.mark.parametrize("kind", ["mlp", "gru", "lstm", "cnn", "external"])
def test_cuda_fit_replays_a_graph_and_is_bit_identical_to_the_eager_path(kind, monkeypatch):
    eager, graph = _eager_and_graph(monkeypatch, kind)
    assert eager.step_paths == ["eager", "eager"]
    assert graph.step_paths == ["cuda_graph", "cuda_graph"]
    assert [d["step_path"] for d in graph.training_diagnostics] == ["cuda_graph", "cuda_graph"]
    _assert_same_fit(eager, graph)


@pytest.mark.parametrize("losses", [
    [{"kind": "nll", "weight": 1.}, {"kind": "decision_brier", "weight": .5}],
    [{"kind": "crps", "weight": 1.}, {"kind": "decision_log", "weight": .5}],
    [{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": .5}],
    [{"kind": "nll", "weight": 1.}, {"kind": "tail_crps", "weight": .5}],
    [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.},
     {"kind": "decision_brier", "weight": .25}]])
def test_every_loss_variant_trains_identically_through_the_graph(losses, monkeypatch):
    eager, graph = _eager_and_graph(monkeypatch, "mlp", losses=losses)
    assert graph.step_paths == ["cuda_graph"]*2
    _assert_same_fit(eager, graph)


@pytest.mark.parametrize("settings", [
    {"dropout": .25},
    {"mask_constant_features": True},
    {"patience": 2, "epochs": 60, "learning_rate": .05, "seeds": [7]},
    {"batch_size": 7},
    {"batch_size": 14}])
def test_graph_path_matches_eager_across_model_settings_and_batch_shapes(settings, monkeypatch):
    eager, graph = _eager_and_graph(monkeypatch, "mlp", **settings)
    assert set(graph.step_paths) == {"cuda_graph"}
    _assert_same_fit(eager, graph)


def test_student_family_builds_constants_per_step_so_it_trains_eagerly_and_identically(monkeypatch):
    eager, fallen = _eager_and_graph(monkeypatch, "mlp", family=dict(_STUDENT))
    assert fallen.step_paths == ["eager"]*2
    assert all(d["step_path_fallback"].startswith("capture_failed: ")
               for d in fallen.training_diagnostics)
    _assert_same_fit(eager, fallen)


def test_graph_path_keeps_the_per_ticker_head_gather(monkeypatch):
    torch = _cuda_or_skip(monkeypatch)
    rng = np.random.default_rng(2)
    tasks = np.arange(18) % 3
    x = np.column_stack([rng.normal(size=(18, 4)), np.eye(3)[tasks]])
    y = rng.normal(size=18)*(1+tasks)
    context = _zoo_context(18)

    def fit():
        model = _zoo_torch("mlp", device="cuda", feature_indices=[0, 1, 2, 3],
                           head_features=[4, 5, 6], batch_size=5)
        return model.fit_decision_context(context, context).fit(x, y, x, y)
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf.MixtureMLPCDF, "_graph_capable", lambda self, model: False)
        eager = fit()
    graph = fit()
    assert graph.step_paths == ["cuda_graph"] and torch.cuda.is_available()
    _assert_same_fit(eager, graph)


def test_a_batch_larger_than_the_data_never_builds_a_graph(monkeypatch):
    _cuda_or_skip(monkeypatch)
    model = _speed_fit("mlp", device="cuda", batch_size=64, seeds=[7], epochs=2)
    assert model.step_paths == ["eager"]


def test_cpu_fit_takes_the_eager_path_and_says_so():
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    model = _speed_fit("mlp", training_telemetry=True)
    assert model.step_paths == ["eager", "eager"]
    assert [d["step_path"] for d in model.training_diagnostics] == ["eager", "eager"]
    assert all("step_path_fallback" not in d for d in model.training_diagnostics)


def test_the_step_path_is_not_part_of_the_equivalence_identity(monkeypatch):
    eager, graph = _eager_and_graph(monkeypatch, "mlp")
    assert "step_path" not in json.dumps(graph._equivalence_settings())
    assert graph._equivalence_state() == eager._equivalence_state()


def test_a_loss_that_cannot_be_captured_falls_back_to_eager_and_records_why(monkeypatch):
    torch = _cuda_or_skip(monkeypatch)
    original = predictive_cdf._CDFCRPS.values

    def syncing(self, y, logw, mu, sigma, context):
        values, eligible = original(self, y, logw, mu, sigma, context)
        values.sum().item()  # a host read: illegal while a graph is being captured
        return values, eligible
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf.MixtureMLPCDF, "_graph_capable", lambda self, model: False)
        eager = _speed_fit("mlp", device="cuda", training_telemetry=True)
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf._CDFCRPS, "values", syncing)
        fallen = _speed_fit("mlp", device="cuda", training_telemetry=True)
    assert fallen.step_paths == ["eager", "eager"]
    reasons = [d["step_path_fallback"] for d in fallen.training_diagnostics]
    # A fixed code plus the exception CLASS: the message (paths, sizes) never reaches a hashed file.
    assert len(reasons) == 2 and all(re.fullmatch(r"capture_failed: \w+", r) for r in reasons)
    _assert_same_fit(eager, fallen)
    again = _speed_fit("mlp", device="cuda", training_telemetry=True)  # CUDA is still usable
    assert again.step_paths == ["cuda_graph"]*2 and torch.cuda.is_available()


def test_a_bare_loss_spec_keeps_no_population_cache_across_calls():
    torch = pytest.importorskip("torch")
    spec = _spec([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
                 tail_intervals=WINGS)
    for _ in range(500):
        y, logw, mu, sigma = _flat_batch()
        spec.loss(y, logw, mu, sigma)
    assert not spec.__dict__.get("_normalization_cache")
    assert torch.is_tensor(spec.loss(y, logw, mu, sigma))


def test_the_population_cache_is_released_when_a_fit_ends_even_by_error(monkeypatch):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    model = _speed_fit("mlp", seeds=[7], epochs=1)
    assert not model.__dict__.get("_normalization_cache")
    original = predictive_cdf.TorchCDF._objective_loss

    def refuse(self, *args):
        assert self._normalization_cache is not None  # armed while a fit runs
        original(self, *args)
        raise ValueError("stop")
    monkeypatch.setattr(predictive_cdf.TorchCDF, "_objective_loss", refuse)
    with pytest.raises(ValueError, match="stop"):
        _speed_fit("mlp", seeds=[7], epochs=1)


def _speed_cuda_args(monkeypatch):
    _cuda_or_skip(monkeypatch)
    return {"device": "cuda", "seeds": [7], "epochs": 2, "training_telemetry": True}


def test_a_failed_capture_whose_heal_also_fails_still_restores_weights_and_rng(monkeypatch):
    torch = _cuda_or_skip(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf.MixtureMLPCDF, "_graph_capable", lambda self, model: False)
        eager = _speed_fit("mlp", device="cuda", training_telemetry=True, dropout=.25)
    original = predictive_cdf._CDFCRPS.values
    healed = predictive_cdf._GraphedBatch._heal_generator

    def syncing(self, y, logw, mu, sigma, context):
        values, eligible = original(self, y, logw, mu, sigma, context)
        values.sum().item()
        return values, eligible

    def heal_then_raise(device):
        healed(device)
        raise RuntimeError("heal failed")
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf._CDFCRPS, "values", syncing)
        patch.setattr(predictive_cdf._GraphedBatch, "_heal_generator",
                      staticmethod(heal_then_raise))
        fallen = _speed_fit("mlp", device="cuda", training_telemetry=True, dropout=.25)
    assert fallen.step_paths == ["eager", "eager"] and torch.cuda.is_available()
    _assert_same_fit(eager, fallen)


def test_graph_construction_runs_on_the_cuda_device_the_data_lives_on(monkeypatch):
    torch = _cuda_or_skip(monkeypatch)
    entered = []
    original = torch.cuda.device

    class Recording(original):
        def __init__(self, device):
            entered.append(str(device))
            super().__init__(device)
    monkeypatch.setattr(torch.cuda, "device", Recording)
    model = _speed_fit("mlp", device="cuda:0", seeds=[7], epochs=1)
    assert model.step_paths == ["cuda_graph"]
    assert "cuda:0" in entered


def test_the_graph_path_raises_no_autograd_stream_warning(monkeypatch):
    _cuda_or_skip(monkeypatch)
    # torch warns once per process, so a fresh interpreter with the warning promoted to an error.
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import test_predictive_cdf as T; "
            "m = T._speed_fit('mlp', device='cuda', seeds=[7], epochs=2); "
            "sys.exit(0 if m.step_paths == ['cuda_graph'] else 3)")
    run = subprocess.run(
        [sys.executable, "-W", "error:The AccumulateGrad node:UserWarning", "-c", code,
         str(Path(__file__).parent)], capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-800:]


def test_a_graph_whose_step_differs_from_the_eager_step_falls_back_to_eager(monkeypatch):
    _cuda_or_skip(monkeypatch)
    state = {"scale": 1.}
    original = predictive_cdf.TorchCDF._objective_loss

    def scaled(self, *args):
        return original(self, *args)*state["scale"]
    monkeypatch.setattr(predictive_cdf.TorchCDF, "_objective_loss", scaled)
    capture = predictive_cdf._GraphedBatch._capture

    def capture_then_drift(self):
        capture(self)
        state["scale"] = 1.5  # the captured graph froze 1.0; the eager check now sees 1.5
    monkeypatch.setattr(predictive_cdf._GraphedBatch, "_capture", capture_then_drift)
    model = _speed_fit("mlp", device="cuda", seeds=[7], epochs=1, training_telemetry=True)
    assert model.step_paths == ["eager"]
    assert model.training_diagnostics[0]["step_path_fallback"] == "graph_step_differs"


def test_the_graph_equivalence_check_leaves_the_fit_rng_stream_unchanged(monkeypatch):
    eager, graph = _eager_and_graph(monkeypatch, "mlp", dropout=.25)
    assert graph.step_paths == ["cuda_graph"]*2
    _assert_same_fit(eager, graph)


@pytest.mark.parametrize("kind", sorted(_CUDA_SPEED_PINS))
def test_cuda_graph_fit_reproduces_the_base_codes_eager_losses_and_weights(kind, monkeypatch):
    _cuda_or_skip(monkeypatch)
    if kind == "hf":
        pytest.importorskip("transformers")
    model = _speed_fit(kind, device="cuda", dropout=.25)
    assert model.step_paths == ["cuda_graph"]*2  # the pin exercises the graph
    losses, digest = _CUDA_SPEED_PINS[kind]
    assert model.losses == losses
    assert _weights_sha256(model) == digest


class _UnusedParameterAdapter(SequenceEncoderAdapter):
    """A sequence encoder that owns a parameter its forward never reads (it gets no gradient)."""

    def output_width(self, channels):
        return 3

    def build_module(self, sequence_length, channels):
        import torch

        class Encoder(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.read = torch.nn.Linear(sequence_length*channels, 3)
                self.unread = torch.nn.Parameter(torch.ones(2))

            def forward(self, sequence):
                return self.read(sequence.flatten(1))
        return Encoder()


def test_a_parameter_that_gets_no_gradient_does_not_stop_the_graph_path(monkeypatch):
    pytest.importorskip("torch")
    encoder = {"kind": "external", **_ZOO_SEQUENCE, "adapter": {
        "class": f"{__name__}:_UnusedParameterAdapter", "params": {}}}
    monkeypatch.setitem(_SPEED_ENCODERS, "unused", encoder)
    eager, graph = _eager_and_graph(monkeypatch, "unused")
    assert graph.step_paths == ["cuda_graph"]*2
    _assert_same_fit(eager, graph)


def _norm_recorder(monkeypatch):
    torch = pytest.importorskip("torch")
    norms = []
    original = torch.nn.utils.clip_grad_norm_

    def clip(*args, **kwargs):
        norm = original(*args, **kwargs)
        norms.append(norm)
        return norm
    monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", clip)
    return norms


def test_clipping_engages_and_the_cpu_fit_matches_the_base_code(monkeypatch):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    norms = _norm_recorder(monkeypatch)
    model = _speed_fit("mlp", target_scale=10., losses=_CLIP_LOSSES)
    assert min(float(n) for n in norms) > 5.  # every step is clipped to the threshold
    losses, digest = _CLIP_PINS["cpu"]
    assert model.losses == losses
    assert _weights_sha256(model) == digest


def test_clipping_engages_and_the_cuda_graph_matches_eager_and_the_base_code(monkeypatch):
    _cuda_or_skip(monkeypatch)
    norms = _norm_recorder(monkeypatch)
    eager, graph = _eager_and_graph(monkeypatch, "mlp", target_scale=10., losses=_CLIP_LOSSES)
    assert graph.step_paths == ["cuda_graph"]*2
    assert min(float(n) for n in norms) > 5.
    _assert_same_fit(eager, graph)
    losses, digest = _CLIP_PINS["cuda"]
    assert graph.losses == losses
    assert _weights_sha256(graph) == digest


def _poisoned_cuda_fit(monkeypatch, poison, graph):
    """Fit on CUDA with the step holding row 9 poisoned; return (message, epochs begun, replays)."""
    torch = _cuda_or_skip(monkeypatch)
    original = predictive_cdf.TorchCDF._objective_loss

    def objective(self, y, logw, mu, sigma, indices, context):
        loss = original(self, y, logw, mu, sigma, indices, context)
        hit = (indices == 9).any()  # data-dependent: only the batch that holds row 9
        if poison == "loss":
            return loss*torch.where(hit, float("nan"), 1.)
        # sqrt has an infinite slope at 0: a finite loss with a non-finite gradient.
        return loss + torch.sqrt(mu.sum()*0. + torch.where(hit, 0., 1.))*0.
    monkeypatch.setattr(predictive_cdf.TorchCDF, "_objective_loss", objective)
    epochs, replays = [], []
    permutation = torch.randperm

    def counted(*args, **kwargs):
        epochs.append(1)
        return permutation(*args, **kwargs)
    monkeypatch.setattr(torch, "randperm", counted)
    replay = predictive_cdf._GraphedBatch.run

    def counting_run(self, ix):
        replays.append(1)
        return replay(self, ix)
    monkeypatch.setattr(predictive_cdf._GraphedBatch, "run", counting_run)
    if not graph:
        monkeypatch.setattr(predictive_cdf.MixtureMLPCDF, "_graph_capable",
                            lambda self, model: False)
    with pytest.raises(ValueError) as error:
        _speed_fit("mlp", device="cuda", epochs=5, seeds=[7], batch_size=7)
    return str(error.value), len(epochs), len(replays)


@pytest.mark.parametrize(("poison", "message"), [
    ("loss", "nonfinite mixture likelihood"), ("gradient", "nonfinite mixture gradient")])
def test_cuda_graph_detects_a_nonfinite_step_in_its_epoch_exactly_as_eager_does(
        poison, message, monkeypatch):
    with monkeypatch.context() as patch:
        eager = _poisoned_cuda_fit(patch, poison, graph=False)
    with monkeypatch.context() as patch:
        graph = _poisoned_cuda_fit(patch, poison, graph=True)
    assert eager == (message, 1, 0)  # refused at the end of the first epoch, no graph built
    assert graph[:2] == (message, 1) and graph[2] >= 1  # the same, from inside replayed steps


def _holed_context(n, prefix, nulls):
    """Fixed-wing records, with every ``nulls``-th row carrying no interval (a null row)."""
    return [_wing_record(f"{prefix}{i}", [] if i % nulls == 0 else [-2.5, -.5, .5, 2.5],
                         [] if i % nulls == 0 else WINGS) for i in range(n)]


def test_a_second_fit_on_one_instance_uses_its_own_populations_not_the_firsts():
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)

    def fit(model, nulls):
        model.fit_decision_context(_holed_context(14, "r", nulls), _holed_context(9, "c", nulls))
        return model.fit(*_speed_rows())
    reused = _speed_model("mlp")
    fit(reused, 3)  # 9 of 14 rows eligible for tail_crps
    second = fit(reused, 2)  # 7 of 14 rows eligible: a different population, same row counts
    fresh = fit(_speed_model("mlp"), 2)
    assert second.losses == fresh.losses
    assert _weights_sha256(second) == _weights_sha256(fresh)
    assert reused.losses != fit(_speed_model("mlp"), 3).losses  # the populations do matter


def test_the_population_cache_tells_the_training_and_monitor_contexts_apart(monkeypatch):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    x, y, _, _ = _speed_rows()

    def fit():
        model = _speed_model("mlp", training_telemetry=True)
        # Same row count, different eligible populations (9 and 7 of 14).
        model.fit_decision_context(_holed_context(14, "r", 3), _holed_context(14, "c", 2))
        return model.fit(x, y, x, y)
    cached = fit()
    with monkeypatch.context() as patch:
        patch.setattr(predictive_cdf.TorchCDF, "_normalizations",
                      lambda self, context: self._population_scales(context))
        uncached = fit()
    assert cached.losses == uncached.losses
    assert _weights_sha256(cached) == _weights_sha256(uncached)
    assert ([d["epoch_zero_monitor_loss"] for d in cached.training_diagnostics]
            == [d["epoch_zero_monitor_loss"] for d in uncached.training_diagnostics])


@pytest.mark.parametrize("kind", ["mlp", "gru", "lstm", "cnn"])
def test_torch_cdf_task_heads_share_one_encoder_and_route_each_row_to_its_head(kind):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    rng = np.random.default_rng(2)
    tasks = np.arange(18) % 3
    x = np.column_stack([rng.normal(size=(18, 4)), np.eye(3)[tasks]])
    y = rng.normal(size=18)*(1+tasks)
    context = _zoo_context(18)
    model = _zoo_torch(kind, feature_indices=[0, 1, 2, 3], head_features=[4, 5, 6])
    model.fit_decision_context(context, context).fit(x, y, x, y)
    last = [m for m in model.models[0].modules() if isinstance(m, torch.nn.Linear)][-1]
    assert last.out_features == 3*2*3  # one 3K-wide mixture head per task
    probe = np.repeat(x[:1], 3, axis=0)
    probe[:, 4:] = np.eye(3)
    curves = model.curve(probe).cdf([-.5, .5])
    assert not np.allclose(curves[0], curves[1]) and not np.allclose(curves[1], curves[2])
    np.testing.assert_allclose(model.curve(probe[1:2]).cdf([-.5, .5])[0], curves[1], atol=1e-7)
    # Row h carries task h: its curve is head h's slice of the shared output, no other.
    xx = torch.tensor(model.scaler.transform(model._features(probe)), dtype=torch.float32)
    with torch.no_grad():
        full = model.models[0](xx).reshape(3, 3, 3*2)
    means = model.curve(probe).means
    for h in range(3):
        np.testing.assert_allclose(means[h], model._parts(full[h, h][None])[1][0].numpy(),
                                   atol=1e-6)
        other = model._parts(full[h, (h+1) % 3][None])[1][0].numpy()
        assert not np.allclose(means[h], other)
    assert model.seen_heads == {0, 1, 2}
    assert model._equivalence_settings()["head_features"] == (4, 5, 6)
    assert model._research_state()["head_features"] == [4, 5, 6]


def test_torch_cdf_without_heads_keeps_its_research_state_unchanged():
    model = _zoo_torch("mlp")
    model.losses = []
    assert "head_features" not in model._research_state()


def test_torch_cdf_heads_refuse_task_columns_as_plain_inputs_and_unseen_tasks():
    pytest.importorskip("torch")
    for extra in ({"head_features": [2, 3]},
                  {"head_features": [2, 3], "feature_indices": [0, 1, 2]}):
        with pytest.raises(ValueError, match="excluded from feature_indices"):
            _zoo_torch("mlp", **extra)
    with pytest.raises(ValueError, match="left_cdf_weight"):
        _zoo_torch("mlp", left_cdf_weight=.5)
    x = np.column_stack([np.linspace(-1, 1, 6), np.ones(6), np.zeros(6)])
    y = np.linspace(-1, 1, 6)
    context = _zoo_context(6)
    model = _zoo_torch("mlp", feature_indices=[0], head_features=[1, 2])
    model.fit_decision_context(context, context).fit(x, y, x, y)
    with pytest.raises(ValueError, match="unseen head"):
        model.curve(np.array([[0., 0., 1.]]))


def test_lstm_encoder_is_the_recurrent_base_with_an_lstm_cell():
    torch = pytest.importorskip("torch")
    lstm = _zoo_torch("lstm")._build_module(4)
    assert type(lstm.rnn) is torch.nn.LSTM
    assert (lstm.rnn.hidden_size, lstm.rnn.num_layers, lstm.rnn.input_size) == (4, 2, 1)
    assert type(_zoo_torch("gru")._build_module(4).rnn) is torch.nn.GRU
    for encoder in (predictive_cdf._CDFGRUEncoder, predictive_cdf._CDFLSTMEncoder):
        assert issubclass(encoder, predictive_cdf._CDFRecurrentEncoder)


@pytest.mark.parametrize(("pooling", "reaches_oldest"), [("last", False), ("mean", True)])
def test_cnn_encoder_is_causal_and_its_pooling_sets_the_receptive_field(pooling, reaches_oldest):
    torch = pytest.importorskip("torch")
    torch.manual_seed(0)
    encoder = {"kind": "cnn", "sequence_indices": [[5], [4], [3], [2], [1]],
               "context_indices": [0], "channels": 3, "kernel_size": 2, "dilations": [1],
               "pooling": pooling}
    module = predictive_cdf.TorchCDF(encoder=encoder, losses=_ZOO_LOSSES, components=2,
                                     hidden=[4], device="cpu")._build_module(6)
    x = torch.randn(4, 6)
    oldest, newest, previous = x.clone(), x.clone(), x.clone()
    oldest[:, 5] += 3.
    newest[:, 1] += 3.
    previous[:, 2] += 3.  # one step before the newest: inside a causal kernel of 2
    with torch.no_grad():
        base, old, new, prev = module(x), module(oldest), module(newest), module(previous)
    assert not torch.allclose(base, new) and not torch.allclose(base, prev)
    assert torch.allclose(base, old) is (not reaches_oldest)
    assert [conv.dilation for conv in module.convs] == [(1,)]
    assert [conv.in_channels for conv in module.convs] == [1]


_CNN = _ZOO_ENCODERS["cnn"]
_LSTM = _ZOO_ENCODERS["lstm"]


@pytest.mark.parametrize("encoder", [
    {k: v for k, v in _LSTM.items() if k != "num_layers"},
    {**_LSTM, "num_layers": 0}, {**_LSTM, "hidden_size": 2.},
    {**_LSTM, "context_indices": [2]}, {**_LSTM, "sequence_indices": [[2], [1]]},
    {**_CNN, "kernel_size": 0}, {**_CNN, "channels": 0}, {**_CNN, "dilations": []},
    {**_CNN, "dilations": [1, 0]}, {**_CNN, "dilations": [1.]}, {**_CNN, "dilations": 2},
    {**_CNN, "pooling": "max"}, {**_CNN, "stride": 1}, {**_CNN, "kernel_size": True},
    {**_CNN, "sequence_indices": [[2], [1, 0]]}, {**_CNN, "context_indices": [4]},
])
def test_lstm_and_cnn_encoders_refuse_invalid_settings_and_partitions(encoder):
    pytest.importorskip("torch")
    with pytest.raises(ValueError):
        predictive_cdf.TorchCDF(encoder=encoder, losses=_ZOO_LOSSES,
                                device="cpu")._build_module(4)


@pytest.mark.parametrize("kind", ["lstm", "cnn"])
def test_sequence_encoders_fit_deterministically_on_cuda(kind, monkeypatch):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA device")
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    rng = np.random.default_rng(8)
    x, y = rng.normal(size=(24, 4)), rng.normal(size=24)
    context = _zoo_context(24)

    def fit():
        model = _zoo_torch(kind, device="cuda")
        return model.fit_decision_context(context, context).fit(x, y, x, y)
    assert fit()._equivalence_state() == fit()._equivalence_state()


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_tail_crps_term_is_the_studys_tail_crps_with_unit_weight_on_each_wing(name):
    torch = pytest.importorskip("torch")
    w, m, s, y = _draw_mixture(rows=4)
    family = _family(name)
    args = [torch.tensor(a, dtype=torch.float64) for a in (y[:, None], np.log(w), m, s)]
    fixed = _torch_context(predictive_cdf.DecisionRegionScores(_zoo_context(4)))
    tail, eligible = predictive_cdf._CDFTailCRPS(family).values(*args, fixed)
    wing, _ = predictive_cdf._CDFWingTwCRPS(family).values(*args, fixed)
    assert eligible.tolist() == [True]*4
    # Two 2-wide wings: the normalized wing term spreads 1/4 per unit length.
    np.testing.assert_allclose(tail.numpy(), 4*wing.numpy(), rtol=1e-12)
    metric = ChronologicalCDFStudy.scores(_family_curve(name, w, m, s), y, 11, WINGS,
                                          20000)[0]["tail_crps"]
    np.testing.assert_allclose(tail.numpy(), metric, rtol=0, atol=1e-4)
    # Merged and touching wings: unit weight on each union segment, by quadrature.
    scorer = predictive_cdf.DecisionRegionScores(_wing_context())
    values, eligible = predictive_cdf._CDFTailCRPS(family).values(*args, _torch_context(scorer))
    want = [_reference_wing(name, w[i], m[i], s[i], y[i],
                            [(lo, hi, 1.) for lo, hi, _ in _WING_SEGMENTS[i]]) for i in range(3)]
    np.testing.assert_allclose(values.numpy()[:3], want, rtol=1e-7, atol=1e-9)
    assert eligible.tolist() == [True, True, True, False]


def _boosted(**settings):
    return predictive_cdf.BoostedTorchCDF(**{
        "losses": copy.deepcopy(_ZOO_LOSSES), "components": 2, "device": "cpu",
        "n_estimators": 20, "num_leaves": 4, "min_data_in_leaf": 5, "learning_rate": .2,
        **settings})


def _hetero_rows(n, seed):
    rng = np.random.default_rng(seed)
    x = rng.uniform(-1, 1, size=(n, 2))
    return x, rng.normal(size=n)*np.exp(x[:, 0])


def _composite_of(model, curve, x, y, context):
    """The model's loss_report composite for an arbitrary curve on the same rows."""
    proxy = copy.copy(model)
    proxy.curve = lambda _: curve
    return proxy.loss_report(x, y, context)["composite"]


@pytest.mark.parametrize("family", [None, {"kind": "student", "degrees": 5}])
def test_boosted_objective_is_the_composite_with_exact_gradient_and_hessian(family):
    torch = pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    n = 7
    model = _boosted(family=family, batch_size=3)  # three chunks: per-chunk scaling is exact
    context = _zoo_context(n)
    model.fit_decision_context(context, context)
    rng = np.random.default_rng(4)
    x, y, raw = np.zeros((n, 1)), rng.normal(size=n)*1.3, rng.normal(size=(n, 6))*.4
    target, training = model._target_tensor(y), model._training_context(x)
    total, grad, hess = model._raw_composite(raw, target, training, 2)
    assert grad.shape == hess.shape == raw.shape
    with torch.no_grad():
        logw, mu, sigma = model._parts(torch.tensor(raw))
    curve = model._curve(logw.exp().numpy(), mu.numpy(), sigma.numpy())
    # The objective IS TorchCDF's composite, in LightGBM's sum-over-rows form.
    assert total == pytest.approx(n*_composite_of(model, curve, x, y, context), rel=1e-9)

    def at(i, j, step):
        moved = raw.copy()
        moved[i, j] += step
        return model._raw_composite(moved, target, training, 0)[0]
    for i, j in [(0, 0), (1, 2), (4, 3), (6, 5), (2, 1), (5, 4)]:
        assert grad[i, j] == pytest.approx((at(i, j, 1e-6)-at(i, j, -1e-6))/2e-6,
                                           rel=1e-5, abs=1e-8)
        assert hess[i, j] == pytest.approx((at(i, j, 1e-4)-2*total+at(i, j, -1e-4))/1e-8,
                                           rel=1e-3, abs=1e-5)


def test_boosted_step_floors_the_hessian_and_records_the_training_composite():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    n = 5
    model = _boosted(components=1, hessian_floor=.25)
    context = _zoo_context(n)
    model.fit_decision_context(context, context)
    rng = np.random.default_rng(1)
    y, raw = rng.normal(size=n), rng.normal(size=(n, 3))*.3
    target, training = model._target_tensor(y), model._training_context(np.zeros((n, 1)))
    total, grad, hess = model._raw_composite(raw, target, training, 2)
    assert (hess[:, 0] == 0).all()  # one component: its logit never moves the loss
    model.losses = []
    step_grad, step_hess = model._boosting_step(raw, target, training)
    np.testing.assert_array_equal(step_grad, grad)
    np.testing.assert_array_equal(step_hess, np.maximum(hess, .25))
    assert model.losses == [pytest.approx(total/n)]


def test_constant_hessian_keeps_the_exact_gradient_with_unit_curvature():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    n = 6
    context = _zoo_context(n)
    rng = np.random.default_rng(3)
    y, raw = rng.normal(size=n), rng.normal(size=(n, 6))*.3
    exact, constant = _boosted(), _boosted(hessian="constant")
    for model in (exact, constant):
        model.fit_decision_context(context, context)
        model.losses = []
    target, training = exact._target_tensor(y), exact._training_context(np.zeros((n, 1)))
    total, grad, hess = exact._raw_composite(raw, target, training, 1)
    assert hess is None  # first order computes no Hessian
    step_grad, step_hess = constant._boosting_step(raw, target, training)
    np.testing.assert_allclose(step_grad, grad, rtol=1e-12)
    np.testing.assert_array_equal(step_hess, np.ones_like(grad))
    assert constant.losses == [pytest.approx(total/n)]
    assert exact._boosting_step(raw, target, training)[1].min() >= exact.hessian_floor
    assert constant._equivalence_settings()["hessian"] == "constant"
    assert exact._equivalence_settings()["hessian"] == "exact"


@pytest.mark.parametrize("hessian", ["exact", "constant"])
def test_both_hessian_modes_learn_heteroscedastic_scale(hessian):
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    x, y = _hetero_rows(600, 1)
    xv, yv = _hetero_rows(400, 2)
    context, held = _zoo_context(600), _zoo_context(400, "v")
    rate = .1 if hessian == "exact" else .5  # unit Hessians take gradient-sized steps
    model = _boosted(n_estimators=20, learning_rate=rate, num_leaves=2, min_data_in_leaf=20,
                     hessian=hessian)
    model.fit_decision_context(context, context).fit(x, y, x, y)
    assert model.losses[-1] < .95*model.losses[0]
    q = model.curve(np.array([[-.9, 0.], [.9, 0.]])).quantile([.1, .9])
    assert q[1, 1]-q[1, 0] > 1.3*(q[0, 1]-q[0, 0])
    assert model.loss_report(xv, yv, held)["composite"] < .97*model.losses[0]


def test_boosted_cdf_learns_heteroscedastic_scale_and_beats_the_best_constant_mixture():
    torch = pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    x, y = _hetero_rows(600, 1)
    xv, yv = _hetero_rows(400, 2)
    context, held = _zoo_context(600), _zoo_context(400, "v")
    # 20 small rounds: measured held-out 1.074 against the truth's 1.061 and the
    # best constant's 1.142; past ~20 rounds 600 rows overfit (patience's job).
    model = _boosted(n_estimators=20, learning_rate=.1, num_leaves=2, min_data_in_leaf=20)
    model.fit_decision_context(context, context).fit(x, y, x, y)
    assert len(model.losses) == 20 and model.losses[-1] < .9*model.losses[0]
    # A fit drops its contexts (ADR-0236 amendment 2): attach them again to read them.
    model.fit_decision_context(context, context)
    target, training = model._target_tensor(y), model._training_context(x)
    theta = torch.tensor(model.start[None, :], requires_grad=True)
    optimizer = torch.optim.Adam([theta], lr=.05)
    for _ in range(300):
        optimizer.zero_grad()
        logw, mu, sigma = model._parts(theta.expand(len(y), -1))
        model._objective_loss(target, logw, mu, sigma, torch.arange(len(y)), training).backward()
        optimizer.step()
    with torch.no_grad():
        logw, mu, sigma = model._parts(theta.detach().expand(len(yv), -1))
    constant = model._curve(logw.exp().numpy(), mu.numpy(), sigma.numpy())
    boosted = model.loss_report(xv, yv, held)["composite"]
    assert boosted < .97*_composite_of(model, constant, xv, yv, held)
    q = model.curve(np.array([[-.9, 0.], [.9, 0.]])).quantile([.1, .9])
    assert q[1, 1]-q[1, 0] > 1.5*(q[0, 1]-q[0, 0])


def test_boosted_cdf_round_trips_through_its_text_model_and_refits_identically():
    torch = pytest.importorskip("torch")
    lightgbm = pytest.importorskip("lightgbm")
    x, y = _hetero_rows(200, 3)
    context = _zoo_context(200)

    def fit(seed):
        model = _boosted(seed=seed, feature_fraction=.5)
        return model.fit_decision_context(context, context).fit(x, y, x, y)
    model, again, other = fit(5), fit(5), fit(6)
    assert model._equivalence_state() == again._equivalence_state()
    assert model._equivalence_state() != other._equivalence_state()
    raw = lightgbm.Booster(model_str=model.booster_text).predict(x, raw_score=True) + model.start
    with torch.no_grad():
        logw, mu, sigma = model._parts(torch.tensor(raw))
    restored = MixtureCurve(logw.exp().numpy(), mu.numpy(), sigma.numpy())
    grid = [-2., -.3, 0., .4, 2.]
    np.testing.assert_array_equal(restored.cdf(grid), model.curve(x).cdf(grid))
    settings = model._equivalence_settings()
    assert settings["seed"] == 5 and settings["losses"] == _ZOO_LOSSES
    assert settings["head_features"] == () and "family" not in settings
    state = json.loads(json.dumps(model._research_state()))
    assert state["rounds_run"] == state["best_round"] == 20
    assert state["stopped_by_patience"] is False and len(state["start"]) == 6


@pytest.mark.parametrize("edit", [
    {"components": 0}, {"n_estimators": 0}, {"num_leaves": 1}, {"num_leaves": True},
    {"min_data_in_leaf": 0}, {"learning_rate": 0.}, {"learning_rate": float("nan")},
    {"learning_rate": True}, {"feature_fraction": 0.}, {"feature_fraction": 1.5},
    {"lambda_l2": -1.}, {"seed": -1}, {"seed": 1.5}, {"num_threads": 0},
    {"hessian_floor": 0.}, {"hessian_floor": float("inf")}, {"min_scale": 0.},
    {"batch_size": 0}, {"device": "tpu"}, {"device": 0}, {"deterministic": 1},
    {"patience": 0}, {"head_features": [0, 0]}, {"feature_indices": []},
    {"head_features": [1, 2]}, {"head_features": [1, 2], "feature_indices": [0, 1]},
    {"losses": [{"kind": "crps", "weight": 1.}]}, {"family": {"kind": "cauchy"}},
    {"max_bin": 1}, {"max_bin": 255.}, {"hessian": "diagonal"}, {"hessian": None},
])
def test_boosted_cdf_refuses_bad_knobs(edit):
    with pytest.raises(ValueError):
        _boosted(**edit)


# The knobs every mixture estimator shares, one rule (review round 4): each family refuses
# the same values, and a finite non-bool number (numpy floats included) is accepted.
_SHARED_BAD = [{"components": 0}, {"components": 1.}, {"batch_size": 0}, {"learning_rate": 0.},
               {"learning_rate": float("nan")}, {"learning_rate": True}, {"learning_rate": "1"},
               {"min_scale": 0.}, {"min_scale": float("inf")}, {"deterministic": 1}]


@pytest.mark.parametrize("edit", _SHARED_BAD)
@pytest.mark.parametrize("family", ["mlp", "torch", "boosted"])
def test_every_mixture_estimator_refuses_the_same_shared_knobs(family, edit):
    make = {"mlp": lambda **k: MixtureMLPCDF(device="cpu", **k),
            "torch": lambda **k: _zoo_torch("mlp", **k), "boosted": _boosted}[family]
    with pytest.raises(ValueError):
        make(**edit)
    make(learning_rate=np.float64(.01), min_scale=np.float64(1e-3))


def test_boosted_cdf_runs_its_loss_on_cuda_deterministically_and_like_cpu(monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA device")
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    x, y = _hetero_rows(300, 7)
    context = _zoo_context(300)

    def fit(device):
        model = _boosted(device=device, deterministic=True, n_estimators=5)
        return model.fit_decision_context(context, context).fit(x, y, x, y)
    first, second, cpu = fit("cuda"), fit("cuda"), fit("cpu")
    assert first._equivalence_state() == second._equivalence_state()
    np.testing.assert_allclose(first.curve(x).cdf([-1., 0., 1.]), cpu.curve(x).cdf([-1., 0., 1.]),
                               atol=1e-6)


def test_boosted_cdf_is_default_deny():
    with pytest.raises(TypeError):
        _boosted(max_depth=3)


def test_boosted_cdf_collapses_task_heads_to_one_native_categorical_column():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    rng = np.random.default_rng(6)
    tasks = np.arange(400) % 2
    x = np.column_stack([rng.normal(size=400), np.eye(2)[tasks]])
    y = rng.normal(size=400)*np.where(tasks == 0, .4, 2.)
    context = _zoo_context(400)
    model = _boosted(n_estimators=40, learning_rate=.1, head_features=[1, 2],
                     feature_indices=[0], min_data_in_leaf=10)
    model.fit_decision_context(context, context).fit(x, y, x, y)
    design = model._design(x, model._heads(x))
    assert design.shape == (400, 2) and set(design[:, 1]) == {0., 1.}
    splits = json.dumps(model.booster.dump_model()["tree_info"])
    assert '"decision_type": "=="' in splits  # a native categorical split on the task
    q = model.curve(np.array([[0., 1., 0.], [0., 0., 1.]])).quantile([.1, .9])
    assert q[1, 1]-q[1, 0] > 2*(q[0, 1]-q[0, 0])
    assert model._equivalence_settings()["head_features"] == (1, 2)
    only = _boosted(n_estimators=2, head_features=[1, 2], feature_indices=[0])
    first = tasks == 0
    only.fit_decision_context(context[:200], context[:200]).fit(
        x[first], y[first], x[first], y[first])
    with pytest.raises(ValueError, match="unseen head"):
        only.curve(x[~first][:1])


def test_boosted_cdf_gives_every_task_its_own_bin_however_rare():
    pytest.importorskip("torch")
    lightgbm = pytest.importorskip("lightgbm")
    rng = np.random.default_rng(10)
    counts = [5]*30 + [60]*270  # 300 tasks; the 30 rare ones hold 0.9% of the rows
    tasks = np.repeat(np.arange(300), counts)
    x = np.column_stack([rng.normal(size=len(tasks)), np.eye(300)[tasks]])
    y = rng.normal(size=len(tasks))
    context = _zoo_context(len(tasks))
    model = _boosted(n_estimators=2, head_features=list(range(1, 301)), feature_indices=[0],
                     min_data_in_leaf=20)
    model.fit_decision_context(context, context).fit(x, y, x, y)
    design = model._design(x, model._heads(x))
    params = model._dataset_params(design)
    assert params["bin_construct_sample_cnt"] == len(design)+1  # every row + the missing row
    assert model._task_bins(design, params).feature_num_bin(1) == 301  # 300 tasks + missing
    plain = lightgbm.Dataset(design, categorical_feature=[1], params=params).construct()
    assert plain.feature_num_bin(1) < 301  # LightGBM alone folds a rare task away
    few = np.repeat(np.arange(4), [2, 60, 60, 60])
    xf = np.column_stack([rng.normal(size=len(few)), np.eye(4)[few]])
    short = _zoo_context(len(few))
    with pytest.raises(ValueError, match="min_data_in_bin"):
        _boosted(head_features=[1, 2, 3, 4], feature_indices=[0]).fit_decision_context(
            short, short).fit(xf, rng.normal(size=len(few)), xf, rng.normal(size=len(few)))


def test_three_row_tasks_are_binned_whatever_the_lightgbm_seed():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    rng = np.random.default_rng(12)
    tasks = np.repeat(np.arange(5), [3, 40, 40, 40, 40])
    x = np.column_stack([rng.normal(size=len(tasks)), np.eye(5)[tasks]])
    y = rng.normal(size=len(tasks))
    context = _zoo_context(len(tasks))
    for seed in range(40):  # sampling n of n + 1 rows used to drop a row ~1/n of the time
        _boosted(n_estimators=1, seed=seed, head_features=[1, 2, 3, 4, 5],
                 feature_indices=[0]).fit_decision_context(context, context).fit(x, y, x, y)


@pytest.mark.parametrize("patience", [None, 50])
def test_boosted_cdf_stops_when_lightgbm_reports_no_split_left(monkeypatch, patience):
    pytest.importorskip("torch")
    lightgbm = pytest.importorskip("lightgbm")
    calls, original = [], lightgbm.Booster.update

    def update(self, train_set=None, fobj=None):
        original(self, train_set=train_set, fobj=fobj)
        calls.append(1)
        if len(calls) < 3:
            return False
        self.rollback_one_iter()  # as LightGBM does: the finished round keeps no tree
        return True
    monkeypatch.setattr(lightgbm.Booster, "update", update)
    x, y = _hetero_rows(200, 9)
    context = _zoo_context(200)
    model = _boosted(n_estimators=100, patience=patience)
    model.fit_decision_context(context, context).fit(x, y, x, y)
    state = model._research_state()
    assert len(calls) == 3 and model.booster.current_iteration() == 2
    assert state["rounds_run"] == 2 and state["no_split_left"] is True
    assert state["stopped_by_patience"] is False
    assert state["best_round"] == (2 if patience is None else model.rounds) <= 2


def test_boosted_cdf_refuses_a_design_lightgbm_cannot_split():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    x, y = np.ones((40, 2)), np.random.default_rng(2).normal(size=40)
    context = _zoo_context(40)
    with pytest.raises(ValueError, match="no usable feature"):
        _boosted().fit_decision_context(context, context).fit(x, y, x, y)


def test_boosted_cdf_stops_on_the_calibration_composite_and_keeps_the_best_round():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    x, y = _hetero_rows(300, 4)
    xc, yc = _hetero_rows(100, 5)
    context, cal_context = _zoo_context(300), _zoo_context(100, "c")
    model = _boosted(n_estimators=300, learning_rate=.3, num_leaves=8, patience=3)
    model.fit_decision_context(context, cal_context).fit(x, y, xc, yc)
    state = model._research_state()
    assert state["stopped_by_patience"] is True and state["patience"] == 3
    assert state["best_round"] + 3 == state["rounds_run"] < 300
    assert len(state["monitor_loss_by_round"]) == state["rounds_run"]
    assert min(state["monitor_loss_by_round"]) == pytest.approx(
        model.loss_report(xc, yc, cal_context)["composite"], rel=1e-7)
    with pytest.raises(ValueError, match="patience"):
        _boosted(n_estimators=2, patience=5).fit_decision_context(
            context, cal_context).fit(x, y, xc, yc)


def test_boosted_cdf_heads_with_patience_monitor_the_categorical_calibration_rows():
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    rng = np.random.default_rng(13)
    tasks, cal_tasks = np.arange(300) % 3, np.arange(90) % 3
    x = np.column_stack([rng.normal(size=300), np.eye(3)[tasks]])
    xc = np.column_stack([rng.normal(size=90), np.eye(3)[cal_tasks]])
    y = rng.normal(size=300)*(1+tasks)
    yc = rng.normal(size=90)*(1+cal_tasks)
    context, cal_context = _zoo_context(300), _zoo_context(90, "c")
    model = _boosted(n_estimators=300, learning_rate=.3, patience=3, head_features=[1, 2, 3],
                     feature_indices=[0])
    model.fit_decision_context(context, cal_context).fit(x, y, xc, yc)
    state = model._research_state()
    assert state["stopped_by_patience"] is True and state["no_split_left"] is False
    assert min(state["monitor_loss_by_round"]) == pytest.approx(
        model.loss_report(xc, yc, cal_context)["composite"], rel=1e-7)
    unseen = xc.copy()
    unseen[:, 1:] = [0, 0, 1]
    only = np.column_stack([x[:, 0], np.eye(3)[np.zeros(300, dtype=int)]])
    with pytest.raises(ValueError, match="unseen head in the calibration rows"):
        _boosted(patience=3, head_features=[1, 2, 3], feature_indices=[0]).fit_decision_context(
            context, cal_context).fit(only, y, unseen, yc)


@pytest.mark.parametrize("family", [None, {"kind": "student", "degrees": 3},
                                    {"kind": "student", "degrees": 5}])
def test_boosted_start_matches_the_sample_variance_and_refuses_a_narrow_one(family):
    torch = pytest.importorskip("torch")
    y = np.random.default_rng(14).standard_t(4, size=500)*1.7
    model = _boosted(components=3, family=family)
    start = model._moment_start(y)
    with torch.no_grad():
        logw, mu, sigma = model._parts(torch.tensor(start[None, :]))
    w, m, s = logw.exp().numpy()[0], mu.numpy()[0], sigma.numpy()[0]
    np.testing.assert_allclose(w, 1/3)
    np.testing.assert_allclose(m, np.quantile(y, [1/6, .5, 5/6]))
    variance = (w*(s**2*model.family.variance_factor + m**2)).sum() - (w*m).sum()**2
    assert variance == pytest.approx(y.var(), rel=1e-9)
    with pytest.raises(ValueError, match="min_scale"):
        model._moment_start(np.linspace(-.01, .01, 50))


def test_cnn_receptive_field_spans_one_plus_kernel_minus_one_times_the_dilations():
    torch = pytest.importorskip("torch")
    torch.manual_seed(1)
    encoder = {"kind": "cnn", "sequence_indices": [[7], [6], [5], [4], [3], [2], [1]],
               "context_indices": [0], "channels": 3, "kernel_size": 2, "dilations": [1, 2],
               "pooling": "last"}
    module = predictive_cdf.TorchCDF(encoder=encoder, losses=_ZOO_LOSSES, components=2,
                                     hidden=[4], device="cpu")._build_module(8)
    x = torch.randn(4, 8)
    with torch.no_grad():
        base = module(x)
        reach = []
        for column in range(1, 8):  # newest step is column 1, oldest column 7
            moved = x.clone()
            moved[:, column] += 3.
            reach.append(not torch.allclose(base, module(moved)))
    assert reach == [True]*4 + [False]*3  # 1 + (2-1)*(1+2) = 4 newest steps


def _weighted_hpo_fixture(tmp_path):
    config, frame = _hpo_fixture(tmp_path)
    e, c = config["experiment"], config["study"]
    # A column that varies within each unit: LightGBM refuses a design of
    # constants. Ten training rows a fit: the dataset must carry min_data_in_leaf.
    frame["z"] = np.cos(np.arange(len(frame)))
    c["features"] = [*c["features"], "z"]
    for key in ("final_seeds", "screen_seed", "candidate_labels", "axes"):
        e.pop(key)
    e["candidate_groups"] = e["search_partitions"]
    e["selection_metric"] = "weighted_crps"
    c["tail_weight"] = 1.
    e["candidates"]["candidate"] = {
        "class": "dskit.pipeline.libs.predictive_cdf:BoostedTorchCDF",
        "params": {"losses": copy.deepcopy(_ZOO_LOSSES), "components": 1,
                   "n_estimators": 3, "num_leaves": 2, "min_data_in_leaf": 2,
                   "device": "cpu"},
        "calibrate": False}
    return config, frame


def test_weighted_crps_selects_reports_and_accepts_on_crps_plus_weighted_tail(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    config, frame = _weighted_hpo_fixture(tmp_path)
    config["study"]["tail_weight"] = 2.5
    config["experiment"]["candidates"]["candidate"]["params"]["losses"][1]["weight"] = 2.5
    study = CDFHyperparameterStudy(config)
    provenance = {"fixture": "weighted"}
    scores = study.run(frame, stage="search", partition="separate", provenance=provenance)
    np.testing.assert_allclose(scores.weighted_crps, scores.crps+2.5*scores.tail_crps)
    complete = json.loads((tmp_path/"hpo/search/separate/complete.json").read_text())
    assert "lightgbm" in complete["identity"]["dependencies"]
    chosen = study.run(frame, stage="select", provenance=provenance)
    assert chosen["selection_metric"] == "weighted_crps"
    for partition in ("development", "later"):
        study.run(frame, stage="evaluate", partition=partition, provenance=provenance)
    report = study.run(frame, stage="report", provenance=provenance)
    assert report["selection_metric"] == "weighted_crps"
    assert {r["metric"] for r in report["paired_block_intervals"]} == {"crps", "weighted_crps"}
    weighted = next(r for r in report["metrics"]
                    if r["model"] == "candidate" and r["metric"] == "weighted_crps")
    assert weighted["equal_cell_skill"] is not None
    counts = json.loads((tmp_path/"hpo/evaluate/later/counts.json").read_text())
    assert counts[0]["candidate_losses"]["validation"]["composite"] > 0
    flat = pd.read_csv(tmp_path/"hpo/evaluate/later"/ChronologicalCDFStudy.FOLD_LOSSES_FILE)
    assert {"rounds_run", "best_round"} <= set(flat.columns)


def test_weighted_hpo_ranks_crps_plus_tail_not_plain_crps(tmp_path):
    config, _ = _weighted_hpo_fixture(tmp_path)
    study = CDFHyperparameterStudy(config)
    rows = [dict(unit="A", h=1, model=name, variant=variant, crps=crps, tail_crps=tail,
                 weighted_crps=crps+tail)
            for name, crps, tail in [("reference", .2, .3), ("candidate", .25, .1)]
            for variant in ("raw", "calibrated")]
    assert study._rank(pd.DataFrame(rows))[("candidate", "raw")] == pytest.approx(.35/.5)


def test_weighted_crps_needs_a_study_tail_weight_and_the_same_training_weight(tmp_path):
    config, _ = _weighted_hpo_fixture(tmp_path)
    for bad in (0., -1., True, "1", float("nan")):
        broken = copy.deepcopy(config)
        broken["study"]["tail_weight"] = bad
        with pytest.raises(ValueError, match="tail_weight"):
            CDFHyperparameterStudy(broken)
    missing = copy.deepcopy(config)
    del missing["study"]["tail_weight"]
    with pytest.raises(ValueError, match="selection metric"):
        CDFHyperparameterStudy(missing)
    losses = config["experiment"]["candidates"]["candidate"]["params"]["losses"]
    for drifted in ([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 2.}],
                    [{"kind": "nll", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]):
        losses[:] = drifted
        with pytest.raises(ValueError, match="tail_weight"):
            CDFHyperparameterStudy(config)
    losses[:] = [{"kind": "nll", "weight": .1}, {"kind": "crps", "weight": 1.},
                 {"kind": "tail_crps", "weight": 1.}]
    with pytest.raises(ValueError, match="exactly crps"):
        CDFHyperparameterStudy(config)  # an extra term is no longer the same loss
    losses[:] = [{"kind": "crps", "weight": 2.}, {"kind": "tail_crps", "weight": 2.}]
    CDFHyperparameterStudy(config)  # the same objective at another overall scale
    with pytest.raises(ValueError, match="selection metric"):
        CDFHyperparameterStudy({**config, "experiment": {
            **config["experiment"], "selection_metric": "crps"}})
    direct = {**config["study"], "models": {"m": {**config["experiment"]["candidates"][
        "candidate"], "params": {"losses": [{"kind": "crps", "weight": 1.},
                                            {"kind": "tail_crps", "weight": 3.}]}}}}
    with pytest.raises(ValueError, match="tail_weight"):
        ChronologicalCDFStudy(direct)  # the study pins its own models, not only HPO
    matched = {**direct, "decision_context": "context", "models": {"m": {
        **direct["models"]["m"], "params": {"losses": copy.deepcopy(_ZOO_LOSSES)}}}}
    with pytest.raises(ValueError, match="decision_context"):
        ChronologicalCDFStudy(matched)  # decision wings would replace tail_intervals
    losses[:] = [{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 4.}]
    CDFHyperparameterStudy(config)  # no tail_crps term: nothing to pin


def test_tail_crps_refuses_overlapping_tail_intervals_but_not_touching_ones(tmp_path):
    config, _ = _weighted_hpo_fixture(tmp_path)
    study = {**config["study"], "models": {"m": config["experiment"]["candidates"]["candidate"]}}
    with pytest.raises(ValueError, match="overlapping"):
        ChronologicalCDFStudy({**study, "tail_intervals": [[-2., -1.], [-1.5, -.5]]})
    ChronologicalCDFStudy({**study, "tail_intervals": [[-2., -1.], [-1., -.5]]})


def test_weighted_crps_picks_development_variants_and_yields_to_a_decision_metric(tmp_path):
    config, frame = _hpo_fixture(tmp_path)
    c = {**config["study"], "tail_weight": 1.}
    c["models"] = {**c["models"], "candidate": {
        **config["experiment"]["candidates"]["candidate"], "calibrate": True}}
    scores = ChronologicalCDFStudy(c).run(frame)
    candidate = scores.model == "candidate"
    # Raw wins plain crps; calibrated wins crps + tail_crps.
    scores.loc[candidate & (scores.variant == "raw"), ["crps", "tail_crps"]] = [1., 5.]
    scores.loc[candidate & (scores.variant == "calibrated"), ["crps", "tail_crps"]] = [2., 1.]
    scores["weighted_crps"] = scores.crps + scores.tail_crps
    weighted = ChronologicalCDFStudy(c).summarize(scores)
    assert weighted["selection_metric"] == "weighted_crps"
    assert weighted["selected_variants_from_development"]["candidate"] == "calibrated"
    plain = {k: v for k, v in c.items() if k != "tail_weight"}
    assert ChronologicalCDFStudy(plain).summarize(scores)[
        "selected_variants_from_development"]["candidate"] == "raw"
    scores["decision_strike_brier"] = np.where(
        candidate & (scores.variant == "calibrated"), .5, .1)
    decided = ChronologicalCDFStudy(c).summarize(scores)
    assert decided["selection_metric"] == "decision_strike_brier"
    assert decided["selected_variants_from_development"]["candidate"] == "raw"


def test_plain_crps_studies_score_no_weighted_column(tmp_path):
    config, frame = _hpo_fixture(tmp_path)
    scores = ChronologicalCDFStudy(config["study"]).run(frame)
    assert "weighted_crps" not in scores
    summary = ChronologicalCDFStudy({**config["study"], "output": str(tmp_path/"unused")}
                                    ).summarize(scores)
    assert summary["selection_metric"] == "crps"
    assert {r["metric"] for r in summary["paired_block_intervals"]} == {"crps"}


# ---- ADR-0236 amendment 3: groups fitted in spawned worker processes -------------------------

WORKERS = ChronologicalCDFStudy.GROUP_WORKERS_ENV
_TWIN = {'class': 'dskit.pipeline.libs.predictive_cdf:TorchCDF', 'calibrate': False,
         'equivalence': 'twin',
         'params': {'encoder': {'kind': 'mlp'}, 'losses': _ZOO_LOSSES,
                    'components': 2, 'hidden': [4], 'epochs': 40, 'patience': 2,
                    'batch_size': 8, 'seeds': [3], 'device': 'cpu', 'deterministic': True,
                    'learning_rate': .01}}


def _worker_study(tmp_path, name, groups=('A', 'B', 'C', 'D'), pooled=False):
    """Four groups; a reference, two equivalent torch twins and a CPU booster (unpooled)."""
    pytest.importorskip("torch")
    pytest.importorskip("lightgbm")
    rows = _fold_rows(groups=groups)
    spec, _ = _fold_table(tmp_path, rows, 1)
    config = _fold_config(tmp_path, spec, name)
    config['tail_weight'] = 1.
    config['models'].update({'twin_a': copy.deepcopy(_TWIN), 'twin_b': copy.deepcopy(_TWIN),
                             'boost': {
        'class': 'dskit.pipeline.libs.predictive_cdf:BoostedTorchCDF', 'calibrate': False,
        'pooled': pooled, 'params': {'losses': _ZOO_LOSSES,
                                     'components': 2, 'n_estimators': 30, 'min_data_in_leaf': 2,
                                     'num_leaves': 3, 'hessian': 'constant',
                                     'num_threads': 1, 'device': 'cpu'}}})
    return config, pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])


def _written(path):
    """Every file a run wrote: npz arrays (a zip stamps its write time), counts without
    timings, the protocol without its output directory, every other file as bytes."""
    out = {}
    for file in sorted(p for p in path.rglob('*') if p.is_file()):
        rel = file.relative_to(path).as_posix()
        if file.suffix == '.npz':
            with np.load(file) as archive:
                out[rel] = {k: archive[k].tolist() for k in archive.files}
        elif file.name == 'counts.json':
            out[rel] = [{k: v for k, v in row.items() if not k.endswith('_seconds')}
                        for row in json.loads(file.read_text())]
        elif file.name == 'protocol.json':
            out[rel] = {k: v for k, v in json.loads(file.read_text()).items()
                        if k not in ('output', 'config_sha256')}
        else:
            out[rel] = file.read_bytes()
    return out


def test_group_workers_write_exactly_what_one_process_writes(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(WORKERS, raising=False)
    config, frame = _worker_study(tmp_path, 'one')
    one = ChronologicalCDFStudy(config).run(frame)
    serial = [line for line in capsys.readouterr().out.splitlines() if '[ticker-done]' in line]
    monkeypatch.setenv(WORKERS, '3')
    config['output'] = str(tmp_path/'three')
    three = ChronologicalCDFStudy(config).run(frame, label='search smoke')
    spawned = [line for line in capsys.readouterr().out.splitlines() if '[ticker-done]' in line]
    pd.testing.assert_frame_equal(one, three)
    assert _written(tmp_path/'one') == _written(tmp_path/'three')
    evidence = json.loads((tmp_path/'three/equivalence.json').read_text())
    assert evidence and {e['status'] for e in evidence} == {'verified'}
    assert {e['population'] for e in evidence} == {'A', 'B', 'C', 'D'}
    # One live line per group: group order in process, completion order (any) in workers.
    assert [line.split()[2] for line in serial] == ['A', 'B', 'C', 'D']
    assert [line.split()[-1] for line in serial] == ['[1/4]', '[2/4]', '[3/4]', '[4/4]']
    assert serial[0].startswith('[ticker-done] one A n=')
    assert sorted(line.split()[3] for line in spawned) == ['A', 'B', 'C', 'D']
    assert {line.split()[-1] for line in spawned} == {'[1/4]', '[2/4]', '[3/4]', '[4/4]'}
    for line in spawned:
        assert line.startswith('[ticker-done] search smoke ')
        assert [word.split('=')[0] for word in line.split()[5:-1]] == ['twin_a', 'twin_b', 'boost']
    # Review round 2: the live values are each model's point skill on the group's own raw
    # rows against the reference, on weighted_crps (tail_weight is declared here).
    raw = one[(one.unit == 'C') & (one.variant == 'raw')]
    means = raw.groupby('model').weighted_crps.mean()
    line = next(line for line in spawned if line.split()[3] == 'C').split()
    assert line[4] == f"n={int((raw.model == 'reference').sum())}"
    assert line[5:-1] == [f"{m}={100*(1-means[m]/means['reference']):.2f}"
                          for m in ('twin_a', 'twin_b', 'boost')]


@pytest.mark.parametrize('width', ['0', '', 'two', '-1'])
def test_a_malformed_group_width_refuses_before_writing(tmp_path, monkeypatch, width):
    monkeypatch.setenv(WORKERS, width)
    config, frame = _worker_study(tmp_path, 'bad')
    with pytest.raises(ValueError, match=WORKERS):
        ChronologicalCDFStudy(config).run(frame)
    assert not (tmp_path/'bad').exists()


def test_group_workers_refuse_a_pooled_model_before_writing(tmp_path, monkeypatch):
    monkeypatch.setenv(WORKERS, '2')
    config, frame = _worker_study(tmp_path, 'pooled', pooled=True)
    with pytest.raises(ValueError, match=r"\['boost'\] fit once over every group"):
        ChronologicalCDFStudy(config).run(frame)
    assert not (tmp_path/'pooled').exists()
    monkeypatch.setenv(WORKERS, '1')   # one worker keeps the pooled path
    ChronologicalCDFStudy(config).run(frame)


@pytest.mark.parametrize('width', ['1', '2'])
def test_a_failing_group_fails_the_run_naming_the_group(tmp_path, monkeypatch, width):
    monkeypatch.setenv(WORKERS, width)
    config, frame = _worker_study(tmp_path, 'fail', groups=('A', 'B'))
    frame.loc[frame.unit == 'B', 't'] = np.inf   # the imputer refuses B's fit band
    with pytest.raises(ValueError, match='infinity') as raised:
        ChronologicalCDFStudy(config).run(frame)
    assert any("group 'B'" in note for note in raised.value.__notes__)
    assert not (tmp_path/'fail'/'scores.parquet').exists()


def _calibration_hole(tmp_path):
    """B misses 01-28..02-02: fold 3 holds no B calibration row (fold 2 no B evaluation row)."""
    missing = {f'2020-01-{d}' for d in (28, 29, 30, 31)} | {'2020-02-01', '2020-02-02'}
    rows = _late_rows(start='2020-01-01', missing=missing)
    spec, _ = _fold_table(tmp_path, rows, 1)
    config = _fold_config(tmp_path, spec)
    config['features'] = ['h', 'scale', 't', 'is_B']
    config['models']['reference']['calibrate'] = False
    config['models']['scaled'] = {     # an unpooled fit that reads its group's calibration rows
        'class': 'dskit.pipeline.libs.predictive_cdf:ScaledEmpiricalCDF',
        'params': {'alpha': 1., 'floor': .01, 'knots': 11}, 'calibrate': False}
    config['min_task_fit_rows'] = 4
    return config, pd.DataFrame([r for r in rows if r['end'] < HOLDOUT])


def test_an_unreadable_calibration_band_refuses_before_any_fit(tmp_path):
    # Review round 1 (C1): the per-ticker zoo's candidates early-stop on their own ticker's
    # calibration rows; an admitted ticker with none used to refuse only when the loop reached
    # it, hours into a stage. Group A precedes B, so a loop-time refusal leaves A's curves.
    config, frame = _calibration_hole(tmp_path)
    with pytest.raises(ValueError, match=r"empty calibration band: B 3, which \['scaled'\] read "
                                         r"\(1 group-split\(s\) in all"):
        ChronologicalCDFStudy(config).run(frame)
    assert not list((tmp_path/'out').glob('*.npz'))
    assert not (tmp_path/'out'/'counts.json').exists()


def test_min_task_cal_rows_makes_a_group_wait_while_its_calibration_band_is_short(tmp_path):
    config, frame = _calibration_hole(tmp_path)
    config['min_task_cal_rows'] = 1
    scores = ChronologicalCDFStudy(config).run(frame)
    b = scores[scores.unit == 'B']
    assert {2, 3}.isdisjoint(b.fold) and len(set(b.fold)) >= 2   # fold 3 waits, others score
    ledger = json.loads((tmp_path/'out/admission.json').read_text())
    assert ledger['min_task_cal_rows'] == 1
    fold3 = next(r for r in ledger['not_evaluated'] if (r['group'], r['fold']) == ('B', 3))
    assert (fold3['reason'], fold3['calibration_rows'], fold3['dropped_evaluation_rows']) == (
        'waiting', 0, 5)
    # Undeclared, the ledger is unchanged: no calibration floor recorded.
    del config['min_task_cal_rows']
    config['models'].pop('scaled')
    config['output'] = str(tmp_path/'plain')
    ChronologicalCDFStudy(config).run(frame)
    assert 'min_task_cal_rows' not in json.loads((tmp_path/'plain/admission.json').read_text())


@pytest.mark.parametrize('value, declared_fit', [(0, True), (True, True), (1.5, True), ('1', True),
                                                 (1, False)])
def test_min_task_cal_rows_is_an_integer_of_at_least_one_beside_the_fit_floor(
        tmp_path, value, declared_fit):
    _, spec, _ = _fold_setup(tmp_path)
    config = _fold_config(tmp_path, spec)
    config['min_task_cal_rows'] = value
    if declared_fit:
        config['min_task_fit_rows'] = 1
    with pytest.raises(ValueError, match='min_task_cal_rows'):
        ChronologicalCDFStudy(config)


def test_group_workers_keep_at_most_twice_their_width_in_flight(tmp_path, monkeypatch):
    # Review round 1 (M2): more groups than the window, so the refill path runs, and the
    # window is the bound on copied group rows.
    import concurrent.futures

    monkeypatch.delenv(WORKERS, raising=False)
    groups = ('A', 'B', 'C', 'D', 'E', 'F')
    config, frame = _worker_study(tmp_path, 'one', groups=groups)
    ChronologicalCDFStudy(config).run(frame)
    submitted, peak = [], []
    real = concurrent.futures.ProcessPoolExecutor.submit

    def counting(pool, fn, *args):
        future = real(pool, fn, *args)
        submitted.append(future)
        peak.append(sum(not f.done() for f in submitted))
        return future

    monkeypatch.setattr(concurrent.futures.ProcessPoolExecutor, 'submit', counting)
    monkeypatch.setenv(WORKERS, '2')
    config['output'] = str(tmp_path/'two')
    ChronologicalCDFStudy(config).run(frame)
    assert len(submitted) == len(groups) and max(peak) <= 3   # 2W - 1 unfinished at most
    assert _written(tmp_path/'one') == _written(tmp_path/'two')


def test_in_process_a_failing_group_stops_the_run_before_the_next_is_fitted(tmp_path, monkeypatch):
    # Review round 2: one worker fits one group at a time, as the loop always did.
    monkeypatch.setenv(WORKERS, '1')
    config, frame = _worker_study(tmp_path, 'first', groups=('A', 'B'))
    frame.loc[frame.unit == 'A', 't'] = np.inf
    with pytest.raises(ValueError, match='infinity'):
        ChronologicalCDFStudy(config).run(frame)
    assert not list((tmp_path/'first').glob('B-*.npz'))


class _DiesWhenUnpickled:
    """A diagnostic whose unpickling ends the process: a group worker that dies (as if killed)."""

    def __reduce__(self):
        import os
        return os._exit, (3,)

    def __call__(self, frame, curve, draws):
        return {}


def test_a_dead_group_worker_fails_the_run_naming_the_unfinished_groups(tmp_path, monkeypatch):
    from concurrent.futures.process import BrokenProcessPool

    monkeypatch.setenv(WORKERS, '2')
    config, frame = _worker_study(tmp_path, 'dead', groups=('A', 'B', 'C'))
    with pytest.raises(BrokenProcessPool) as raised:
        ChronologicalCDFStudy(config).run(frame, _DiesWhenUnpickled())
    note = next(n for n in raised.value.__notes__ if 'a group worker died' in n)
    assert "'A'" in note and "'B'" in note and "'C'" in note   # 2W - 1 = 3 were unfinished
    assert not (tmp_path/'dead'/'scores.parquet').exists()


@pytest.mark.parametrize("cdf_limit,w1_limit", [(.5, .5), (None, .5), (.5, None), (None, None)])
def test_mean_preserving_projection_has_payoff_and_tail_evidence(cdf_limit, w1_limit):
    assert hasattr(predictive_cdf, "MeanPreservingCDFGrid"), (
        "missing mean-preserving projection; right-endpoint CDF masses bias payoffs")
    project = predictive_cdf.MeanPreservingCDFGrid(
        [1., 2., 3.], lambda x: np.clip(x / 4., 0., 1.), spot=2.,
        quadrature_tolerance=1e-9, payoff_tolerance=1e-9,
        cdf_tolerance=cdf_limit, w1_tolerance=w1_limit, integration_limit=100)
    np.testing.assert_allclose(project.masses, [.375, .25, .375], atol=1e-10)
    assert project.masses @ project.grid == pytest.approx(2.)
    assert project.evidence["lower_tail_mass"] == pytest.approx(.25)
    assert project.evidence["upper_tail_mass"] == pytest.approx(.25)
    assert project.evidence["clipped_w1_over_spot"] == pytest.approx(.0625)
    assert project.evidence["full_w1_over_spot"] is None
    assert project.evidence["max_payoff_error"] < 1e-9

    assert project.evidence["cdf_tolerance"] == cdf_limit
    assert project.evidence["w1_tolerance"] == w1_limit


def test_discrete_grid_bands_restrict_worst_loss_and_refuse_invalid_sets():
    assert hasattr(predictive_cdf.DiscreteCDFGrid, "from_masses"), (
        "missing validated direct mass and band doorway")
    grid = predictive_cdf.DiscreteCDFGrid.from_masses([0., 1., 2.], [0., 1., 0.])
    assert grid.worst_expected_loss([1., 0., 1.], 1., 1.,
                                   q_lo=[0., 1., 1.],
                                   q_hi=[0., 1., 1.]) == pytest.approx(0.)
    assert grid.worst_expected_loss([1., 0., 1.], 1., 1.,
                                   q_lo=[0., .8, 1.],
                                   q_hi=[.2, 1., 1.]) == pytest.approx(.4)
    for lo, hi in (([0., 0., 1.], None),
                   ([.1, .9, 1.], [.2, 1., 1.]),
                   ([0., .9, 1.], [0., .8, 1.]),
                   ([0., 0., 0.], [1., 1., 1.]),
                   ([0., 0., 1.], [1., .8, 1.])):
        with pytest.raises(ValueError, match="band"):
            grid.worst_expected_loss([1., 0., 1.], 0., 1., q_lo=lo, q_hi=hi)
    with pytest.raises(ValueError, match="band"):
        grid.choose([], 1., 1., q_lo=[0., 0., 1.])


def test_mean_preserving_projection_atoms_empty_cells_and_all_linear_payoffs():
    from itertools import combinations

    # Atoms include tails, an exact grid knot and two within-cell outcomes.
    outcomes = np.array([-3., 1., 1.3, 2.7, 8.])
    probabilities = np.array([.1, .2, .25, .3, .15])
    cdf = lambda x: float(probabilities[outcomes <= x].sum())
    grid = np.array([0., 1., 2., 3., 4., 5.])
    projected = predictive_cdf.MeanPreservingCDFGrid(
        grid, cdf, spot=2., quadrature_tolerance=1e-8, payoff_tolerance=1e-8,
        cdf_tolerance=1., w1_tolerance=1., integration_limit=100,
        breakpoints=[1., 1.3, 2.7])
    np.testing.assert_allclose(projected.masses, [.1, .375, .165, .21, 0., .15],
                               atol=1e-10)
    for lp, sp, sc, lc in combinations(grid, 4):
        def loss(x):
            return (np.maximum(sp-x, 0.) - np.maximum(lp-x, 0.)
                    + np.maximum(x-sc, 0.) - np.maximum(x-lc, 0.))
        actual = projected.masses @ loss(grid)
        expected = probabilities @ loss(outcomes)
        assert actual == pytest.approx(expected, abs=1e-9)
    assert projected.evidence["full_w1_over_spot"] is None


@pytest.mark.parametrize("override,match", [
    ({"quadrature_tolerance": None}, "tolerances"),
    ({"payoff_tolerance": -1.}, "tolerances"),
    ({"spot": True}, "tolerances"),
    ({"integration_limit": 1.5}, "tolerances"),
    ({"cdf_tolerance": .01}, "mesh"),
    ({"w1_tolerance": .001}, "mesh"),
    ({"cdf_tolerance": None, "w1_tolerance": .001}, "mesh"),
    ({"w1_tolerance": None, "cdf_tolerance": .01}, "mesh"),
    ({"cdf_tolerance": True, "w1_tolerance": None}, "tolerances"),
    ({"cdf_tolerance": None, "w1_tolerance": float("inf")}, "tolerances"),
    ({"cdf_tolerance": None, "w1_tolerance": None, "payoff_tolerance": None}, "tolerances"),
    ({"breakpoints": [4.]}, "breakpoints"),
    ({"breakpoints": [2., 1.5]}, "breakpoints"),
])
def test_mean_preserving_projection_requires_explicit_numerical_limits(override, match):
    kwargs = dict(spot=2., quadrature_tolerance=1e-9, payoff_tolerance=1e-9,
                  cdf_tolerance=.5, w1_tolerance=.5, integration_limit=100)
    kwargs.update(override)
    with pytest.raises(ValueError, match=match):
        predictive_cdf.MeanPreservingCDFGrid(
            [1., 2., 3.], lambda x: np.clip(x/4., 0., 1.), **kwargs)


@pytest.mark.parametrize("cdf", [
    lambda x: float("nan"),
    lambda x: 1.1,
    lambda x: [0.5],
    lambda x: 1.-x/4.,
])
@pytest.mark.parametrize("limit", [1., None])
def test_mean_preserving_projection_refuses_invalid_cdf(cdf, limit):
    with pytest.raises(ValueError, match="CDF"):
        predictive_cdf.MeanPreservingCDFGrid(
            [1., 2., 3.], cdf, spot=1., quadrature_tolerance=1e-8,
            payoff_tolerance=1e-8, cdf_tolerance=limit, w1_tolerance=limit,
            integration_limit=100)


def test_mean_preserving_projection_refuses_unresolved_quadrature():
    # Discontinuous off-mesh CDF needs subdivision: an insufficient limit refuses.
    with pytest.raises(ValueError, match="quadrature"):
        predictive_cdf.MeanPreservingCDFGrid(
            [0., 1., 2.], lambda x: float(x >= .31415), spot=1.,
            quadrature_tolerance=1e-12, payoff_tolerance=1e-10,
            cdf_tolerance=1., w1_tolerance=1., integration_limit=1)


def test_discrete_grid_direct_masses_are_copied_and_validated():
    points = np.array([0., 1., 2.])
    masses = np.array([.2, .5, .3])
    grid = predictive_cdf.DiscreteCDFGrid.from_masses(points, masses)
    points[:] = 9.
    masses[:] = 0.
    np.testing.assert_allclose(grid.grid, [0., 1., 2.])
    np.testing.assert_allclose(grid.masses, [.2, .5, .3])
    for invalid in ([.1, .2, .3], [-.1, .8, .3], [0., 0.], [0., np.nan, 1.]):
        with pytest.raises(ValueError):
            predictive_cdf.DiscreteCDFGrid.from_masses([0., 1., 2.], invalid)


def test_discrete_grid_banded_choose_preserves_no_trade_and_nominal():
    grid = predictive_cdf.DiscreteCDFGrid.from_masses([0., 1., 2.], [.2, .5, .3])
    fixed = np.cumsum(grid.masses)
    candidates = [{"id": "one", "net_credit": .4, "loss": [1., 0., 1.]}]
    assert grid.choose(candidates, 1., 1., q_lo=fixed, q_hi=fixed)["id"] is None
    assert grid.worst_expected_loss([1., 0., 1.], 0., 1.,
                                   q_lo=fixed, q_hi=fixed) == pytest.approx(.5)
    assert grid.worst_expected_loss([1., 0., 1.], 1., 1.,
                                   q_lo=[0., 0., 1.],
                                   q_hi=[1., 1., 1.]) == pytest.approx(1.)


def test_projection_admission_includes_actual_payoff_quadrature_uncertainty():
    # Analytic E[(3-X)+] = integral_0^3 (x/3)^1000 dx = 3/1001.
    kwargs = dict(spot=1., quadrature_tolerance=1., payoff_tolerance=1.,
                  cdf_tolerance=1., w1_tolerance=10., integration_limit=100)
    loose = predictive_cdf.MeanPreservingCDFGrid(
        [0., 1., 2., 3.], lambda x: (x/3.)**1000, **kwargs)
    analytic = 3./1001
    actual = loose.masses @ np.maximum(3.-loose.grid, 0.)
    assert abs(actual-analytic) > 1e-6  # Fixture exposes nontrivial integration error.
    assert loose.evidence["payoff_reconstruction_residual"] < 1e-12
    assert loose.evidence["max_payoff_error"] >= abs(actual-analytic)
    assert loose.evidence["moment_quadrature_error_estimate"] > 1e-6
    kwargs["payoff_tolerance"] = 1e-12
    with pytest.raises(ValueError, match="payoff"):
        predictive_cdf.MeanPreservingCDFGrid(
            [0., 1., 2., 3.], lambda x: (x/3.)**1000, **kwargs)


def test_projection_w1_admission_accounts_for_quadrature_and_projection_uncertainty():
    # For F(x)=(x/3)^n and each emitted CDF height q, integrate |F-q|
    # analytically by splitting at the exact crossing 3*q**(1/n).
    exponent = 200
    kwargs = dict(spot=1., quadrature_tolerance=1., payoff_tolerance=1.,
                  cdf_tolerance=1., w1_tolerance=10., integration_limit=100)
    loose = predictive_cdf.MeanPreservingCDFGrid(
        [0., 1., 2., 3.], lambda x: (x/3.)**exponent, **kwargs)
    actual_distance = 0.
    for a, b, q in zip(loose.grid[:-1], loose.grid[1:],
                       np.cumsum(loose.masses)[:-1]):
        crossing = np.clip(3.*q**(1./exponent), a, b)
        def area(x):
            return 3.*(x/3.)**(exponent+1)/(exponent+1)
        actual_distance += (
            q*(crossing-a)-(area(crossing)-area(a))
            + area(b)-area(crossing)-q*(b-crossing))
    sampled = loose.evidence["clipped_w1_over_spot"]
    assert actual_distance-sampled > 1e-6
    evidence = loose.evidence
    assert evidence["clipped_w1_admission_upper_estimate_over_spot"] >= actual_distance
    assert evidence["clipped_w1_error_estimate_over_spot"] == pytest.approx(
        evidence["distance_quadrature_error_estimate"]
        + evidence["moment_quadrature_error_estimate"]
        + evidence["projection_transport_reconstruction_residual"])
    kwargs["w1_tolerance"] = (sampled+actual_distance)/2.
    with pytest.raises(ValueError, match="mesh"):
        predictive_cdf.MeanPreservingCDFGrid(
            [0., 1., 2., 3.], lambda x: (x/3.)**exponent, **kwargs)


@pytest.mark.parametrize("cdf_limit,w1_limit", [(1., 1.), (None, 1.), (1., None), (None, None)])
def test_nominal_strike_masses_projects_context_and_retains_curve(cdf_limit, w1_limit):
    node = predictive_cdf.NominalStrikeMasses(
        "m",
        dict(
            quadrature_tolerance=1e-8,
            payoff_tolerance=1e-7,
            cdf_tolerance=cdf_limit,
            w1_tolerance=w1_limit,
            integration_limit=100,
        ),
    )
    curve = {"kind": "mixture", "weights": [[1.0]], "means": [[0.0]], "scales": [[0.1]]}
    forecast = {
        "symbol": "A",
        "quote_date": "2025-01-02",
        "expiry": "2025-02-02",
        "spot": 100.0,
        "reference": 0.2,
        "curve": curve,
    }
    out = node.run(
        None,
        {
            "forecasts": [forecast],
            "chain": [
                {
                    "symbol": "A",
                    "quote_date": "2025-01-02",
                    "expiry": "2025-02-02",
                    "strike": 90,
                },
                {
                    "symbol": "A",
                    "quote_date": "2025-01-02",
                    "expiry": "2025-02-02",
                    "strike": 100,
                },
                {
                    "symbol": "A",
                    "quote_date": "2025-01-02",
                    "expiry": "2025-02-02",
                    "strike": 110,
                },
                {
                    "symbol": "A",
                    "quote_date": "wrong",
                    "expiry": "2025-02-02",
                    "strike": 1,
                },
            ],
            "skips": [],
        },
    )
    row = out["masses"][0]
    assert row["curve"] == curve and sum(row["masses"]) == pytest.approx(1.0)
    assert row["grid"] == [90.0, 100.0, 110.0] and not out["skips"]
    assert row["projection_evidence"]["clipped_w1_over_spot"] >= 0
    assert node.run(None, {"forecasts": [forecast], "chain": [], "skips": []})["skips"]


@pytest.mark.parametrize("kind", ["mixture", "student_mixture"])
def test_nominal_strike_masses_refuses_multrow_curves_and_keeps_skip_identity(kind):
    node = predictive_cdf.NominalStrikeMasses(
        "m",
        dict(
            quadrature_tolerance=1e-8,
            payoff_tolerance=1e-7,
            cdf_tolerance=1.0,
            w1_tolerance=1.0,
            integration_limit=10,
        ),
    )
    curve = {
        "kind": kind,
        "weights": [[1.0], [1.0]],
        "means": [[0.0], [0.0]],
        "scales": [[0.2], [0.2]],
    }
    if kind == "student_mixture":
        curve["degrees"] = 5
    f = {
        "symbol": "A",
        "quote_date": "2025-01-01",
        "expiry": "2025-02-01",
        "phase": "entry",
        "spot": 100.0,
        "reference": 0.2,
        "curve": curve,
        "fit_identity": "f",
    }
    out = node.run(
        None,
        {
            "forecasts": [f],
            "chain": [
                {
                    "symbol": "A",
                    "quote_date": "2025-01-01",
                    "expiry": "2025-02-01",
                    "strike": 90,
                },
                {
                    "symbol": "A",
                    "quote_date": "2025-01-01",
                    "expiry": "2025-02-01",
                    "strike": 110,
                },
            ],
        },
    )
    assert not out["masses"] and out["skips"][0]["fit_identity"] == "f"


@pytest.mark.parametrize(
    "name,bad",
    [
        ("cdf_tolerance", "bad"),
        ("cdf_tolerance", 2.0),
        ("w1_tolerance", float("nan")),
        ("payoff_tolerance", True),
        ("quadrature_tolerance", 0.0),
        ("integration_limit", 1.5),
    ],
)
def test_nominal_strike_projection_invalid_policy_refuses_at_construction(name, bad):
    params = dict(
        quadrature_tolerance=1e-8,
        payoff_tolerance=1e-7,
        cdf_tolerance=1.0,
        w1_tolerance=1.0,
        integration_limit=100,
    )
    params[name] = bad
    with pytest.raises(ValueError):
        predictive_cdf.NominalStrikeMasses("m", params)


def test_nominal_strike_projection_preserves_analytic_lognormal_capped_mean():
    import math
    from statistics import NormalDist

    params = dict(
        quadrature_tolerance=1e-8,
        payoff_tolerance=1e-7,
        cdf_tolerance=1.0,
        w1_tolerance=1.0,
        integration_limit=100,
    )
    forecast = {
        "symbol": "A",
        "quote_date": "2025-01-02",
        "expiry": "2025-02-02",
        "spot": 100.0,
        "reference": 0.2,
        "curve": {
            "kind": "mixture",
            "weights": [[1.0]],
            "means": [[0.3]],
            "scales": [[0.8]],
        },
    }
    chain = [
        {
            **{k: forecast[k] for k in ("symbol", "quote_date", "expiry")},
            "strike": strike,
        }
        for strike in (80.0, 90.0, 100.0, 120.0)
    ]
    row = predictive_cdf.NominalStrikeMasses("m", params).run(
        None, {"forecasts": [forecast], "chain": chain}
    )["masses"][0]
    # Independent closed-form E[clip(S exp(a Z), L, U)] for normal Z.
    mu, sigma = math.log(100.0) + 0.2 * 0.3, 0.2 * 0.8
    normal = NormalDist()

    def prob(x):
        return normal.cdf((math.log(x) - mu) / sigma)

    truncated_moment = math.exp(mu + sigma * sigma / 2) * (
        normal.cdf((math.log(120.0) - mu - sigma * sigma) / sigma)
        - normal.cdf((math.log(80.0) - mu - sigma * sigma) / sigma)
    )
    expected = 80.0 * prob(80.0) + truncated_moment + 120.0 * (1.0 - prob(120.0))
    assert sum(p * x for p, x in zip(row["masses"], row["grid"])) == pytest.approx(
        expected, abs=1e-7
    )
    from scipy.integrate import quad

    cumulative = 0.0
    raw_distance = 0.0
    for i, (left, right) in enumerate(zip(row["grid"], row["grid"][1:])):
        cumulative += row["masses"][i]
        crossing = math.exp(mu + sigma * normal.inv_cdf(cumulative))
        points = [crossing] if left < crossing < right else []
        raw_distance += quad(
            lambda x: abs(prob(x) - cumulative),
            left,
            right,
            points=points,
            epsabs=1e-10,
        )[0]
    assert row["projection_evidence"]["clipped_w1_over_spot"] == pytest.approx(
        raw_distance / 100.0, abs=1e-8
    )


def test_nominal_projection_refuses_duplicate_context_before_integration(monkeypatch):
    params = dict(quadrature_tolerance=1e-8, payoff_tolerance=1e-7,
                  cdf_tolerance=1., w1_tolerance=1., integration_limit=100)
    forecast = {"symbol": "A", "quote_date": "2025-01-02", "expiry": "2025-02-02"}
    def forbidden(*args, **kwargs):
        pytest.fail("projection started before duplicate-context validation")
    monkeypatch.setattr(predictive_cdf, "MeanPreservingCDFGrid", forbidden)
    with pytest.raises(ValueError, match="duplicate"):
        predictive_cdf.NominalStrikeMasses("m", params).run(
            None, {"forecasts": [forecast, dict(forecast)], "chain": []})


def test_nominal_projection_reports_overflowed_spot_as_identified_skip():
    params = dict(quadrature_tolerance=1e-8, payoff_tolerance=1e-7,
                  cdf_tolerance=1., w1_tolerance=1., integration_limit=100)
    row = {"symbol": "A", "quote_date": "2025-01-02", "expiry": "2025-02-02",
           "spot": 10**1000, "reference": .2}
    chain = [{**row, "strike": x} for x in (90., 100.)]
    out = predictive_cdf.NominalStrikeMasses("m", params).run(
        None, {"forecasts": [row], "chain": chain})
    assert out["masses"] == []
    assert len(out["skips"]) == 1
    assert out["skips"][0]["expiry"] == row["expiry"]


def test_nominal_projection_context_matching_scales_with_chain_size():
    class CountedRow(dict):
        lookups = 0
        def get(self, key, default=None):
            CountedRow.lookups += 1
            return super().get(key, default)

    params = dict(quadrature_tolerance=1e-8, payoff_tolerance=1e-7,
                  cdf_tolerance=1., w1_tolerance=1., integration_limit=100)
    forecasts, chain = [], []
    for i in range(20):
        row = dict(symbol=str(i), quote_date="2025-01-02", expiry="2025-02-02",
                   spot=100., reference=.2, curve=dict(
                       kind="mixture", weights=[[1.]], means=[[0.]], scales=[[1.]]))
        forecasts.append(row)
        chain.extend(CountedRow(symbol=row["symbol"], quote_date=row["quote_date"],
                                expiry=row["expiry"], strike=s) for s in (90., 110.))
    out = predictive_cdf.NominalStrikeMasses("m", params).run(
        None, {"forecasts": forecasts, "chain": chain})
    assert len(out["masses"]) == 20 and not out["skips"]
    assert {r["symbol"] for r in out["masses"]} == {str(i) for i in range(20)}
    # Bound matching work independently of the number of other contexts.
    assert CountedRow.lookups <= 6 * len(chain)


# ---- cdf-public-seams: the public factories and the global-only loss spec ---

def _state_digest(module):
    """Digest of a module's state_dict names, shapes and float64 values."""
    h = hashlib.sha256()
    for name, value in module.state_dict().items():
        h.update(f"{name}:{tuple(value.shape)}".encode())
        h.update(value.double().numpy().tobytes())
    return h.hexdigest()


_STACK_GOLDEN = {
    "relu_drop": "a1d8025db7f54a47ac865f513f0926369aa81c10e03fb849f4643933dbec3271",
    "tanh_plain": "cc7322a00fd0e0d9604d0323dfdf9fdc42989db19acc956369ce148293434200",
}


@pytest.mark.parametrize(("label", "activation", "dropout"), [
    ("relu_drop", "relu", .2), ("tanh_plain", "tanh", 0.)])
def test_mlp_stack_and_build_module_keep_the_state_dict_byte_identical(
        label, activation, dropout):
    torch = pytest.importorskip("torch")
    model = MixtureMLPCDF(components=2, hidden=[6, 4], activation=activation,
                          dropout=dropout, device="cpu")
    torch.manual_seed(3)
    built = model._build_module(5)
    torch.manual_seed(3)
    stacked = predictive_cdf.mlp_stack(5, [6, 4], activation, dropout, 6)
    assert _state_digest(built) == _state_digest(stacked) == _STACK_GOLDEN[label]
    assert [type(m) for m in built] == [type(m) for m in stacked]


def test_mlp_activations_has_one_owner_and_stack_refuses_unknown():
    pytest.importorskip("torch")
    assert set(predictive_cdf.MLP_ACTIVATIONS) == {"tanh", "relu", "silu"}
    with pytest.raises(ValueError):
        predictive_cdf.mlp_stack(3, [4], "gelu", 0., 2)
    with pytest.raises(ValueError):
        MixtureMLPCDF(activation="gelu", device="cpu")


def test_mixture_parts_is_the_estimators_parts_transform():
    torch = pytest.importorskip("torch")
    model = MixtureMLPCDF(components=3, device="cpu", min_scale=.2)
    raw = torch.randn(5, 9, dtype=torch.float64)
    for got, want in zip(predictive_cdf.mixture_parts(raw, .2), model._parts(raw)):
        torch.testing.assert_close(got, want, rtol=0, atol=0)
    logw, mu, sigma = predictive_cdf.mixture_parts(raw, .2)
    np.testing.assert_allclose(logw.exp().sum(1).numpy(), 1., atol=1e-12)
    assert (sigma > .2).all()


def test_mixture_family_is_the_registered_family_and_refuses_unknown():
    assert set(predictive_cdf.MIXTURE_FAMILY_KINDS) == {"gaussian", "student"}
    assert isinstance(predictive_cdf.mixture_family(dict(_GAUSSIAN)),
                      predictive_cdf._GaussianFamily)
    student = predictive_cdf.mixture_family(dict(_STUDENT))
    assert isinstance(student, predictive_cdf._StudentFamily) and student.degrees == 5
    for bad in ({"kind": "laplace"}, {}, None, {"kind": "student"},
                {"kind": "student", "degrees": 2}):
        with pytest.raises(ValueError):
            predictive_cdf.mixture_family(bad)


def test_torch_cdf_still_refuses_a_global_only_loss_list():
    for losses in ([{"kind": "crps", "weight": 1.}], [{"kind": "nll", "weight": 1.}],
                   [{"kind": "tail_crps", "weight": 1.}]):
        with pytest.raises(ValueError, match="composite loss"):
            predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses, device="cpu")


_SPEC_WINGS = [[-6., -2.], [2., 6.]]


def _spec(losses, **kw):
    return predictive_cdf.MixtureLossSpec(losses=losses, **kw)


@pytest.mark.parametrize("losses", [
    [{"kind": "crps", "weight": 1.}], [{"kind": "nll", "weight": 2}],
    [{"kind": "nll", "weight": 1.}, {"kind": "crps", "weight": .5}]])
def test_mixture_loss_spec_accepts_global_only_terms(losses):
    assert _spec(losses).loss_config == losses


def test_mixture_loss_spec_accepts_crps_plus_tail_crps_with_intervals():
    spec = _spec([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
                 tail_intervals=_SPEC_WINGS, family={"kind": "student", "degrees": 5})
    assert isinstance(spec.family, predictive_cdf._StudentFamily)


@pytest.mark.parametrize(("losses", "kw"), [
    ([], {}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "crps", "weight": 1.}], {}),
    ([{"kind": "decision_brier", "weight": 1.}], {}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "decision_log", "weight": 1.}], {}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "wing_twcrps", "weight": 1.}],
     {"tail_intervals": _SPEC_WINGS}),
    ([{"kind": "crps", "weight": 0.}], {}),
    ([{"kind": "crps", "weight": 1., "extra": 1}], {}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}], {}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
     {"tail_intervals": []}),
    ([{"kind": "crps", "weight": 1.}], {"tail_intervals": _SPEC_WINGS}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
     {"tail_intervals": [[-6., -2.], [-3., 1.]]}),
    ([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
     {"tail_intervals": [[2., -2.]]}),
    ([{"kind": "crps", "weight": 1.}], {"family": {"kind": "laplace"}}),
])
def test_mixture_loss_spec_refuses_invalid_specs(losses, kw):
    with pytest.raises(ValueError):
        _spec(losses, **kw)


def test_mixture_loss_spec_allows_touching_intervals():
    _spec([{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}],
          tail_intervals=[[-6., -2.], [-2., 0.]])


def test_mixture_loss_spec_refuses_unknown_arguments():
    with pytest.raises(TypeError):
        _spec([{"kind": "crps", "weight": 1.}], tail_weight=1.)


def _flat_batch(rows=6):
    import torch
    w, m, s, y = _draw_mixture(rows=rows, seed=9)
    return [torch.tensor(a, dtype=torch.float64) for a in (y, np.log(w), m, s)]


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_mixture_loss_spec_crps_tail_equals_torch_cdf_objective(name):
    torch = pytest.importorskip("torch")
    config = dict(_GAUSSIAN if name == "gaussian" else _STUDENT)
    losses = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]
    y, logw, mu, sigma = _flat_batch()
    spec = _spec(losses, family=config, tail_intervals=WINGS)
    got = spec.loss(y, logw, mu, sigma)
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=losses,
                                    family=config, device="cpu")
    context = _zoo_context(len(y))
    model.fit_decision_context(context, context)
    training = model._training_context(np.zeros((len(y), 1)))
    want = model._objective_loss(y[:, None], logw, mu, sigma, torch.arange(len(y)), training)
    assert got.dim() == 0
    assert got.item() == pytest.approx(want.item(), rel=0, abs=1e-9)


@pytest.mark.parametrize("name", ["gaussian", "student"])
def test_mixture_loss_spec_global_terms_are_the_family_means(name):
    torch = pytest.importorskip("torch")
    config = dict(_GAUSSIAN if name == "gaussian" else _STUDENT)
    y, logw, mu, sigma = _flat_batch()
    family = _family(name)
    crps, nll = family.crps(y[:, None], logw, mu, sigma), -torch.logsumexp(
        logw + family.log_density(y[:, None], mu, sigma), dim=1)
    got = _spec([{"kind": "crps", "weight": .4}, {"kind": "nll", "weight": 1.5}],
                family=config).loss(y, logw, mu, sigma)
    assert got.item() == pytest.approx((.4*crps.mean() + 1.5*nll.mean()).item(), abs=1e-12)
    # A (rows, 1) target is the same objective as the flat one.
    again = _spec([{"kind": "crps", "weight": .4}, {"kind": "nll", "weight": 1.5}],
                  family=config).loss(y[:, None], logw, mu, sigma)
    assert again.item() == got.item()


def test_mixture_loss_spec_is_differentiable_and_float32_matches_float64():
    torch = pytest.importorskip("torch")
    losses = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]
    spec = _spec(losses, tail_intervals=WINGS)
    y, logw, mu, sigma = _flat_batch()
    want = spec.loss(y, logw, mu, sigma).item()
    f32 = [t.float().clone() for t in (y, logw, mu, sigma)]
    for t in f32[1:]:
        t.requires_grad_(True)
    got = spec.loss(*f32)
    assert got.dtype == torch.float32
    got.backward()
    assert all(torch.isfinite(t.grad).all() and t.grad.abs().sum() > 0 for t in f32[1:])
    assert got.item() == pytest.approx(want, rel=1e-5)


def test_mixture_loss_spec_refuses_malformed_tensors():
    pytest.importorskip("torch")
    spec = _spec([{"kind": "crps", "weight": 1.}])
    y, logw, mu, sigma = _flat_batch()
    with pytest.raises(ValueError):
        spec.loss(y[:-1], logw, mu, sigma)
    with pytest.raises(ValueError):
        spec.loss(y, logw, mu[:, :2], sigma)
    with pytest.raises(ValueError):
        spec.loss(y.reshape(2, 3), logw, mu, sigma)

# -- analytic moments and the CurveMoments node (ADR-0259) --------------------

def _moments_ctx():
    from dskit.pipeline.node import NodeContext
    return NodeContext(name="t", asof="2026-01-01", run_dir="/nonexistent")


def test_mixture_moments_are_the_analytic_mean_and_standard_deviation():
    curve = MixtureCurve([[.25, .75]], [[-1., 2.]], [[.5, 1.5]])
    mean, sd = curve.moments()
    m = .25 * -1 + .75 * 2
    second = .25 * (.25 + 1) + .75 * (2.25 + 4)
    assert mean == pytest.approx([m]) and sd == pytest.approx([np.sqrt(second - m * m)])
    student = predictive_cdf.StudentMixtureCurve([[1.]], [[0.]], [[2.]], degrees=5)
    assert student.moments()[1] == pytest.approx([2. * np.sqrt(5 / 3)])
    two_rows = MixtureCurve([[1.], [1.]], [[3.], [0.]], [[1.], [2.]])
    assert two_rows.moments()[0] == pytest.approx([3., 0.])
    assert two_rows.moments()[1] == pytest.approx([1., 2.])


def _curve_rows():
    return [{"symbol": "A", "quote_date": "2024-01-02", "spot": 10., "reference": .2,
             "curve": {"kind": "mixture", "weights": [[1.]], "means": [[.5]], "scales": [[1.]]},
             "extra": "dropped by keep"},
            {"symbol": "B", "quote_date": "2024-01-02", "spot": 20., "reference": .1,
             "curve": {"kind": "student_mixture", "weights": [[1.]], "means": [[0.]],
                       "scales": [[1.]], "degrees": 5},
             "extra": "dropped by keep"}]


def test_curve_moments_node_writes_the_declared_moments_and_projects_to_keep():
    node = predictive_cdf.CurveMoments("m", {
        "curve_field": "curve", "reference_field": "reference",
        "fields": {"sd_z": "sd_z", "sd_return": "sd", "mean_return": "mu"},
        "keep": ["symbol", "quote_date", "spot"]})
    out = node.run(_moments_ctx(), {"records": _curve_rows()})
    a, b = out["records"]
    assert a == {"symbol": "A", "quote_date": "2024-01-02", "spot": 10., "sd_z": pytest.approx(1.),
                 "sd": pytest.approx(.2), "mu": pytest.approx(.1)}
    assert b["sd_z"] == pytest.approx(np.sqrt(5 / 3)) and b["sd"] == pytest.approx(.1 * np.sqrt(5 / 3))
    assert out["metrics"] == {"rows": 2, "kinds": {"mixture": 1, "student_mixture": 1}}
    everything = predictive_cdf.CurveMoments("m", {
        "curve_field": "curve", "reference_field": "reference", "fields": {"sd_z": "sd_z"}})
    rows = _curve_rows()
    assert set(everything.run(_moments_ctx(), {"records": rows})["records"][0]) == set(rows[0]) | {"sd_z"}
    assert predictive_cdf.CurveMoments.role == "transform"
    assert "CurveMoments" in predictive_cdf.__all__


def test_curve_moments_node_refuses_by_row_and_default_denies():
    good = {"curve_field": "curve", "reference_field": "reference", "fields": {"sd_z": "sd_z"}}
    for bad in ({**good, "typo": 1}, {**good, "fields": {}}, {**good, "fields": {"sd_q": "x"}},
                {**good, "fields": {"sd_z": "a", "sd_return": "a"}}, {**good, "fields": {"sd_z": ""}},
                {**good, "keep": []}, {**good, "keep": ["symbol", "symbol"]},
                {**good, "keep": ["sd_z"]}, {**good, "curve_field": ""}, {**good, "reference_field": 3}):
        assert predictive_cdf.CurveMoments.validate_params(bad), bad
    assert predictive_cdf.CurveMoments.validate_params(good) == []
    node = predictive_cdf.CurveMoments("m", good)
    row = {"reference": .2,
           "curve": {"kind": "mixture", "weights": [[1.]], "means": [[0.]], "scales": [[1.]]}}
    two_rows = {"kind": "mixture", "weights": [[1.], [1.]], "means": [[0.], [0.]],
                "scales": [[1.], [1.]]}
    for broken in ({**row, "reference": 0.}, {**row, "reference": None}, {**row, "reference": True},
                   {**row, "curve": {"kind": "grid"}}, {**row, "curve": None},
                   {**row, "curve": {"kind": "mixture", "weights": [[1.]]}},
                   {**row, "curve": two_rows}, {**row, "sd_z": 1.}):
        with pytest.raises(ValueError, match="row 1"):
            node.run(_moments_ctx(), {"records": [row, broken]})
    with pytest.raises(ValueError, match="row 0"):
        predictive_cdf.CurveMoments("m", {**good, "keep": ["missing"]}).run(
            _moments_ctx(), {"records": [row]})


@pytest.mark.parametrize("growth", [0.95, 1.0, 1.07])
def test_option_price_cdf_discount_invariance(growth):
    original = _priced_options()
    discounted = original.copy()
    discounted["mark"] /= growth
    before = discounted.copy(deep=True)
    owner = predictive_cdf.OptionPriceCDF(**_option_curve_params())
    expected = owner.estimate(original, 100)
    actual = owner.estimate(discounted, 100, growth=growth)
    assert actual["eligible"]
    for field in ("forward_ratio", "quantiles", "raw_projected_probabilities"):
        np.testing.assert_allclose(actual[field], expected[field], atol=1e-12)
    pd.testing.assert_frame_equal(discounted, before)


@pytest.mark.parametrize("growth", [0, -1, True, float("nan"), float("inf"), "1"])
def test_option_price_cdf_refuses_invalid_discount_growth(growth):
    result = predictive_cdf.OptionPriceCDF(**_option_curve_params()).estimate(
        _priced_options(), 100, growth=growth)
    assert result == {"eligible": False, "reasons": ["invalid_growth"]}



def test_grid_moments_uniform_and_atom():
    curve = predictive_cdf.GridCurve([[0., 2.], [3., 3.]], [[0., 1.], [0., 1.]])
    mean, sd = curve.moments()
    np.testing.assert_allclose(mean, [1., 3.])
    np.testing.assert_allclose(sd, [np.sqrt(1/3), 0.])


def test_a_strike_quoted_exactly_at_the_forward_belongs_to_both_wings():
    """A strike quoted at the forward is the ordinary case in a real chain: the put at ``strike <= forward``
    and the call at ``strike >= forward`` both stay, and their call-equivalents are pooled (ADR-0270 lens B).
    The call and put marks at that strike differ, so dropping either side alone moves the curve."""
    strikes = [80., 90., 95., 100., 110., 120.]
    puts = [1., 2., 3., 5., 11., 21.]
    calls = [21., 12., 7.5, 5.5, 1., 1.]          # per-strike forwards 100, 100, 99.5, 100.5, 100, 100: median 100
    rows = pd.DataFrame({"strike": strikes*2, "type": ["put"]*6+["call"]*6, "mark": puts+calls})
    probabilities = [0.1, 0.25, 0.5, 0.75, 0.9]
    live = predictive_cdf.OptionPriceCDF(probabilities, 1, 2, 1.0, 1.0)
    reference = _ReferenceOptionPriceCDF(probabilities, 1, 2, 1.0, 1.0)
    forwards = live.parity_forwards(rows)
    assert np.array_equal(forwards, reference.parity_forwards(rows)) and float(np.median(forwards)) == 100.
    got, want = live.estimate(rows, 100.), reference.estimate(rows, 100.)
    assert got["eligible"] and want["eligible"]
    assert np.array_equal(got["quantiles"], want["quantiles"])
    # Either side alone at the forward strike gives another curve, so a strict bound on either wing is caught.
    for side in ("put", "call"):
        alone = reference.estimate(rows[~((rows.strike == 100.) & (rows.type == side))], 100.)
        assert not alone["eligible"] or not np.array_equal(alone["quantiles"], got["quantiles"])


@pytest.mark.parametrize("kind", ["base", "composite"])
@pytest.mark.parametrize("mode", ["train", "eval", "mixed"])
@pytest.mark.parametrize("failure", [None, "forward", "objective"])
def test_monitor_restores_modes_and_preserves_inference(monkeypatch, kind, mode, failure):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    x = np.random.default_rng(35).normal(size=(12, 4))
    y = np.linspace(-1, 1, len(x))
    context = _zoo_context(len(x))
    if kind == "composite":
        model = _zoo_torch("mlp", epochs=1, dropout=.3)
        model.fit_decision_context(context, context).fit(x, y, x, y)
        model.fit_decision_context(context, context)
    else:
        model = _patience_model(epochs=1, patience=None, dropout=.3).fit(x, y, x, y)
    module = model.models[0]
    module.train(mode != "eval")
    if mode == "mixed":
        next(m for m in module.modules() if isinstance(m, torch.nn.Dropout)).eval()
    modes = [m.training for m in module.modules()]
    weights = {k: v.clone() for k, v in module.state_dict().items()}
    for param in module.parameters():
        param.grad = torch.ones_like(param)
    gradients = [p.grad.clone() for p in module.parameters()]
    before = model.curve(x).cdf([-.5, 0., .5]) if mode == "eval" else None
    forward, objective = model._forward, model._objective_loss
    calls = []

    def observe_forward(network, xx, hh):
        calls.append((any(m.training for m in network.modules()), torch.is_grad_enabled()))
        if failure == "forward":
            raise RuntimeError("monitor forward failure")
        return forward(network, xx, hh)

    def observe_objective(*args):
        if failure == "objective":
            raise RuntimeError("monitor objective failure")
        return objective(*args)

    monitor = model._monitor_set(x, y)
    with monkeypatch.context() as patch:
        patch.setattr(model, "_forward", observe_forward)
        patch.setattr(model, "_objective_loss", observe_objective)
        with torch.enable_grad():
            if failure:
                with pytest.raises(RuntimeError, match="monitor .* failure"):
                    model._monitor_loss(module, monitor)
            else:
                assert np.isfinite(model._monitor_loss(module, monitor))
            assert torch.is_grad_enabled()
    assert calls and all(call == (False, False) for call in calls)
    assert [m.training for m in module.modules()] == modes
    for key, value in module.state_dict().items():
        assert torch.equal(value, weights[key])
    for param, gradient in zip(module.parameters(), gradients):
        assert torch.equal(param.grad, gradient)
    if mode == "eval":
        np.testing.assert_array_equal(model.curve(x).cdf([-.5, 0., .5]), before)
        np.testing.assert_array_equal(model.curve(x).cdf([-.5, 0., .5]), before)



def test_raw_proxy_public_query_preserves_declared_quantiles_and_refuses_disorder():
    from dskit.pipeline.libs.predictive_cdf import OptionImpliedTransportCDF
    owner = OptionImpliedTransportCDF([3, 1], [.1, .9], 4, [5], 6, tail_width=2.)
    curve = owner.proxy_curve([[-1., 2.]])
    np.testing.assert_array_equal(curve.cdf([-3., -1., 2., 4.]), [[0., .1, .9, 1.]])
    with pytest.raises(ValueError, match="quantiles"):
        owner.proxy_curve([[2., -1.]])


# ---- ADR-0330 Amendment 5: median-to-knot decay instead of one end interval -------------------

@pytest.mark.parametrize("low", [True, False])
def test_median_tail_cap_uses_the_whole_distance_to_the_median(low):
    # Both ends have a short, nearly flat adjacent interval. The median is deliberately
    # not a knot, and the two sides differ, so end-interval and reflected-side errors fail.
    p = np.array([0., .04, .12, .35, .65, .83, .96, 1.])
    values = np.array([-.5, -.4, -.399, -.12, .18, .299, .3, .5])
    proxy = predictive_cdf.MedianTailCompletedOptionPriceCDF(**_option_curve_params())
    _, _, extra = proxy._complete_tails(p, values, 100., (60., 100.), (160., 100.))
    expected_scale = (.43 if low else .27)/np.log(.5/.04)
    side = extra["tails"]["low" if low else "high"]
    assert side["rule"] == "interior"
    assert side["scale"] == pytest.approx(expected_scale, rel=1e-12)
    assert side["probability"] == pytest.approx(.04*expected_scale/((.1 if low else .2)+expected_scale))


def test_median_tail_cap_changes_only_tail_values_of_the_existing_estimator():
    rows = _block_chain(_BLOCK_NEAR)
    for strike, right in ((70., "put"), (130., "call")):
        rows.loc[(rows.strike == strike) & (rows.type == right), "mark"] *= 1.2
    previous = _tail_completed().estimate(rows, 100.)
    got = predictive_cdf.MedianTailCompletedOptionPriceCDF(**_option_curve_params()).estimate(rows, 100.)
    assert previous["eligible"] and got["eligible"]
    ignored = {"quantiles", "tails"}
    assert {k: v for k, v in previous.items() if k not in ignored} == {
        k: v for k, v in got.items() if k not in ignored}
    levels = np.asarray(_option_curve_params()["probabilities"])
    inside = (levels >= got["probabilities"][1]) & (levels <= got["probabilities"][-2])
    np.testing.assert_array_equal(np.asarray(got["quantiles"])[inside], np.asarray(previous["quantiles"])[inside])
    assert got["tails"] != previous["tails"]
    assert np.isfinite(got["quantiles"]).all() and (np.diff(got["quantiles"]) >= 0).all()


@pytest.mark.parametrize("low", [True, False])
def test_median_tail_cap_leaves_a_side_at_half_probability_alone(low):
    p = np.array([0., .5, .7, 1.]) if low else np.array([0., .3, .5, 1.])
    values = np.array([-.3, -.1, .1, .3])
    proxy = predictive_cdf.MedianTailCompletedOptionPriceCDF(**_option_curve_params())
    with np.errstate(all="raise"):
        quantiles, _, extra = proxy._complete_tails(p, values, 100., (70., .5), (130., .5))
    assert extra["tails"]["low" if low else "high"] == {"probability": 0., "scale": None, "rule": "none"}
    levels = proxy.proxy_probabilities
    reached = levels < .5 if low else levels > .5
    np.testing.assert_array_equal(quantiles[reached], np.interp(levels, p, values)[reached])


# ---- ADR-0335 R1: fixed location with per-task heads shares ONE trainable mean vector ----

_R1_LOSSES = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.}]


def _r1_rows(n=24, heads=2, seed=3, only_head=None):
    """Two plain inputs then a one-hot head block; outcomes scaled per head so the heads differ."""
    rng = np.random.default_rng(seed)
    task = np.arange(n) % heads if only_head is None else np.full(n, only_head)
    x = np.column_stack([rng.normal(size=(n, 2)), np.eye(heads)[task]])
    return x, rng.normal(size=n)*(1.+task)


def _r1_context(n, prefix):
    """The study's fixed-wing records, written out (as its no-context branch builds them)."""
    return [{"identity": (prefix+str(i),), "thresholds": [-2.5, -.5, .5, 2.5], "weights": [.25]*4,
             "intervals": WINGS} for i in range(n)]


def _r1_model(encoder=None, **extra):
    settings = dict(encoder=encoder or {"kind": "mlp"}, losses=_R1_LOSSES, hidden=[4], epochs=3,
                    batch_size=8, seeds=[11, 29], device="cpu", deterministic=True)
    settings.update(extra)
    return predictive_cdf.TorchCDF(**settings)


def _r1_heads(**extra):
    return _r1_model(fixed_location=True, head_features=[2, 3], feature_indices=[0, 1], **extra)


def _r1_fit(model, x, y):
    model.fit_decision_context(_r1_context(len(x), "f"), _r1_context(len(x), "c"))
    return model.fit(x, y, x, y)


def test_shared_means_start_from_head_zero_mean_bias_without_drawing_a_random_number():
    import torch
    torch.manual_seed(5)
    shared = _r1_heads()._build_module(2)
    after_shared = torch.rand(3)
    torch.manual_seed(5)
    free = _r1_model(head_features=[2, 3], feature_indices=[0, 1])._build_module(2)
    after_free = torch.rand(3)
    assert torch.equal(after_shared, after_free)          # the RNG stream is unchanged
    names = dict(shared.named_parameters())
    assert set(names) == set(dict(free.named_parameters())) | {"shared_means"}
    for name, value in free.named_parameters():           # every other parameter is the same draw
        assert torch.equal(names[name], value)
    k = 3
    assert torch.equal(names["shared_means"].detach(), shared[-1].bias.detach()[k:2*k])
    assert names["shared_means"].requires_grad


def test_shared_means_are_identical_for_every_head_and_input_while_weights_and_scales_differ():
    x, y = _r1_rows()
    model = _r1_fit(_r1_heads(), x, y)
    probe = np.repeat(x[:1], 2, axis=0)
    probe[:, 2:] = np.eye(2)                              # the same inputs, head 0 then head 1
    curve = model.curve(np.vstack([probe, x]))
    np.testing.assert_array_equal(curve.means, np.repeat(curve.means[:1], len(curve.means), axis=0))
    shared = np.concatenate([m.shared_means.detach().numpy() for m in model.models])
    np.testing.assert_allclose(curve.means[0], shared, rtol=1e-6)
    assert not np.allclose(curve.scales[0], curve.scales[1])
    assert not np.allclose(curve.weights[0], curve.weights[1])
    assert all(model.parameters_moved)


def test_gradients_reach_the_shared_means_and_never_the_unused_head_mean_biases():
    import torch
    model = _r1_heads()
    x, _ = _r1_rows(n=6)
    module = model._build_module(2)
    hh = torch.tensor(model._heads(x), dtype=torch.long)
    logw, mu, sigma = model._forward(module, torch.tensor(x[:, :2], dtype=torch.float32), hh)
    (mu.square().sum() + sigma.sum() + logw.sum()).backward()
    assert module.shared_means.grad.abs().sum() > 0
    k = model.components
    bias = module[-1].bias.grad.reshape(2, 3*k)
    assert (bias[:, k:2*k] == 0).all() and bias[:, 2*k:].abs().sum() > 0


def test_shared_means_survive_a_checkpoint_with_their_seen_heads(tmp_path):
    import torch
    x, y = _r1_rows()
    model = _r1_fit(_r1_heads(), x, y)
    model.save_checkpoint(tmp_path/"fit")
    state = json.loads((tmp_path/"fit/state.json").read_text())
    assert state["seen_heads"] == [0, 1] and state["settings"]["fixed_location"] is True
    weights = torch.load(tmp_path/"fit/weights.pt", weights_only=True)
    assert all("shared_means" in w for w in weights)
    restored = predictive_cdf.TorchCDF.load_checkpoint(tmp_path/"fit")
    assert restored.fixed_location is True and restored.head_features == (2, 3)
    assert restored.seen_heads == {0, 1}
    for a, b in zip(model.models, restored.models):
        assert torch.equal(a.shared_means, b.shared_means)
    np.testing.assert_array_equal(model.curve(x).cdf([-.5, .5]), restored.curve(x).cdf([-.5, .5]))
    assert model._equivalence_state() == restored._equivalence_state()


def test_shared_means_refuse_an_unseen_head():
    x, y = _r1_rows(only_head=0)
    model = _r1_fit(_r1_heads(), x, y)
    other, _ = _r1_rows(n=2, only_head=1)
    with pytest.raises(ValueError, match="unseen head"):
        model.curve(other)


_R1_GRU = {"kind": "gru", "sequence_indices": [[0], [1]], "context_indices": [], "hidden_size": 3,
           "num_layers": 1}
#: The checkpoint settings a fixed-location GRU without heads wrote before ADR-0335 R1.
_R1_LEGACY_SETTINGS = {"components", "hidden", "epochs", "batch_size", "seeds", "device", "learning_rate",
                       "weight_decay", "min_scale", "activation", "dropout", "head_features",
                       "deterministic", "fixed_location", "encoder", "losses"}


def test_fixed_location_without_heads_keeps_the_output_bias_means_keys_and_settings(tmp_path):
    x, y = _r1_rows(heads=1)
    x = x[:, :2]
    model = _r1_fit(_r1_model(encoder=_R1_GRU, fixed_location=True), x, y)
    free = _r1_model(encoder=_R1_GRU)
    k = model.components
    curve = model.curve(x)
    expected = np.concatenate([m.head[-1].bias.detach().numpy()[k:2*k] for m in model.models])
    np.testing.assert_array_equal(curve.means, np.repeat(expected[None, :], len(x), axis=0))
    keys = [sorted(m.state_dict()) for m in model.models]
    assert keys == [sorted(free._build_module(2).state_dict())]*2
    assert not any("shared_means" in key for key in keys[0])
    model.save_checkpoint(tmp_path/"fit")
    state = json.loads((tmp_path/"fit/state.json").read_text())
    assert set(state["settings"]) == _R1_LEGACY_SETTINGS
    restored = predictive_cdf.TorchCDF.load_checkpoint(tmp_path/"fit")
    np.testing.assert_array_equal(curve.means, restored.curve(x).means)


def test_fixed_location_must_be_a_bool():
    with pytest.raises(ValueError, match="fixed_location must be a bool"):
        _r1_model(fixed_location=1)


# ---- ADR-0335 R2: a per-term context source; tail_crps on the fixed wings, listed terms on the row's context ----

_R2_LISTED = [[-1.2, -.3], [.4, 1.7]]


def _r2_listed(n, prefix):
    return [{"identity": (prefix+str(i),), "thresholds": [-1.2, -.3, .4, 1.7], "weights": [.25]*4,
             "intervals": _R2_LISTED} for i in range(n)]


def _r2_model(losses, sources, intervals=WINGS, **extra):
    settings = dict(encoder={"kind": "mlp"}, losses=losses, hidden=[4], epochs=2, batch_size=8, seeds=[11],
                    device="cpu", deterministic=True, context_sources=sources)
    if intervals is not None:
        settings["fixed_intervals"] = intervals
    settings.update(extra)
    return predictive_cdf.TorchCDF(**settings)


_LC = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": .5}, {"kind": "decision_brier", "weight": .5}]
_LC_SOURCES = {"tail_crps": "fixed", "decision_brier": "declared"}


def _r2_parts(n, seed=0):
    import torch
    g = torch.Generator().manual_seed(seed)
    y = torch.randn(n, 1, generator=g, dtype=torch.float64)
    logw = torch.log_softmax(torch.randn(n, 3, generator=g, dtype=torch.float64), 1)
    mu = torch.randn(n, 3, generator=g, dtype=torch.float64)
    sigma = torch.rand(n, 3, generator=g, dtype=torch.float64)+.3
    return y, logw, mu, sigma


def test_the_study_no_context_branch_and_the_fixed_source_share_one_owner(monkeypatch):
    calls = []
    original = predictive_cdf.DecisionRegionScores.fixed_wing_records

    def spy(identities, intervals):
        calls.append([list(i) for i in identities])
        return original(identities, intervals)
    monkeypatch.setattr(predictive_cdf.DecisionRegionScores, "fixed_wing_records", staticmethod(spy))
    _context_study()._decision_context_rows(_context_frame())
    model = _r2_model(_LC, _LC_SOURCES)
    model.fit_decision_context(_r2_listed(3, "f"), _r2_listed(2, "c"))
    assert calls[0] == [["A", "d1"], ["A", "d2"]]
    assert [["f0"], ["f1"], ["f2"]] in calls[1:] and [["c0"], ["c1"]] in calls[1:]


def test_the_fixed_owner_returns_exactly_the_study_wing_records():
    rows = predictive_cdf.DecisionRegionScores.fixed_wing_records([("A", "d1")], WINGS)
    assert rows == [{"identity": ("A", "d1"), "thresholds": [-2.5, -.5, .5, 2.5], "weights": [.25]*4,
                     "intervals": WINGS}]


def test_tail_crps_integrates_the_fixed_wings_and_wing_twcrps_the_declared_ones():
    import torch
    n = 6
    losses = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": 1.},
              {"kind": "wing_twcrps", "weight": 1.}]
    model = _r2_model(losses, {"tail_crps": "fixed", "wing_twcrps": "declared"})
    model.fit_decision_context(_r2_listed(n, "f"), _r2_listed(n, "c"))
    context = model._training_context(np.zeros((n, 1)))
    fixed, declared = model._view(context, "fixed"), model._view(context, "declared")
    assert fixed["lower"][0].tolist() == [-2.5, .5] and fixed["upper"][0].tolist() == [-.5, 2.5]
    assert declared["lower"][0].tolist() == [-1.2, .4] and declared["upper"][0].tolist() == [-.3, 1.7]
    parts = _r2_parts(n)
    got = model._objective_loss(*parts, torch.arange(n), context).item()

    def objective(term, records):
        plain = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=[losses[0], term], device="cpu")
        plain.fit_decision_context(records, records)
        return plain._objective_loss(*parts, torch.arange(n), plain._training_context(np.zeros((n, 1)))).item()
    crps = predictive_cdf.MixtureLossSpec([losses[0]]).loss(*parts).item()
    tail_fixed = objective(losses[1], _r1_context(n, "f")) - crps
    tail_listed = objective(losses[1], _r2_listed(n, "f")) - crps
    wing_listed = objective(losses[2], _r2_listed(n, "f")) - crps
    wing_fixed = objective(losses[2], _r1_context(n, "f")) - crps
    assert got == pytest.approx(crps + tail_fixed + wing_listed, rel=1e-12)
    assert abs(tail_fixed - tail_listed) > 1e-3 and abs(wing_fixed - wing_listed) > 1e-4


def test_without_context_sources_the_context_and_settings_are_todays():
    model = predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=_LC, device="cpu")
    model.fit_decision_context(_r2_listed(3, "f"), _r2_listed(3, "c"))
    assert set(model._training_context(np.zeros((3, 1)))) == {"thresholds", "weights", "lower", "upper",
                                                              "density"}
    settings = model._checkpoint_settings()
    assert "context_sources" not in settings and "fixed_intervals" not in settings
    assert model.context_sources is None and model.fixed_intervals is None


@pytest.mark.parametrize("losses, sources", [
    (_LC, _LC_SOURCES),
    ([{"kind": "nll", "weight": 1.}, {"kind": "tail_crps", "weight": .5}], {"tail_crps": "fixed"}),
    ([{"kind": "nll", "weight": 1.}, {"kind": "wing_twcrps", "weight": .5}], {"wing_twcrps": "declared"}),
])
def test_the_zoo_losses_construct_and_train_under_their_sources(losses, sources):
    x, y = _r1_rows(heads=1)
    model = _r2_model(losses, sources, intervals=WINGS if "fixed" in sources.values() else None)
    model.fit_decision_context(_r2_listed(len(x), "f"), _r2_listed(len(x), "c"))
    model.fit(x, y, x, y)
    assert all(model.parameters_moved) and np.isfinite(model.losses).all()
    report = model.loss_report(x, y, _r2_listed(len(x), "r"))
    assert set(report["terms"]) == {t["kind"] for t in losses}
    assert all(t["mean"] is not None and t["n"] == len(x) for t in report["terms"].values())


def test_the_loss_report_reads_each_term_from_its_own_source():
    x, y = _r1_rows(heads=1)
    model = _r2_model(_LC, _LC_SOURCES)
    model.fit_decision_context(_r2_listed(len(x), "f"), _r2_listed(len(x), "c"))
    model.fit(x, y, x, y)
    report = model.loss_report(x, y, _r2_listed(len(x), "r"))
    curve = model.curve(x)
    tail = ChronologicalCDFStudy.scores(curve, y, 201, WINGS, 2001)[0]["tail_crps"]
    assert report["terms"]["tail_crps"]["mean"] == pytest.approx(tail.mean(), rel=1e-3)
    brier = predictive_cdf.DecisionRegionScores(_r2_listed(len(x), "r")).score(curve, y)
    assert report["terms"]["decision_brier"]["mean"] == pytest.approx(brier["decision_strike_brier"].mean(),
                                                                       rel=1e-9)


def test_context_sources_survive_a_checkpoint(tmp_path):
    x, y = _r1_rows(heads=1)
    model = _r2_model(_LC, _LC_SOURCES)
    model.fit_decision_context(_r2_listed(len(x), "f"), _r2_listed(len(x), "c"))
    model.fit(x, y, x, y)
    model.save_checkpoint(tmp_path/"fit")
    settings = json.loads((tmp_path/"fit/state.json").read_text())["settings"]
    assert settings["context_sources"] == _LC_SOURCES and settings["fixed_intervals"] == WINGS
    restored = predictive_cdf.TorchCDF.load_checkpoint(tmp_path/"fit")
    assert restored.context_sources == _LC_SOURCES and restored.fixed_intervals == WINGS
    np.testing.assert_array_equal(model.curve(x).cdf([-.5, .5]), restored.curve(x).cdf([-.5, .5]))
    assert model._research_state()["context_sources"] == _LC_SOURCES


@pytest.mark.parametrize("sources, intervals", [
    ({"tail_crps": "fixed", "decision_brier": "listed"}, WINGS),       # unknown source
    ({"tail_crps": "fixed"}, WINGS),                                   # a local term not routed
    ({"tail_crps": "fixed", "decision_brier": "declared", "crps": "fixed"}, WINGS),   # a global term routed
    (_LC_SOURCES, None),                                               # fixed without its intervals
    ({"tail_crps": "declared", "decision_brier": "declared"}, WINGS),  # intervals nothing reads
    (_LC_SOURCES, [[-1., 1.]]),                                        # a wing straddling zero
    (_LC_SOURCES, []),
    (["tail_crps"], WINGS),
])
def test_invalid_context_sources_refuse(sources, intervals):
    with pytest.raises(ValueError, match="context_sources|fixed_intervals"):
        _r2_model(_LC, sources, intervals=intervals)


_LB = [{"kind": "crps", "weight": 1.}, {"kind": "tail_crps", "weight": .5}, {"kind": "wing_twcrps", "weight": .5}]
_LE = [{"kind": "nll", "weight": 1.}, {"kind": "wing_twcrps", "weight": .5}]


@pytest.mark.parametrize("losses, sources, intervals", [
    (_LC, {"tail_crps": "declared", "decision_brier": "declared"}, None),    # the original defect: tail on the listed
    (_LC, {"tail_crps": "declared", "decision_brier": "declared"}, WINGS),
    (_LC, {"tail_crps": "fixed", "decision_brier": "fixed"}, WINGS),
    (_LB, {"tail_crps": "fixed", "wing_twcrps": "fixed"}, WINGS),
    (_LB, {"tail_crps": "declared", "wing_twcrps": "declared"}, None),
    (_LE, {"wing_twcrps": "fixed"}, WINGS),
])
def test_a_routing_that_contradicts_the_terms_contract_refuses_at_construction(losses, sources, intervals):
    with pytest.raises(ValueError, match="context_sources routes .* reads"):
        _r2_model(losses, sources, intervals=intervals)


@pytest.mark.parametrize("kind, allowed", [("tail_crps", ("fixed",)), ("wing_twcrps", ("declared",)),
                                           ("decision_brier", ("declared",)), ("decision_log", ("declared",)),
                                           ("nll", ()), ("crps", ())])
def test_each_loss_term_declares_the_context_sources_it_may_read(kind, allowed):
    assert predictive_cdf.TorchCDF.loss_sources(kind) == allowed


@pytest.mark.parametrize("losses, sources", [
    (_LB, {"tail_crps": "fixed", "wing_twcrps": "declared"}),
    (_LC, _LC_SOURCES),
    (_LE, {"wing_twcrps": "declared"}),
])
def test_the_legal_routings_still_construct_and_step(losses, sources):
    import torch
    n = 6
    model = _r2_model(losses, sources, intervals=WINGS if "fixed" in sources.values() else None)
    model.fit_decision_context(_r2_listed(n, "f"), _r2_listed(n, "c"))
    got = model._objective_loss(*_r2_parts(n), torch.arange(n), model._training_context(np.zeros((n, 1))))
    assert torch.isfinite(got)


def _r7_records(n, prefix, empty=(), thresholds_only=()):
    """Listed contexts: full rows, empty records, and rows with strikes but no wing interval."""
    records = _r2_listed(n, prefix)
    for i in empty:
        records[i] = {**records[i], "thresholds": [], "weights": [], "intervals": []}
    for i in thresholds_only:
        records[i] = {**records[i], "intervals": []}
    return records


def _r7_arrays(records):
    scorer = predictive_cdf.DecisionRegionScores(records)
    (thresholds, weights, _), (lower, upper, density, _) = scorer.arrays(), scorer.segment_arrays()
    return ({"thresholds": thresholds, "weights": weights}, {"lower": lower, "upper": upper, "density": density})


def _r7_term_mean(term, parts, arrays, rows):
    import torch
    y, logw, mu, sigma = parts
    context = {k: torch.as_tensor(v) for k, v in arrays.items()}
    values, eligible = term.values(y, logw, mu, sigma, context)
    keep = eligible & torch.as_tensor(np.isin(np.arange(len(y)), rows))
    return values[keep].mean().item(), int(keep.sum())


def test_a_thresholds_only_row_is_ineligible_for_the_wing_term_exactly_like_an_empty_record():
    import torch
    n, empty, only = 8, {1, 4}, {2, 6}
    model = _r2_model(_LB, {"tail_crps": "fixed", "wing_twcrps": "declared"})
    model.fit_decision_context(_r7_records(n, "f", empty, only), _r7_records(n, "c", empty, only))
    parts, index = _r2_parts(n), torch.arange(n)
    got = model._objective_loss(*parts, index, model._training_context(np.zeros((n, 1)))).item()
    # the same fit with those rows as empty records: the wing term must not notice the difference
    twin = _r2_model(_LB, {"tail_crps": "fixed", "wing_twcrps": "declared"})
    twin.fit_decision_context(_r7_records(n, "f", empty | only), _r7_records(n, "c", empty | only))
    assert got == twin._objective_loss(*parts, index, twin._training_context(np.zeros((n, 1)))).item()
    # and the term is the mean over the full rows alone
    full = sorted(set(range(n)) - empty - only)
    _, wings = _r7_arrays(_r7_records(n, "f", empty, only))
    fixed = _r7_arrays(predictive_cdf.DecisionRegionScores.fixed_wing_records([(str(i),) for i in range(n)], WINGS))
    wing, counted = _r7_term_mean(predictive_cdf._CDFWingTwCRPS(model.family), parts, wings, full)
    assert counted == len(full) and counted == int(model._terms[2].eligible(
        {k: torch.as_tensor(v) for k, v in wings.items()}).sum())
    tail, _ = _r7_term_mean(predictive_cdf._CDFTailCRPS(model.family), parts, fixed[1], range(n))
    crps = predictive_cdf.MixtureLossSpec([_LB[0]]).loss(*parts).item()
    assert got == pytest.approx(crps + .5*tail + .5*wing, rel=1e-10)


def test_a_thresholds_only_row_still_counts_for_decision_brier():
    import torch
    n, empty, only = 8, {1, 4}, {2, 6}
    model = _r2_model(_LC, _LC_SOURCES)
    model.fit_decision_context(_r7_records(n, "f", empty, only), _r7_records(n, "c", empty, only))
    parts = _r2_parts(n)
    got = model._objective_loss(*parts, torch.arange(n), model._training_context(np.zeros((n, 1)))).item()
    records = _r7_records(n, "f", empty, only)
    brier_arrays, _ = _r7_arrays(records)
    fixed = _r7_arrays(predictive_cdf.DecisionRegionScores.fixed_wing_records([(str(i),) for i in range(n)], WINGS))
    with_strikes = sorted(set(range(n)) - empty)  # full and thresholds-only rows
    brier, counted = _r7_term_mean(predictive_cdf._CDFDecisionBrier(model.family), parts, brier_arrays, with_strikes)
    assert counted == len(with_strikes) == 6
    tail, _ = _r7_term_mean(predictive_cdf._CDFTailCRPS(model.family), parts, fixed[1], range(n))
    crps = predictive_cdf.MixtureLossSpec([_LC[0]]).loss(*parts).item()
    # the population scale 6/8 is a float32 tensor in the objective, so agree to its precision
    assert got == pytest.approx(crps + .5*tail + .5*brier, rel=1e-7)


def test_a_set_with_no_wing_eligible_row_still_refuses_for_the_wing_term_only():
    n = 4
    only = _r7_records(n, "f", thresholds_only=range(n))
    wing = _r2_model(_LE, {"wing_twcrps": "declared"}, intervals=None)
    wing.fit_decision_context(only, only)
    with pytest.raises(ValueError, match="no eligible training rows for wing_twcrps"):
        wing._training_context(np.zeros((n, 1)))
    brier = _r2_model([{"kind": "nll", "weight": 1.}, {"kind": "decision_brier", "weight": .5}],
                      {"decision_brier": "declared"}, intervals=None)
    brier.fit_decision_context(only, only)
    brier._training_context(np.zeros((n, 1)))


def test_the_study_reports_the_wing_metric_of_a_thresholds_only_row_as_nan_like_an_empty_record():
    records = _r7_records(3, "r", empty={1}, thresholds_only={2})
    scorer = predictive_cdf.DecisionRegionScores(records)
    curve = MixtureCurve([[1.]]*3, [[0.]]*3, [[1.]]*3)
    out = scorer.wing_score(curve, [0., 0., 0.])
    assert np.isfinite(out["decision_wing_twcrps"][0]) and np.isnan(out["decision_wing_twcrps"][1:]).all()
    assert scorer.score(curve, [0., 0., 0.])["decision_strike_count"].tolist() == [4, 0, 4]


def test_fixed_intervals_without_context_sources_refuse():
    with pytest.raises(ValueError, match="fixed_intervals"):
        predictive_cdf.TorchCDF(encoder={"kind": "mlp"}, losses=_LC, device="cpu", fixed_intervals=WINGS)


def test_a_declared_context_column_of_json_text_is_parsed_and_identity_bound():
    records = [{"identity": ["A", d], "thresholds": [-1.2, -.3, .4, 1.7], "weights": [.25]*4,
                "intervals": _R2_LISTED} for d in ("d1", "d2")]
    frame = _context_frame(ctx=[json.dumps(r) for r in records])
    rows = _context_study(decision_context="ctx")._decision_context_rows(frame)
    assert rows == records
    predictive_cdf.DecisionRegionScores(rows).segment_arrays()
    swapped = _context_frame(ctx=[json.dumps(r) for r in records[::-1]])
    with pytest.raises(ValueError, match="identity mismatch"):
        _context_study(decision_context="ctx")._decision_context_rows(swapped)


@pytest.mark.parametrize("kind", ["mlp", "gru", "lstm", "cnn", "external"])
def test_mixture_prediction_bounds_scaling_and_forward_batches(kind, monkeypatch):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    model = _speed_fit(kind, epochs=1)
    x = np.random.default_rng(91).normal(size=(23, 4))
    # Independent unbatched forward is the existing inference arithmetic.
    with torch.no_grad():
        xx = torch.tensor(model._scaled_features(x), dtype=torch.float32)
        hh = torch.tensor(model._heads(x), dtype=torch.long)
        parts = [model._forward(net, xx, hh) for net in model.models]
        expected = [np.concatenate([part[j].exp().numpy()/len(parts) if j == 0 else
                                    part[j].numpy() for part in parts], axis=1)
                    for j in range(3)]
    forward, scaled = model._forward, model._scaled_features
    seen = []
    def bounded_forward(net, xx, hh):
        seen.append(len(xx))
        assert len(xx) <= model.batch_size
        return forward(net, xx, hh)
    def bounded_scale(rows):
        assert len(rows) <= model.batch_size
        return scaled(rows)
    monkeypatch.setattr(model, "_forward", bounded_forward)
    monkeypatch.setattr(model, "_scaled_features", bounded_scale)
    result = model.curve(x)
    for name, values in zip(("weights", "means", "scales"), expected):
        np.testing.assert_allclose(getattr(result, name), values, rtol=1e-6, atol=1e-7)
    assert sum(seen) == len(x)*len(model.models)


def test_cuda_prediction_reuses_allocator_and_bounds_device_rows(monkeypatch):
    torch = _cuda_or_skip(monkeypatch)
    model = _speed_fit("mlp", device="cuda", epochs=1, seeds=[7])
    forward = model._forward
    sizes = []
    def checked(net, xx, hh):
        sizes.append(len(xx))
        assert xx.is_cuda and len(xx) <= model.batch_size
        return forward(net, xx, hh)
    monkeypatch.setattr(model, "_forward", checked)
    monkeypatch.setattr(torch.cuda, "empty_cache",
                        lambda: pytest.fail("prediction flushed the reusable CUDA allocator"))
    x = np.random.default_rng(3).normal(size=(23, 4))
    first, second = model.curve(x), model.curve(x)
    np.testing.assert_array_equal(first.weights, second.weights)
    assert max(sizes) == model.batch_size


@pytest.mark.parametrize("device, activation, multiplier, threshold", [
    ("cpu", "silu", 100, 7.728447914123535),
    ("cuda", "relu", 30, -8.910822868347168),
])
@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("check", ["components", "probabilities"])
def test_mixture_prediction_matches_full_forward_on_scaled_inputs(device, activation, multiplier, threshold,
                                                                   restored, check, tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    if device == "cuda":
        _cuda_or_skip(monkeypatch)
    torch.set_num_threads(1)
    model = _speed_fit("mlp", device=device, epochs=1, activation=activation, hidden=[64, 64])
    if restored:
        model.save_checkpoint(tmp_path/"fit")
        model = predictive_cdf.TorchCDF.load_checkpoint(tmp_path/"fit")
    x = multiplier*np.random.default_rng(9).normal(size=(101, 4))
    with torch.no_grad():
        xx = torch.tensor(model._scaled_features(x), dtype=torch.float32, device=model.device)
        hh = torch.tensor(model._heads(x), dtype=torch.long, device=model.device)
        parts = [model._forward(net, xx, hh) for net in model.models]
        expected = [np.concatenate([part[j].exp().cpu().numpy()/len(parts) if j == 0 else
                                    part[j].cpu().numpy() for part in parts], axis=1)
                    for j in range(3)]
    oracle = model._curve(*expected)
    actual = model.curve(x)
    if check == "components":
        for name in ("weights", "means", "scales"):
            np.testing.assert_allclose(getattr(actual, name), getattr(oracle, name), rtol=1e-6, atol=1e-7)
    else:
        np.testing.assert_allclose(actual.cdf(threshold), oracle.cdf(threshold), rtol=1e-6, atol=1e-7)



def test_mixture_prediction_scalar_input_preserves_head_validation():
    model = _speed_model("mlp", epochs=1, head_features=[0, 1], feature_indices=[2, 3])
    with pytest.raises(ValueError, match="head feature positions outside input"):
        model.curve(np.array(1.0))
