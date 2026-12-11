"""Proper scores and PIT tests for sample-set forecasts (ADR-0168)."""

import math
import random
from types import SimpleNamespace

import pytest

from dskit.pipeline.conformance import NodeProbe, conformance_suite
from dskit.pipeline.distribution_scores import (
    BerkowitzTest,
    Crps,
    PitCalibration,
    SampleDistribution,
    ScoreDistributions,
    ThresholdBrier,
    ThresholdWeightedCrps,
    forecast_pair,
)
from dskit.pipeline.node import ConfigError, JsonArtifact

INF = float("inf")


def _brute_crps(samples, y, lo, hi, steps=200_000):
    dist = SampleDistribution(samples)
    width = (hi - lo) / steps
    return sum(
        (dist.cdf(lo + (k + 0.5) * width) - (1.0 if y <= lo + (k + 0.5) * width else 0.0)) ** 2
        for k in range(steps)
    ) * width


def test_sample_distribution_cdf_quantile_pit():
    dist = SampleDistribution([2.0, 0.0, 1.0])
    assert dist.cdf(-1) == 0 and dist.cdf(1.0) == pytest.approx(2 / 3) and dist.cdf(5) == 1
    assert dist.quantile(0.0) == 0.0 and dist.quantile(0.5) == 1.0 and dist.quantile(1.0) == 2.0
    assert 0 < dist.pit(-10) < dist.pit(10) < 1


@pytest.mark.parametrize("bad", [[], [float("nan")], [1.0, True], "abc", None])
def test_sample_distribution_refuses_bad_draws(bad):
    with pytest.raises(ValueError):
        SampleDistribution(bad)


def test_crps_closed_form_matches_exact_whole_line_integral():
    rng = random.Random(3)
    for _ in range(20):
        xs = [rng.gauss(0, 1) for _ in range(rng.randint(1, 30))]
        y = rng.gauss(0, 1.5)
        exact = ThresholdWeightedCrps([[-INF, INF]]).score(SampleDistribution(xs), y)
        assert Crps().score(SampleDistribution(xs), y) == pytest.approx(exact, abs=1e-12)


def test_twcrps_exact_integration_matches_brute_force_and_is_additive():
    xs, y = [-1.2, -0.3, 0.1, 0.8, 1.9], 0.4
    dist = SampleDistribution(xs)
    left = ThresholdWeightedCrps([[-2.5, -0.5]]).score(dist, y)
    right = ThresholdWeightedCrps([[0.5, 2.5]]).score(dist, y)
    both = ThresholdWeightedCrps([[0.5, 2.5], [-2.5, -0.5]]).score(dist, y)
    assert left == pytest.approx(_brute_crps(xs, y, -2.5, -0.5), abs=1e-5)
    assert right == pytest.approx(_brute_crps(xs, y, 0.5, 2.5), abs=1e-5)
    assert both == pytest.approx(left + right)
    assert both <= Crps().score(dist, y)


def _twcrps_by_bisect(rule, dist, y):
    """The pre-counter form of the score, restated as an independent reference."""
    points = sorted(set(dist.samples) | {float(y)})
    total = 0.0
    for left, right in zip(points, points[1:]):
        gap = (dist.cdf(left) - (1.0 if y <= left else 0.0)) ** 2
        if gap:
            total += gap * sum(
                max(0.0, min(right, hi) - max(left, lo)) for lo, hi in rule.intervals
            )
    return total


def test_twcrps_counter_walk_is_bit_identical_to_bisecting_including_nan():
    rng = random.Random(11)
    rules = [ThresholdWeightedCrps([[-2.5, -0.5], [0.5, 2.5]]),
             ThresholdWeightedCrps([[-INF, -1.0], [1.0, INF]]),
             ThresholdWeightedCrps([[-INF, INF]])]
    for _ in range(400):
        xs = [rng.choice([rng.gauss(0, 1.5), float(rng.randint(-2, 2)), -0.0])
              for _ in range(rng.choice([1, 2, 7, 40]))]
        dist = SampleDistribution(xs)
        y = rng.choice([rng.gauss(0, 2), xs[0], math.nan, INF, -INF, 0, -0.0])
        for rule in rules:
            got, want = rule.score(dist, y), _twcrps_by_bisect(rule, dist, y)
            assert got == want or (got != got and want != want), (xs, y)


