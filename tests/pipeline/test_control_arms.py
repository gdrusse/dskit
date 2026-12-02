"""ControlArms (ADR-0337 item 3): matched control arms on the treatment's own entry dates."""

import json
import math

import pytest

from dskit.pipeline.base import ConfigError
from dskit.pipeline.control_arms import ControlArms
from dskit.pipeline.mean_interval import ClusterBootstrapInterval, MeanEvidence
from dskit.pipeline.stats import lower_tail_mean

FIELDS = {"date": "open_date", "close_date": "close_date", "pnl": "pnl_usd",
          "max_loss": "max_loss_usd", "capital": "capital_usd"}


def _entry(day, pnl, max_loss, capital, held=10):
    """One hand-built treatment entry opened on January ``day`` 2024 and held ``held`` days."""
    return {"open_date": f"2024-01-{day:02d}", "close_date": f"2024-01-{day + held:02d}",
            "pnl_usd": pnl, "max_loss_usd": max_loss, "capital_usd": capital}


def _hand():
    return [_entry(1, 100.0, 500.0, 500.0), _entry(2, -400.0, 1000.0, 1000.0),
            _entry(3, 50.0, 250.0, 250.0), _entry(4, -200.0, 500.0, 500.0)]


def _params(**over):
    return {"fields": FIELDS, "cash_rate": 0.0365, "fixed_max_loss": 1000.0, "cvar_alpha": 0.5,
            "block_sessions": 1, **over}


def _run(rows, **over):
    return ControlArms("arms", _params(**over)).run(None, {"trades": rows})


def test_every_arm_is_built_on_the_treatment_dates_with_hand_computed_pnl():
    out = _run(_hand())
    arms = out["arms"]
    assert [a["date"] for a in arms] == ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]
    # fixed: each entry resized to a 1000 maximum loss -> pnl * 1000 / max loss
    assert [a["fixed"] for a in arms] == pytest.approx([200.0, -400.0, 200.0, -400.0])
    # cash: capital * 3.65% * 10 / 365 = capital * 0.001
    assert [a["cash"] for a in arms] == pytest.approx([0.5, 1.0, 0.25, 0.5])
    # CVaR(0.5) of the treatment is (-400 - 200) / 2 = -300, of fixed -400: k = 0.75
    assert [a["cvar_matched"] for a in arms] == pytest.approx([150.0, -300.0, 150.0, -300.0])
    # capital: treatment reserves 2250, fixed 4 x 1000 = 4000: c = 0.5625
    assert [a["capital_matched"] for a in arms] == pytest.approx([112.5, -225.0, 112.5, -225.0])
    assert [a["treatment"] for a in arms] == [100.0, -400.0, 50.0, -200.0]


def test_cvar_matched_arm_equals_the_treatment_cvar_to_the_printed_cent():
    out = _run(_hand())
    summary = out["summary"]
    assert summary["scale"]["cvar_matched"] == pytest.approx(0.75)
    assert summary["cvar_usd"]["treatment"] == pytest.approx(-300.0)
    assert summary["cvar_usd"]["fixed"] == pytest.approx(-400.0)
    assert f"{summary['cvar_usd']['cvar_matched']:.2f}" == f"{summary['cvar_usd']['treatment']:.2f}"
    # restated independently from the arm itself
    matched = lower_tail_mean([a["cvar_matched"] for a in out["arms"]], 0.5)
    assert f"{matched:.2f}" == "-300.00"


def test_cvar_match_holds_to_the_cent_on_an_awkward_series():
    rows = [_entry(1 + i, pnl, ml, ml) for i, (pnl, ml) in enumerate(
        [(123.457, 333.3), (-987.654, 1111.1), (45.6789, 777.7), (-321.987, 654.3),
         (11.11, 99.9), (-77.7, 432.1), (250.05, 888.8), (-12.34, 56.7)])]
    out = _run(rows, cvar_alpha=0.7, fixed_max_loss=777.0)
    cvar = out["summary"]["cvar_usd"]
    assert f"{cvar['cvar_matched']:.2f}" == f"{cvar['treatment']:.2f}"


