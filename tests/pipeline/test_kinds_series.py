"""StampSeriesStats (ADR-0265 Amendment 5): a stamped value stream reduced to one series per group, then tested.

Every expectation is written out by hand or by a direct call to the statistics owner
(``newey_west_mean``, ``sharpe_ratio``, ``CalendarBlockBootstrap``, ``sample_quantile``), never read back
from the node. The node is wired by import path and is not a registered kind.
"""

import math
import random
from datetime import date, timedelta

import pytest

from dskit.pipeline.kinds_series import StampSeriesStats
from dskit.pipeline.node import DEFAULT_NODE_KINDS, ConfigError, NodeContext
from dskit.pipeline.stats import (
    CalendarBlockBootstrap,
    benjamini_hochberg,
    dm_lags,
    newey_west_mean,
    newey_west_ratio,
    sample_quantile,
    sharpe_ratio,
)

START = date(2020, 1, 6)


@pytest.fixture
def ctx(tmp_path):
    return NodeContext(name="series", asof="2025-12-31", run_dir=str(tmp_path))


def day(i):
    return (START + timedelta(days=i)).isoformat()


BASE = {"stamp_field": "d", "value_field": "v"}


def run(ctx, rows, **over):
    return StampSeriesStats("series", {**BASE, **over}).run(ctx, {"records": rows})


def series_rows(values, step=1):
    return [{"d": day(i * step), "v": v} for i, v in enumerate(values)]


VALUES = [0.02, -0.01, 0.03, 0.01, -0.02, 0.04, 0.0, 0.02, 0.01, -0.01, 0.03, 0.02]


def test_the_mean_and_the_hac_statistics_match_the_owner(ctx):
    out = run(ctx, series_rows(VALUES), lags=2)
    block = out["summary"]["groups"]["all"]
    hac = newey_west_mean(VALUES, lags=2)
    assert block["n_stamps"] == 12 and block["n_rows"] == 12
    assert block["mean"] == pytest.approx(sum(VALUES) / 12)
    assert (block["se"], block["t"], block["p_value"]) == pytest.approx((hac["se"], hac["t"], hac["p_value"]))
    assert block["lags"] == 2 and block["frac_pos"] == pytest.approx(8 / 12) and block["hac_withheld"] == ""


def test_the_default_band_is_the_dm_rule_over_h_steps(ctx):
    block = run(ctx, series_rows(VALUES), h_steps=5)["summary"]["groups"]["all"]
    assert block["lags"] == dm_lags(12, 5) == 4


def test_sharpe_is_per_period_and_annualised_by_the_declared_periods(ctx):
    block = run(ctx, series_rows(VALUES), periods_per_year=12)["summary"]["groups"]["all"]
    owner = sharpe_ratio(VALUES)
    assert block["sharpe"] == pytest.approx(owner["sharpe"])
    assert block["sharpe_annualized"] == pytest.approx(owner["sharpe"] * math.sqrt(12))
    assert block["sharpe_analytic"]["se"] == pytest.approx(owner["se"])


def test_without_periods_per_year_no_annualised_sharpe_is_reported(ctx):
    block = run(ctx, series_rows(VALUES))["summary"]["groups"]["all"]
    assert block["sharpe"] is not None and block["sharpe_annualized"] is None


def test_a_flat_series_has_no_sharpe_and_no_t(ctx):
    block = run(ctx, series_rows([0.01] * 8), periods_per_year=12)["summary"]["groups"]["all"]
    assert block["sharpe"] is None and block["t"] is None and block["hac_withheld"] == "no_variance"


def test_rows_in_one_bucket_are_averaged_or_summed_before_testing(ctx):
    # two rows per day; the day's value is their mean (default) or their sum
    rows = [{"d": day(i), "v": v} for i, (a, b) in enumerate(zip(VALUES[:6], VALUES[6:])) for v in (a, b)]
    mean = run(ctx, rows, lags=0)["summary"]["groups"]["all"]
    total = run(ctx, rows, lags=0, bucket_agg="sum")["summary"]["groups"]["all"]
    assert mean["n_rows"] == 12 and mean["n_stamps"] == 6
    expected = [(a + b) / 2 for a, b in zip(VALUES[:6], VALUES[6:])]
    assert mean["mean"] == pytest.approx(sum(expected) / 6)
    assert total["mean"] == pytest.approx(sum(a + b for a, b in zip(VALUES[:6], VALUES[6:])) / 6)


