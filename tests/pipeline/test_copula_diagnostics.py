"""ADR-0332 section 9 (unit U6b): the centring check, the co-exceedance report and the breadth score.

The cases of the shared fixture sign_test_selection.json are checked in
tests/pipeline_libs/test_chain_parity.py beside the Julia kernel's other fixtures; this
file holds the hand cases.
"""

import pytest

from dskit.pipeline.copula_diagnostics import BreadthScore, CoExceedanceReport, PitCentringCheck


def test_the_sign_test_by_hand():
    assert PitCentringCheck.p_value(2, 8) == pytest.approx(0.2890625, abs=1e-12)
    assert PitCentringCheck.p_value(0, 8) == pytest.approx(0.0078125, abs=1e-12)
    assert PitCentringCheck.p_value(0, 0) == 1.0
    assert PitCentringCheck.p_value(4, 8) == 1.0
    with pytest.raises(ValueError):
        PitCentringCheck.p_value(9, 8)


def _ragged():
    return [(9, 0.9), (2, 0.6), (20, 0.9), (5, 0.9), (12, 0.9), (3, 0.9), (8, 0.5)]


def test_the_sample_keeps_every_hmax_th_origin_from_the_first():
    kept = PitCentringCheck.sample(_ragged(), 3)
    assert [origin for origin, _ in kept] == [2, 8]
    assert PitCentringCheck.upper_count(kept) == 1
    assert PitCentringCheck.check(_ragged(), 3) == {"n": 2, "k": 1, "p": 1.0}


def test_the_order_of_the_rows_does_not_matter():
    rows = _ragged()
    assert PitCentringCheck.sample(list(reversed(rows)), 3) == PitCentringCheck.sample(rows, 3)


def test_hmax_zero_keeps_nothing_and_gives_p_one():
    assert PitCentringCheck.check(_ragged(), 0) == {"n": 0, "k": 0, "p": 1.0}


def test_a_repeated_origin_refuses():
    with pytest.raises(ValueError, match="origin 9"):
        PitCentringCheck.sample(_ragged() + [(9, 0.1)], 3)
    with pytest.raises(ValueError, match="hmax"):
        PitCentringCheck.sample(_ragged(), -1)


def test_a_tie_at_one_half_counts_on_the_lower_side():
    assert PitCentringCheck.upper_count([(1, 0.5), (2, 0.50001), (3, 0.4)]) == 1


def test_benjamini_hochberg_across_cells():
    kept = PitCentringCheck.benjamini_hochberg({"A:1": 0.0078, "A:2": 0.2891, "B:1": 0.5}, 0.05)
    assert kept == {"A:1": True, "A:2": False, "B:1": False}


def test_the_co_exceedance_report_reads_the_pair_rows_only():
    fits = [{"fold": 1, "candidate": "gauss", "exceedance": [
        {"pair": [1, 2], "level": 0.1, "terms": 40, "observed_low": 0.05, "observed_high": 0.02,
         "simulated_low": 0.03, "simulated_high": 0.03}]}]
    rows = CoExceedanceReport().report(fits)
    assert rows == [{"fold": 1, "candidate": "gauss", "pair": [1, 2], "level": 0.1, "terms": 40,
                     "low_excess": pytest.approx(0.02), "high_excess": pytest.approx(-0.01)}]
    blank = [{"fold": 1, "candidate": "gauss", "exceedance": [
        {"pair": [1, 2], "level": 0.1, "terms": 0, "observed_low": None, "observed_high": None,
         "simulated_low": 0.03, "simulated_high": 0.03}]}]
    assert CoExceedanceReport().report(blank)[0]["low_excess"] is None


def test_the_breadth_score_is_the_threshold_brier_of_the_simulated_share():
    score = BreadthScore([0.25, 0.5])
    # simulated shares (0, 0.5, 1): cdf at .25 is 1/3, at .5 is 2/3; outcome share 0.5
    assert score.score([0.0, 0.5, 1.0], 0.5) == pytest.approx(((1 / 3) ** 2 + (2 / 3 - 1) ** 2) / 2)
    assert BreadthScore.share([0.1, 0.6, 0.2, 0.9], 0.5) == 0.5
    with pytest.raises(ValueError):
        BreadthScore.share([], 0.5)