def test_twcrps_walk_and_counter_paths_give_the_same_bits():
    # A float outcome on built draws and intervals may take the jump walk;
    # a float-subclass outcome, or a declaration reassigned as lists, keeps
    # the counter walk. One integral, so one result, bit for bit.
    class Outcome(float):
        pass

    rng = random.Random(29)
    for intervals in ([[-2.5, -0.5], [0.5, 2.5]], [[-INF, -1.0], [1.0, INF]],
                      [[-3.0, -2.0], [-1.5, -0.5], [0.5, 1.5], [2.0, 3.0]],
                      [[-1.0, 0.0], [0.0, 1.0]]):
        walk_rule = ThresholdWeightedCrps(intervals)
        counter_rule = ThresholdWeightedCrps(intervals)
        counter_rule.intervals = [list(pair) for pair in counter_rule.intervals]
        for _ in range(100):
            xs = [rng.choice([rng.gauss(0, 1.5), rng.randint(-6, 6) * 0.5, -0.0])
                  for _ in range(rng.choice([1, 3, 12, 60]))]
            dist = SampleDistribution(xs)
            y = rng.choice([rng.gauss(0, 2), xs[0], 0.5, -2.5, INF, -INF, -0.0])
            want = walk_rule.score(dist, y)
            for got in (walk_rule.score(dist, Outcome(y)), counter_rule.score(dist, y)):
                assert type(got) is float and got.hex() == want.hex(), (xs, y)


def test_twcrps_ignores_errors_outside_the_region():
    dist = SampleDistribution([0.0])
    assert ThresholdWeightedCrps([[1.0, 2.0]]).score(dist, 0.5) == 0.0


@pytest.mark.parametrize("bad", [[], [[1, 0]], [[0, 2], [1, 3]], [[0, float("nan")]], "x"])
def test_twcrps_refuses_bad_intervals(bad):
    with pytest.raises(ValueError):
        ThresholdWeightedCrps(bad)


def test_threshold_brier_is_the_crps_integrand_at_points():
    dist = SampleDistribution([0.0, 2.0])
    rule = ThresholdBrier([-1.0, 1.0])
    assert rule.per_threshold(dist, 0.5) == [0.0, 0.25]
    assert rule.score(dist, 0.5) == pytest.approx(0.125)
    with pytest.raises(ValueError):
        ThresholdBrier([])


def test_scores_are_proper_the_true_distribution_wins_on_average():
    rng = random.Random(7)
    truth = [rng.gauss(0, 1) for _ in range(400)]
    right = SampleDistribution([rng.gauss(0, 1) for _ in range(400)])
    wide = SampleDistribution([rng.gauss(0, 2) for _ in range(400)])
    for rule in (Crps(), ThresholdWeightedCrps([[-2.5, -0.5], [0.5, 2.5]]),
                 ThresholdBrier([-1.5, -0.5, 0.5, 1.5])):
        good = sum(rule.score(right, y) for y in truth)
        bad = sum(rule.score(wide, y) for y in truth)
        assert good < bad, rule.name


def test_pit_ks_accepts_uniform_and_rejects_biased():
    rng = random.Random(11)
    uniform = [rng.random() for _ in range(500)]
    result = PitCalibration(10).evaluate(uniform)
    assert result["pvalue"] > 0.01 and sum(result["histogram"]) == 500
    assert PitCalibration(10).evaluate([u * 0.5 for u in uniform])["pvalue"] < 1e-6
    assert PitCalibration(5).evaluate([])["pvalue"] is None
    with pytest.raises(ValueError):
        PitCalibration(1)


def test_berkowitz_accepts_calibrated_and_rejects_overdispersed_and_dependent():
    rng = random.Random(5)
    good = [rng.random() for _ in range(600)]
    assert BerkowitzTest().evaluate(good)["pvalue"] > 0.01
    squeezed = [0.5 + (u - 0.5) * 0.3 for u in good]
    assert BerkowitzTest().evaluate(squeezed)["pvalue"] < 1e-6
    from statistics import NormalDist
    z, dependent = 0.0, []
    for _ in range(600):
        z = 0.8 * z + 0.6 * rng.gauss(0, 1)
        dependent.append(NormalDist().cdf(z))
    result = BerkowitzTest().evaluate(dependent)
    assert result["pvalue"] < 1e-6 and result["rho"] == pytest.approx(0.8, abs=0.1)
    assert BerkowitzTest().evaluate([0.5, 0.2])["pvalue"] is None