def test_the_week_and_month_buckets_cluster_by_iso_week_and_calendar_month(ctx):
    rows = series_rows(VALUES, step=5)                         # 55 days from Mon 2020-01-06
    weekly = run(ctx, rows, bucket="week", lags=0)
    monthly = run(ctx, rows, bucket="month", lags=0)
    weeks = {}
    for r in rows:
        weeks.setdefault(date.fromisoformat(r["d"]).isocalendar()[:2], []).append(r["v"])
    months = {}
    for r in rows:
        months.setdefault(r["d"][:7], []).append(r["v"])
    assert weekly["summary"]["groups"]["all"]["n_stamps"] == len(weeks)
    assert monthly["summary"]["groups"]["all"]["n_stamps"] == len(months) == 3
    assert [r["value"] for r in monthly["records"]] == pytest.approx(
        [sum(v) / len(v) for _, v in sorted(months.items())])


def test_the_bucket_stamp_is_its_earliest_date_and_records_are_in_stamp_order(ctx):
    rows = list(reversed(series_rows(VALUES, step=5)))         # arrives out of order
    out = run(ctx, rows, bucket="month")
    assert [r["stamp"] for r in out["records"]] == ["2020-01-06", "2020-02-05", "2020-03-01"]
    assert all(r["group"] == "all" for r in out["records"])


def test_groups_split_by_the_declared_fields(ctx):
    rows = [{**r, "kind": "a" if i % 2 == 0 else "b"} for i, r in enumerate(series_rows(VALUES))]
    out = run(ctx, rows, by=["kind"], lags=0)["summary"]["groups"]
    assert set(out) == {"all", "kind=a", "kind=b"}
    assert out["kind=a"]["mean"] == pytest.approx(sum(VALUES[0::2]) / 6)
    assert out["kind=b"]["n_stamps"] == 6


def test_a_null_group_field_is_its_own_group(ctx):
    rows = [{**r, "kind": None if i < 3 else "a"} for i, r in enumerate(series_rows(VALUES))]
    assert "kind=None" in run(ctx, rows, by=["kind"], lags=0)["summary"]["groups"]


def test_a_missing_or_non_numeric_value_is_dropped_and_counted_by_reason(ctx):
    rows = series_rows(VALUES) + [{"d": day(40), "v": None}, {"d": day(41), "v": float("nan")},
                                  {"d": day(42), "v": True}]
    out = run(ctx, rows, lags=0)
    assert out["summary"]["dropped"] == {"value_not_a_number": 3}
    assert out["summary"]["groups"]["all"]["n_rows"] == 12


def test_a_row_without_the_stamp_or_a_non_iso_stamp_refuses_by_index(ctx):
    with pytest.raises(ValueError, match="row 1"):
        run(ctx, [{"d": day(0), "v": 1.0}, {"v": 1.0}])
    with pytest.raises(ValueError, match="ISO"):
        run(ctx, [{"d": "2020/01/06", "v": 1.0}])


def test_a_series_whose_band_spans_it_keeps_the_mean_and_withholds_the_statistics(ctx):
    block = run(ctx, series_rows(VALUES[:4]), lags=3)["summary"]["groups"]["all"]
    assert block["mean"] == pytest.approx(sum(VALUES[:4]) / 4)
    assert block["t"] is None and "spans" in block["hac_withheld"]


def test_fewer_than_min_stamps_reports_the_mean_only(ctx):
    block = run(ctx, series_rows(VALUES[:3]), min_stamps=5)["summary"]["groups"]["all"]
    assert block["n_stamps"] == 3 and block["t"] is None and "min_stamps" in block["hac_withheld"]