def test_capital_matched_arm_reserves_the_treatment_capital():
    summary = _run(_hand())["summary"]
    assert summary["capital_usd"] == pytest.approx(
        {"treatment": 2250.0, "fixed": 4000.0, "capital_matched": 2250.0})
    assert summary["scale"]["capital_matched"] == pytest.approx(0.5625)
    assert summary["scale"]["fixed"] == pytest.approx([2.0, 1.0, 4.0, 2.0])


def test_treatment_minus_each_arm_is_reported_with_totals():
    comparisons = _run(_hand())["summary"]["comparisons"]
    assert sorted(comparisons) == ["capital_matched", "cash", "cvar_matched", "fixed"]
    assert comparisons["fixed"]["total_difference_usd"] == pytest.approx(-50.0)
    assert comparisons["fixed"]["mean_difference_usd"] == pytest.approx(-12.5)
    assert comparisons["cash"]["total_difference_usd"] == pytest.approx(-452.25)
    assert comparisons["cvar_matched"]["total_difference_usd"] == pytest.approx(-150.0)
    assert comparisons["capital_matched"]["total_difference_usd"] == pytest.approx(-225.0)


def test_it_never_selects_a_winner():
    summary = _run(_hand())["summary"]
    text = json.dumps(summary)
    for word in ("winner", "best", "selected", "rank"):
        assert word not in text
    for comparison in summary["comparisons"].values():
        assert set(comparison) == {"total_difference_usd", "mean_difference_usd", "interval",
                                   "interval_refused"}


def test_too_few_session_blocks_states_the_refusal_instead_of_an_interval():
    fixed = _run(_hand())["summary"]["comparisons"]["fixed"]
    assert fixed["interval"] is None
    assert "independent units" in fixed["interval_refused"]


def _long(n=16):
    """``n`` entries on consecutive January days with a varied, deterministic P&L."""
    return [_entry(1 + i, 40.0 * math.sin(1.7 * i) - (300.0 if i % 5 == 0 else 0.0),
                   500.0 + 50.0 * (i % 3), 500.0 + 50.0 * (i % 3), held=3) for i in range(n)]


def test_session_blocks_are_the_resampling_unit_of_the_cluster_bootstrap():
    rows = _long()
    out = _run(rows, block_sessions=2, replicates=499, seed=11, level=0.9)
    fixed = out["summary"]["comparisons"]["fixed"]
    diffs = [a["treatment"] - a["fixed"] for a in out["arms"]]
    units = [f"block-{i // 2}" for i in range(16)]
    expected = ClusterBootstrapInterval(replicates=499, seed=11, label="fixed").interval(
        MeanEvidence(diffs, units=units), level=0.9)
    assert fixed["interval_refused"] is None
    assert fixed["interval"] == pytest.approx({
        "low": expected.low, "high": expected.high, "mean": expected.mean,
        "standard_error": expected.standard_error, "level": 0.9, "independent_units": 8})
    assert fixed["interval"]["low"] <= fixed["mean_difference_usd"] <= fixed["interval"]["high"]
    assert out["summary"]["n_sessions"] == 16 and out["summary"]["n_units"] == 8


def test_entries_sharing_a_session_share_a_unit():
    rows = _long(8) + [dict(r) for r in _long(8)]
    out = _run(rows, block_sessions=1)
    assert out["summary"]["n_entries"] == 16
    assert out["summary"]["n_sessions"] == 8 and out["summary"]["n_units"] == 8


def test_unrealized_entries_are_counted_and_left_out():
    rows = _hand() + [{**_entry(5, 0.0, 500.0, 500.0), "pnl_usd": None}]
    summary = _run(rows)["summary"]
    assert summary["n_entries"] == 4 and summary["n_unrealized"] == 1


@pytest.mark.parametrize("bad, code", [
    ({"max_loss_usd": 0.0}, "max_loss_not_positive"),
    ({"max_loss_usd": None}, "max_loss_not_positive"),
    ({"capital_usd": -1.0}, "capital_negative"),
    ({"pnl_usd": float("nan")}, "pnl_not_finite"),
    ({"pnl_usd": True}, "pnl_not_finite"),
    ({"open_date": "2024-13-01"}, "date_malformed"),
    ({"close_date": "2023-12-31"}, "date_malformed"),
])
def test_a_malformed_entry_refuses_by_code(bad, code):
    rows = _hand()
    rows[1] = {**rows[1], **bad}
    with pytest.raises(ValueError, match=f"^{code}"):
        _run(rows)