def test_ks_statistic_and_small_lambda_pvalue_are_exact():
    assert PitCalibration(2).evaluate([0.1, 0.2, 0.9])["statistic"] == pytest.approx(0.2 + 0.8 / 3)
    # D- dominated: the two-sided statistic must see PITs piled high too
    assert PitCalibration(2).evaluate([0.1, 0.8, 0.9])["statistic"] == pytest.approx(0.8 - 1 / 3)
    rng = random.Random(4)
    high = [0.5 + rng.random() * 0.5 for _ in range(500)]
    assert PitCalibration(10).evaluate(high)["pvalue"] < 1e-6
    grid = [(i + 0.5) / 400 for i in range(400)]
    assert PitCalibration(10).evaluate(grid)["pvalue"] == pytest.approx(1.0, abs=1e-6)
    # Kolmogorov Q(lambda): each series branch against a tabulated value
    m = 100
    per_lambda = 1.0 / (math.sqrt(m) + 0.12 + 0.11 / math.sqrt(m))
    assert PitCalibration._pvalue(1.0 * per_lambda, m) == pytest.approx(0.26999967, abs=1e-7)
    assert PitCalibration._pvalue(1.5 * per_lambda, m) == pytest.approx(0.02221796, abs=1e-7)
    assert PitCalibration._pvalue(0.3 * per_lambda, m) == pytest.approx(0.99999069, abs=1e-7)


def test_berkowitz_statistic_matches_an_independent_likelihood_ratio():
    from statistics import NormalDist
    pits = [0.2, 0.7, 0.4, 0.9, 0.1, 0.55, 0.35, 0.65]  # first/last not mirrored
    z = [NormalDist().inv_cdf(u) for u in pits]
    x, y = z[:-1], z[1:]
    n = len(y)
    mx, my = sum(x) / n, sum(y) / n
    rho = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sum((a - mx) ** 2 for a in x)
    c = my - rho * mx
    var = sum((b - c - rho * a) ** 2 for a, b in zip(x, y)) / n
    l1 = sum(math.log(NormalDist(c + rho * a, math.sqrt(var)).pdf(b)) for a, b in zip(x, y))
    l0 = sum(math.log(NormalDist().pdf(b)) for b in y)
    assert BerkowitzTest().evaluate(pits)["statistic"] == pytest.approx(2 * (l1 - l0))


def test_forecast_pair_owns_the_scorable_row_rule():
    assert forecast_pair({"samples": [0.0], "outcome": 1}, "samples", "outcome")[0] is None
    assert forecast_pair({"samples": [0.0], "outcome": float("nan")}, "samples", "outcome")[0] \
        == "no_outcome"
    assert forecast_pair({"samples": None, "outcome": 0.5}, "samples", "outcome")[0] \
        == "no_forecast"
    with pytest.raises(ValueError):
        forecast_pair({"samples": [float("nan")], "outcome": 0.5}, "samples", "outcome")


def test_brier_counts_a_tie_as_the_event():
    assert ThresholdBrier([1.0]).score(SampleDistribution([1.0]), 1.0) == 0.0
    assert ThresholdBrier([1.0]).per_threshold(SampleDistribution([1.0]), 1.0) == [0.0]


def test_berkowitz_chi2_tail_matches_known_quantile():
    assert BerkowitzTest._chi2_sf3(7.814727903) == pytest.approx(0.05, abs=1e-6)
    assert BerkowitzTest._chi2_sf3(0.0) == 1.0


def _rows():
    rng = random.Random(2)
    rows = []
    for i in range(60):
        rows.append({"asof_ms": i, "group": f"g{i}", "outcome": rng.gauss(0, 1),
                     "samples": [rng.gauss(0, 1) for _ in range(50)]})
    rows.append({"asof_ms": 99, "group": "late", "outcome": None, "samples": [0.0]})
    return rows


class _HalfSplit:
    def split_of(self, frame):
        return "train" if frame.asof_ms < 30 else "val"


PARAMS = {"split": "val", "weight_intervals": [[-2.5, -0.5], [0.5, 2.5]],
          "thresholds": [-1.0, 1.0]}