def test_the_bootstrap_interval_of_the_mean_and_of_the_sharpe_match_a_direct_resample(ctx):
    rng = random.Random(3)
    vals = [rng.gauss(0.01, 0.03) for _ in range(40)]
    spec = {"block_days": 5, "replicates": 200, "seed": 11, "level": 0.9}
    block = run(ctx, series_rows(vals), periods_per_year=12, bootstrap=spec)["summary"]["groups"]["all"]
    stamps = [START + timedelta(days=i) for i in range(40)]
    draws = CalendarBlockBootstrap(stamps, 5).sample_indices(200, 11)
    means = sorted(sum(vals[i] for i in d) / 40 for d in draws)

    def annual_sharpe(sample):
        m = sum(sample) / len(sample)
        sd = math.sqrt(sum((x - m) ** 2 for x in sample) / (len(sample) - 1))
        return m / sd * math.sqrt(12)

    sharpes = sorted(annual_sharpe([vals[i] for i in d]) for d in draws)
    ci, sci = block["ci"], block["sharpe_ci"]
    assert ci["supported"] and ci["lo"] == pytest.approx(sample_quantile(means, 0.05))
    assert ci["hi"] == pytest.approx(sample_quantile(means, 0.95))
    assert sci["lo"] == pytest.approx(sample_quantile(sharpes, 0.05))
    assert sci["lower_one_sided"] == pytest.approx(sample_quantile(sharpes, 0.10))


def test_the_hurdle_is_passed_only_when_the_interval_lower_bound_clears_it(ctx):
    rng = random.Random(9)
    vals = [rng.gauss(0.05, 0.01) for _ in range(40)]          # a Sharpe far above any hurdle
    spec = {"block_days": 5, "replicates": 100, "seed": 1, "level": 0.9}
    high = run(ctx, series_rows(vals), periods_per_year=12, bootstrap=spec, hurdle=0.5)
    low = run(ctx, series_rows(VALUES * 3), periods_per_year=12, bootstrap=spec, hurdle=50.0)
    assert high["summary"]["groups"]["all"]["hurdle"] == {
        "sharpe": 0.5, "lower_bound": high["summary"]["groups"]["all"]["sharpe_ci"]["lo"], "passes": True}
    assert low["summary"]["groups"]["all"]["hurdle"]["passes"] is False


def test_an_unsupported_bootstrap_says_so_and_fails_the_hurdle(ctx):
    spec = {"block_days": 400, "replicates": 20, "seed": 1, "level": 0.9}
    block = run(ctx, series_rows(VALUES), periods_per_year=12, bootstrap=spec, hurdle=0.5)["summary"]["groups"]["all"]
    assert block["ci"]["supported"] is False and block["sharpe_ci"]["supported"] is False
    assert block["hurdle"]["passes"] is False and block["hurdle"]["lower_bound"] is None


def test_a_paired_contrast_is_the_difference_series_on_the_stamps_both_sides_have(ctx):
    plus = [{"d": day(i), "v": v, "g": "on"} for i, v in enumerate(VALUES)]
    minus = [{"d": day(i), "v": v / 2, "g": "off"} for i, v in enumerate(VALUES[:10])]   # two stamps missing
    out = run(ctx, plus + minus, lags=1,
              contrast={"field": "g", "plus": "on", "minus": "off", "paired": True})
    block = out["summary"]["contrast"]
    diff = [v - v / 2 for v in VALUES[:10]]
    hac = newey_west_mean(diff, lags=1)
    assert block["paired"] is True and block["n_stamps"] == 10 and block["stamps_unmatched"] == 2
    assert block["mean"] == pytest.approx(sum(diff) / 10) and block["t"] == pytest.approx(hac["t"])


def test_an_unpaired_contrast_is_the_difference_of_means_with_independent_standard_errors(ctx):
    plus = [{"d": day(i), "v": v, "g": "on"} for i, v in enumerate(VALUES)]
    minus = [{"d": day(i + 100), "v": 0.5 * v, "g": "off"} for i, v in enumerate(VALUES)]
    out = run(ctx, plus + minus, lags=1,
              contrast={"field": "g", "plus": "on", "minus": "off", "paired": False})
    block = out["summary"]["contrast"]
    a, b = newey_west_mean(VALUES, lags=1), newey_west_mean([0.5 * v for v in VALUES], lags=1)
    se = math.sqrt(a["se"] ** 2 + b["se"] ** 2)
    assert block["paired"] is False
    assert block["mean"] == pytest.approx(a["mean"] - b["mean"])
    assert block["se"] == pytest.approx(se) and block["t"] == pytest.approx((a["mean"] - b["mean"]) / se)