def test_a_tail_without_losses_cannot_be_matched_and_refuses():
    rows = [_entry(1 + i, 10.0 + i, 100.0, 100.0) for i in range(4)]
    with pytest.raises(ValueError, match="^cvar_unmatchable"):
        _run(rows)


def test_an_overflowing_scaled_arm_refuses_by_code():
    rows = [_entry(1 + i, -1e308 if i else 1e308, 1e-300, 1.0) for i in range(4)]
    with pytest.raises(ValueError, match="^pnl_not_finite"):
        _run(rows)


def test_no_realized_entry_refuses():
    with pytest.raises(ValueError, match="^no_entries"):
        _run([{**_entry(1, 0.0, 1.0, 1.0), "pnl_usd": None}])


@pytest.mark.parametrize("over", [
    {"typo": 1},
    {"cash_rate": float("inf")},
    {"cash_rate": "0.05"},
    {"fixed_max_loss": 0.0},
    {"cvar_alpha": 1.0},
    {"cvar_alpha": 0.0},
    {"block_sessions": 0},
    {"block_sessions": 1.5},
    {"replicates": 0},
    {"seed": "7"},
    {"level": 1.5},
    {"fields": {"date": "open_date"}},
    {"fields": {**FIELDS, "extra": "x"}},
    {"fields": {**FIELDS, "pnl": ""}},
    {"attempts": {"path": "a.jsonl"}},
    {"attempts": {"path": "", "family": "f"}},
    {"attempts": {"path": "a.jsonl", "family": "f", "x": 1}},
])
def test_bad_params_refuse_at_construction(over):
    with pytest.raises(ConfigError):
        ControlArms("arms", _params(**over))


@pytest.mark.parametrize("name", ["fields", "cash_rate", "fixed_max_loss", "cvar_alpha", "block_sessions"])
def test_every_required_param_is_required(name):
    params = _params()
    del params[name]
    with pytest.raises(ConfigError, match="missing"):
        ControlArms("arms", params)


def test_the_family_is_recorded_once_in_the_attempt_registry(tmp_path):
    path = tmp_path / "attempts.jsonl"
    attempts = {"path": str(path), "family": "implementation_survival"}
    first = _run(_hand(), attempts=attempts)["summary"]["attempt"]
    again = _run(_hand(), attempts=attempts)["summary"]["attempt"]
    assert first["family"] == "implementation_survival" and first["family_count"] == 1
    assert again == first
    row = json.loads(path.read_text().splitlines()[-1])
    assert row["key"]["family"] == "implementation_survival"
    assert row["key"]["arms"] == ["cash", "fixed", "cvar_matched", "capital_matched"]
    assert row["total_difference_usd"]["fixed"] == pytest.approx(-50.0)


def test_without_attempts_nothing_is_recorded():
    assert "attempt" not in _run(_hand())["summary"]


def test_a_treatment_that_reserved_no_capital_refuses_the_capital_matched_arm():
    rows = [{**r, "capital_usd": 0.0} for r in _hand()]
    with pytest.raises(ValueError, match="^capital_unmatchable"):
        _run(rows)


def test_a_matched_arm_off_the_treatment_cvar_at_the_cent_refuses(monkeypatch):
    import dskit.pipeline.control_arms as module
    real, calls = module.lower_tail_mean, []

    def drifting(values, alpha):
        calls.append(1)
        # calls 1-2 scale, 3-4 the treatment's and fixed CVaRs, 5 the matched arm's: nudge it a cent
        return real(values, alpha) + (0.02 if len(calls) == 5 else 0.0)

    monkeypatch.setattr(module, "lower_tail_mean", drifting)
    with pytest.raises(ValueError, match="^cvar_mismatch"):
        _run(_hand())


@pytest.mark.parametrize("bad", [None, [], "x", 3])
def test_validate_params_lists_a_problem_for_a_non_mapping_and_never_raises(bad):
    problems = ControlArms.validate_params(bad)
    assert len(problems) == 1 and "must be a mapping" in problems[0]