def test_score_node_reads_only_its_split_and_counts_skips():
    node = ScoreDistributions("score", dict(PARAMS))
    out = node.run(SimpleNamespace(splits=_HalfSplit()), {"forecasts": _rows()})
    metrics = out["metrics"]
    assert metrics["n"] == 30 and metrics["n_skipped_other_split"] == 30
    assert metrics["n_skipped_no_outcome"] == 1
    assert 0 < metrics["twcrps"] < metrics["crps"]
    assert math.isfinite(metrics["berkowitz_pvalue"]) and metrics["pit_ks_pvalue"] > 0
    assert isinstance(out["report"], JsonArtifact)
    assert set(out["report"].value["brier_by_threshold"]) == {"-1.0", "1.0"}


def test_score_node_brier_mean_is_the_rule_score_mean_exactly():
    node = ScoreDistributions("score", dict(PARAMS))
    out = node.run(SimpleNamespace(splits=_HalfSplit()), {"forecasts": _rows()})
    pairs, _ = node._scored_rows(SimpleNamespace(splits=_HalfSplit()), _rows())
    rule = ThresholdBrier(PARAMS["thresholds"])
    assert out["metrics"]["brier"] == sum(rule.score(d, y) for d, y in pairs) / len(pairs)


def test_score_node_refuses_a_run_with_no_splits():
    with pytest.raises(ValueError, match="no splits"):
        ScoreDistributions("score", dict(PARAMS)).run(
            SimpleNamespace(splits=None), {"forecasts": _rows()})


def test_score_node_refuses_too_few_rows_and_bad_params():
    node = ScoreDistributions("score", dict(PARAMS, min_rows=31))
    with pytest.raises(ValueError, match="min_rows"):
        node.run(SimpleNamespace(splits=_HalfSplit()), {"forecasts": _rows()})
    for bad in ({"split": "nope"}, {"weight_intervals": [[1, 0]]}, {"typo": 1},
                {"thresholds": []}, {"pit_bins": 1}, {"samples_field": ""}):
        with pytest.raises(ConfigError):
            ScoreDistributions("score", dict(PARAMS, **bad))
    assert ScoreDistributions("s", dict(PARAMS)).validate_inputs({"forecasts": 3})


def _conformance_probes(tmp_path):
    return {"distribution-score": NodeProbe(
        params=dict(PARAMS), required=("split", "weight_intervals"),
        inputs={"forecasts": _rows()}, stream_ports=("forecasts",), runnable=True,
        ctx=SimpleNamespace(splits=_HalfSplit()),
    )}


TestScoreDistributionsConformance = conformance_suite(
    registry=(("distribution-score", ScoreDistributions),),
    module="dskit.pipeline.distribution_scores",
    probes=_conformance_probes,
    expected_roles={"distribution-score": "score"},
    name="TestScoreDistributionsConformance",
)


def test_randomized_pit_spreads_y_uniformly_over_its_tie_block_among_n_plus_one():
    dist = SampleDistribution([0.0, 1.0, 1.0, 2.0])
    # y = 1: one draw below and two equal, so its block among the five values spans (1, 4)/5
    assert dist.randomized_pit(1.0, 0.5) == pytest.approx((1 + 0.5 * 3) / 5)
    assert dist.randomized_pit(1.5, 0.25) == pytest.approx((3 + 0.25) / 5)
    assert dist.randomized_pit(-1.0, 0.01) == pytest.approx(0.01 / 5)
    for bad in (0.0, 1.0, -0.1, float("nan"), True, "0.5"):
        with pytest.raises(ValueError, match="v"):
            dist.randomized_pit(1.0, bad)


def test_randomized_pit_of_a_discrete_outcome_is_uniform_when_the_draws_share_its_law():
    rng = random.Random(11)
    def poisson(lam=3.0):
        k, p, target = 0, 1.0, math.exp(-lam)
        while True:
            p *= rng.random()
            if p <= target:
                return k
            k += 1
    pits, plain = [], []
    for _ in range(300):
        dist = SampleDistribution([poisson() for _ in range(400)])
        y = poisson()
        pits.append(dist.randomized_pit(y, 1.0 - rng.random()))
        plain.append(dist.pit(y))
    assert PitCalibration(10).evaluate(pits)["pvalue"] > 0.01
    assert BerkowitzTest().evaluate(pits)["pvalue"] > 0.01
    assert PitCalibration(10).evaluate(plain)["pvalue"] < 0.01   # the tie-block top is biased on atoms