def test_a_contrast_side_with_no_rows_leaves_the_contrast_empty_and_says_which(ctx):
    rows = [{"d": day(i), "v": v, "g": "on"} for i, v in enumerate(VALUES)]
    block = run(ctx, rows, contrast={"field": "g", "plus": "on", "minus": "off", "paired": True})["summary"]["contrast"]
    assert block["mean"] is None and block["t"] is None and block["n_stamps"] == [12, 0]
    assert "'off'" in block["hac_withheld"]


@pytest.mark.parametrize("bad, text", [
    ({"stamp_field": ""}, "stamp_field"), ({"value_field": 3}, "value_field"),
    ({"bucket": "year"}, "bucket"), ({"bucket_agg": "median"}, "bucket_agg"),
    ({"by": []}, "by"), ({"by": ["x", "x"]}, "distinct"), ({"periods_per_year": 0}, "periods_per_year"),
    ({"lags": -1}, "lags"), ({"h_steps": 0}, "h_steps"), ({"min_stamps": 1}, "min_stamps"),
    ({"hurdle": 0.5}, "hurdle needs"), ({"bootstrap": {"block_days": 5}}, "replicates"),
    ({"contrast": {"field": "g", "plus": "a"}}, "minus"),
    ({"contrast": {"field": "g", "plus": "a", "minus": "a", "paired": True}}, "differ"),
    ({"zzz": 1}, "zzz")])
def test_a_bad_declaration_is_refused_by_name(bad, text):
    problems = StampSeriesStats.validate_params({**BASE, **bad})
    assert any(text in p for p in problems), problems


def test_it_is_not_a_registered_kind_and_a_bad_declaration_refuses_at_construction():
    assert "stamp-series-stats" not in DEFAULT_NODE_KINDS.kinds()
    with pytest.raises(ConfigError):
        StampSeriesStats("series", {**BASE, "bucket": "year"})


def test_a_paired_contrast_on_week_and_month_buckets_pairs_on_the_bucket_not_the_opening_date(ctx):
    rows = []
    for w in range(6):
        rows.append({"d": day(7 * w), "v": 0.02 + 0.001 * w, "g": "P"})          # Mondays
        rows.append({"d": day(7 * w + 1), "v": 0.01, "g": "M"})                  # Tuesdays of the same weeks
    block = run(ctx, rows, bucket="week", lags=0, contrast={"field": "g", "plus": "P", "minus": "M", "paired": True})["summary"]["contrast"]
    assert block["n_stamps"] == 6 and block["stamps_unmatched"] == 0
    assert block["mean"] == pytest.approx(sum(0.02 + 0.001 * w - 0.01 for w in range(6)) / 6)
    months = [{"d": day(31 * m + off), "v": 0.03 if g == "P" else 0.01, "g": g} for m in range(5) for g, off in (("P", 0), ("M", 9))]
    monthly = run(ctx, months,
                  bucket="month", lags=0, contrast={"field": "g", "plus": "P", "minus": "M", "paired": True})["summary"]["contrast"]
    assert monthly["n_stamps"] >= 4 and monthly["mean"] == pytest.approx(0.02)


def test_week_and_month_series_get_a_supported_bootstrap_with_the_edge_padded_blocks(ctx):
    rng = random.Random(2)
    rows = [{"d": (date(2020, 1, 6) + timedelta(days=30 * i)).isoformat(), "v": rng.gauss(0.01, 0.02)} for i in range(60)]
    spec = {"block_days": 90, "replicates": 100, "seed": 3, "level": 0.9}
    block = run(ctx, rows, bucket="month", periods_per_year=12, bootstrap=spec, hurdle=-100.0)["summary"]["groups"]["all"]
    assert block["ci"]["supported"] and block["sharpe_ci"]["supported"] and block["hurdle"]["passes"] is True


# -- ADR-0265 Amendment 6: the ratio statistic, a list of value fields, the family and the tests output --------

RATIO = {"stamp_field": "d", "value_field": "v", "exposure_field": "a", "bucket": "week", "bucket_agg": "sum", "lags": 2}


def ratio_rows(group, weeks, values, exposures, **more):
    return [{"d": day(7 * w), "g": group, "v": v, "a": a, **more} for w, v, a in zip(weeks, values, exposures)]


def test_the_ratio_statistic_is_the_owner_on_the_group_series(ctx):
    values, exposures = [0.4, -0.1, 0.3, 0.2, -0.2, 0.5, 0.1, 0.3], [2.0, 1.0, 3.0, 1.0, 2.0, 2.0, 1.0, 3.0]
    out = run(ctx, ratio_rows("x", range(8), values, exposures), **RATIO)
    block = out["summary"]["groups"]["all"]
    want = newey_west_ratio(values, exposures, lags=2)
    assert block["mean"] == pytest.approx(sum(values) / sum(exposures)) and block["exposure"] == pytest.approx(15.0)
    assert (block["se"], block["t"], block["p_value"]) == pytest.approx((want["se"], want["t"], want["p_value"]))
    assert block["n_grid"] == 8 and block["n_stamps"] == 8 and block["lags"] == 2 and block["hac_withheld"] == ""
    assert out["summary"]["n_grid"] == 8 and out["summary"]["grid"] == {"first": day(0), "last": day(49)}


def test_rows_of_one_bucket_add_their_values_and_their_exposures(ctx):
    rows = ratio_rows("x", [0, 0, 1, 2], [1.0, 2.0, 5.0, -1.0], [1.0, 1.0, 2.0, 1.0])
    out = run(ctx, rows, **{**RATIO, "lags": 0})
    assert [(r["stamp"], r["n_rows"], r["exposure"], r["v"]) for r in out["records"]] == [
        (day(0), 2, 2.0, 3.0), (day(7), 1, 2.0, 5.0), (day(14), 1, 1.0, -1.0)]
    assert out["summary"]["groups"]["all"]["mean"] == pytest.approx(7.0 / 5.0)


def test_a_bucket_a_group_has_no_row_in_is_a_zero_step_on_the_common_grid(ctx):
    late = ratio_rows("late", [3, 5, 6], [0.3, -0.1, 0.4], [1.0, 2.0, 1.0])      # no row in weeks 0-2 and 4
    full = ratio_rows("full", range(7), [0.1, 0.2, -0.1, 0.3, 0.2, 0.1, -0.2], [1.0] * 7)
    out = run(ctx, late + full, by=["g"], **RATIO)
    block = out["summary"]["groups"]["g=late"]
    want = newey_west_ratio([0.0, 0.0, 0.0, 0.3, 0.0, -0.1, 0.4], [0.0, 0.0, 0.0, 1.0, 0.0, 2.0, 1.0], lags=2)
    compact = newey_west_ratio([0.3, -0.1, 0.4], [1.0, 2.0, 1.0], lags=2)
    assert (block["mean"], block["se"]) == pytest.approx((want["mean"], want["se"]))
    assert block["se"] != pytest.approx(compact["se"])                      # the gap week separates the neighbours
    assert block["n_grid"] == 7 and block["n_stamps"] == 3 and block["n_rows"] == 3
    assert [r["stamp"] for r in out["records"] if r["group"] == "g=late"] == [day(21), day(35), day(42)]


def test_several_value_fields_are_tested_on_one_exposure_and_named_by_field(ctx):
    rows = [{"d": day(7 * w), "g": "x", "sell": 0.1 * w - 0.2, "buy": 0.3 - 0.1 * w, "a": 1.0 + w % 2} for w in range(6)]
    out = run(ctx, rows, **{**RATIO, "value_field": ["sell", "buy"], "by": ["g"]})
    exposures = [1.0 + w % 2 for w in range(6)]
    for field in ("sell", "buy"):
        block = out["summary"]["groups"][f"value={field}|g=x"]
        want = newey_west_ratio([r[field] for r in rows], exposures, lags=2)
        assert (block["mean"], block["se"], block["t"]) == pytest.approx((want["mean"], want["se"], want["t"]))
    assert set(out["summary"]["groups"]) == {"value=sell|all", "value=buy|all", "value=sell|g=x", "value=buy|g=x"}
    assert out["records"][0] == {"group": "all", "stamp": day(0), "n_rows": 1, "exposure": 1.0, "sell": -0.2, "buy": 0.3}


def test_a_row_with_a_non_numeric_value_or_exposure_is_dropped_and_counted(ctx):
    rows = ratio_rows("x", range(4), [0.1, None, 0.3, 0.2], [1.0, 1.0, "x", 1.0])
    out = run(ctx, rows, **{**RATIO, "lags": 0})
    assert out["summary"]["dropped"] == {"value_not_a_number": 1, "exposure_not_a_number": 1}
    assert out["summary"]["n_grid"] == 2 and out["summary"]["groups"]["all"]["exposure"] == 2.0


def test_no_exposure_no_variance_and_a_band_that_spans_the_grid_withhold_the_statistics(ctx):
    flat = run(ctx, ratio_rows("x", range(4), [2.0, 4.0, 2.0, 6.0], [1.0, 2.0, 1.0, 3.0]), **RATIO)["summary"]["groups"]["all"]
    assert flat["mean"] == pytest.approx(2.0) and flat["t"] is None and flat["hac_withheld"] == "no_variance"
    empty = run(ctx, ratio_rows("x", range(4), [1.0, 2.0, 1.0, 3.0], [0.0] * 4), **RATIO)["summary"]["groups"]["all"]
    assert empty["mean"] is None and empty["hac_withheld"] == "no positive exposure"
    short = run(ctx, ratio_rows("x", range(2), [1.0, 2.0], [1.0, 1.0]), **RATIO)["summary"]["groups"]["all"]
    assert short["t"] is None and "spans" in short["hac_withheld"]


FAMILY = {"alpha": 0.1, "corrections": ["bh"]}


def family_rows():
    rng = random.Random(11)
    rows = []
    for name, drift in (("AA", 0.0), ("A", 0.5), ("B", 0.02), ("C", -0.3)):
        rows += [{"d": day(7 * w), "g": name, "sell": drift + rng.gauss(0, 0.2), "buy": -drift + rng.gauss(0, 0.2),
                  "a": 1.0} for w in range(30)]
    return rows


def test_the_family_is_every_by_group_of_every_field_decided_by_the_owner(ctx):
    out = run(ctx, family_rows(), **{**RATIO, "value_field": ["sell", "buy"], "by": ["g"], "family": FAMILY})
    tests, family = out["tests"], out["summary"]["family"]
    # the fields in declared order, then the groups by their by values
    assert [(t["value_field"], t["g"]) for t in tests] == [
        (f, g) for f in ("sell", "buy") for g in ("A", "AA", "B", "C")]
    p = {f"value={t['value_field']}|{t['group']}": t["p_value"] for t in tests}
    want = benjamini_hochberg(p, 0.1)
    assert {name: family["decisions"]["bh"][name] for name in p} == want
    assert [t["rejected_bh"] for t in tests] == [want[f"value={t['value_field']}|{t['group']}"] for t in tests]
    assert family["size"] == 8 and family["rejected"] == {"bh": sum(want.values())} and 0 < sum(want.values()) < 8
    assert all(t["p_family"] == t["p_value"] for t in tests) and not any("all" in name for name in family["p"])
    assert set(tests[0]) == {"g", "group", "value_field", "n_rows", "n_stamps", "n_grid", "exposure", "mean", "se", "t",
                             "p_value", "lags", "hac_withheld", "p_family", "rejected_bh"}


def prefix_rows():
    """Two by fields whose first values are prefix-related: the tuple order and the name order disagree."""
    rng = random.Random(5)
    return [{"d": day(7 * w), "s": s, "c": c, "v": rng.gauss(0.1, 0.2), "a": 1.0}
            for s in ("GOOGL", "GOOG", "GO") for c in ("put", "call") for w in range(12)]


def test_the_family_order_is_the_by_values_tuple_not_the_group_name(ctx):
    want = sorted((s, c) for s in ("GOOGL", "GOOG", "GO") for c in ("put", "call"))
    names = [f"s={s}|c={c}" for s, c in want]
    assert names != sorted(names)                                           # "s=GOOGL|..." sorts before "s=GOOG|..."
    ratio = run(ctx, prefix_rows(), **{**RATIO, "by": ["s", "c"], "family": FAMILY})
    assert [(t["s"], t["c"]) for t in ratio["tests"]] == want and [t["group"] for t in ratio["tests"]] == names
    plain = run(ctx, prefix_rows(), by=["s", "c"], bucket="week", lags=2, family=FAMILY)
    assert [(t["s"], t["c"]) for t in plain["tests"]] == want


def test_by_values_that_print_alike_refuse_instead_of_sharing_a_family_name(ctx):
    rows = ratio_rows(None, range(6), [0.1] * 6, [1.0] * 6) + ratio_rows("None", range(6), [0.2] * 6, [1.0] * 6)
    with pytest.raises(ValueError, match="print alike"):
        run(ctx, rows, by=["g"], **RATIO)


def test_a_withheld_member_stays_in_the_family_at_p_one(ctx):
    rows = family_rows() + ratio_rows("Z", range(30), [0.0] * 30, [0.0] * 30, sell=1.0, buy=1.0)
    for row in rows:
        row.setdefault("sell", 0.0), row.setdefault("buy", 0.0)
    out = run(ctx, rows, **{**RATIO, "value_field": ["sell", "buy"], "by": ["g"], "family": FAMILY})
    family = out["summary"]["family"]
    assert family["size"] == 10 and sorted(family["withheld"]) == ["value=buy|g=Z", "value=sell|g=Z"]
    assert family["p"]["value=sell|g=Z"] == 1.0
    z = [t for t in out["tests"] if t["g"] == "Z"]
    assert all(t["p_family"] is None and t["rejected_bh"] is False for t in z)


def test_a_family_without_exposure_decides_the_plain_groups_on_their_normal_p(ctx):
    rows = [{"d": r["d"], "g": r["g"], "v": r["sell"]} for r in family_rows()]
    out = run(ctx, rows, by=["g"], bucket="week", lags=2, family={"alpha": 0.1})
    blocks = out["summary"]["groups"]
    p = {f"g={g}": blocks[f"g={g}"]["p_value"] for g in ("A", "AA", "B", "C")}
    assert out["summary"]["family"]["decisions"]["bh"] == benjamini_hochberg(p, 0.1)
    assert [t["g"] for t in out["tests"]] == ["A", "AA", "B", "C"] and "rejected_bonferroni" in out["tests"][0]
    assert run(ctx, rows, by=["g"], bucket="week", lags=2)["tests"] == []


def test_the_p_value_hook_is_what_the_family_reads(ctx):
    class Fixed(StampSeriesStats):
        def _test_p_values(self, members):
            return [{"p_family": 0.001 if m["by"]["g"] == "C" else None, "note": m["name"]} for m in members]

    out = Fixed("series", {**BASE, **RATIO, "by": ["g"], "family": FAMILY, "value_field": "sell"}).run(
        ctx, {"records": family_rows()})
    assert {t["g"]: t["rejected_bh"] for t in out["tests"]} == {"A": False, "AA": False, "B": False, "C": True}
    assert out["tests"][0]["note"] == "g=A"


@pytest.mark.parametrize("bad, text", [
    ({"exposure_field": ""}, "exposure_field"), ({"bucket_agg": "mean"}, "bucket_agg 'sum'"),
    ({"lags": None}, "lags declared"), ({"periods_per_year": 52}, "periods_per_year is not defined"),
    ({"contrast": {"field": "g", "plus": "a", "minus": "b"}}, "contrast is not defined"),
    ({"h_steps": 2}, "h_steps is not defined"), ({"exposure_field": "v"}, "may not be a value field"),
    ({"value_field": ["v", "v"]}, "distinct"), ({"value_field": []}, "distinct"),
    ({"family": {"alpha": 0.1}}, "family needs by"), ({"family": {"alpha": 2}, "by": ["g"]}, "family.alpha"),
    ({"family": {"alpha": 0.1, "x": 1}, "by": ["g"]}, "unknown key"),
    ({"family": {"alpha": 0.1, "corrections": ["nope"]}, "by": ["g"]}, "family.corrections"),
    ({"family": {"alpha": 0.1}, "by": ["t"]}, "field of the tests rows"),
    ({"family": {"alpha": 0.1}, "by": ["rejected_bh"]}, "field of the tests rows")])
def test_a_bad_ratio_or_family_declaration_is_refused_by_name(bad, text):
    problems = StampSeriesStats.validate_params({**RATIO, **bad})
    assert any(text in p for p in problems), problems


def test_a_list_of_value_fields_needs_the_exposure():
    problems = StampSeriesStats.validate_params({"stamp_field": "d", "value_field": ["v", "w"]})
    assert any("needs exposure_field" in p for p in problems), problems
    assert StampSeriesStats.validate_params({**RATIO, "value_field": ["v", "w"], "by": ["g"], "family": FAMILY}) == []
