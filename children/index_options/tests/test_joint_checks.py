"""The joint-scenario checks of ADR-0331 amendment 2 (Path A0014), on small synthetic books.

Every expected value is restated from the plain rows a test writes, never through the module.
"""

import copy
import hashlib
import itertools
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

import dskit.onboarding.acquire as acquire_module  # noqa: E402
from dskit.onboarding import OnboardingRoot, run_acquisition  # noqa: E402
from dskit.onboarding.artifacts import payload_files  # noqa: E402
from dskit.pipeline import stats  # noqa: E402
from dskit.pipeline.distribution_scores import (BerkowitzTest, Crps, SampleDistribution,  # noqa: E402
                                                ThresholdWeightedCrps)
from dskit.pipeline.libs.table_panel import TablePanel, TablePanelBuild  # noqa: E402
from dskit.pipeline.node import NodeContext  # noqa: E402
from index_options.joint_checks import (LandingRule, OvershootTable, PairCoItm, PredictionJoin,  # noqa: E402
                                        SnapshotPicker, SnapshotScores)

LAYOUT = {"columns": {"stock": "symbol", "session": "quote_date", "expiry": "expiry", "type": "type",
                      "range": "db", "dte": "actual_calendar_dte", "bucket": "zb", "z": "z", "spot": "spot",
                      "strike": "strike", "terminal": "ST", "itm": "itm", "prob": "prediction", "bid": "bid",
                      "growth": "growth", "seller_loss": "seller_loss", "flagged": "in_cells"},
          "put": "put", "call": "call"}
#: Declared as a per-year JSON declares them (label -> [lo, hi], lo < dte <= hi); the labels are the dataset's
#: db labels. Nothing pins them to the dataset's bucket edges: ``SnapshotPicker.rows`` checks each row's own
#: db label and days against them and refuses a disagreement.
RANGES = {"8-14": [7, 14], "15-21": [14, 21], "22-35": [21, 35], "36-60": [35, 60]}
CHILD_CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def _days(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _option(stock, kind, strike, prob, spot=100.0, terminal=100.0, bid=0.5, growth=1.0, bucket=0.75,
            rng="22-35", session="2021-03-01", expiry="2021-03-26"):
    """One joined, flagged snapshot row; z = ln(K/S)/kappa with kappa 0.1, and the realized flags from ST.

    ``seller_loss`` is the dataset's definition, quoted from the target builder that writes it
    (target/itm-686/scripts/build_target.py, sha256 9035166e...f7b7, line 153):
    ``seller_loss = (bid * growth - pay < 0)`` with ``pay`` the payoff at ST.
    """
    pay = max(strike - terminal, 0.0) if kind == "put" else max(terminal - strike, 0.0)
    return {"symbol": stock, "type": kind, "strike": strike, "spot": spot, "ST": terminal,
            "z": math.log(strike / spot) / 0.1, "zb": bucket, "db": rng, "prediction": prob, "bid": bid,
            "growth": growth, "itm": int(pay > 0), "seller_loss": int(bid * growth - pay < 0), "in_cells": 1,
            "quote_date": session, "expiry": expiry, "actual_calendar_dte": _days(session, expiry)}


def _history(n=200, kind="put", bucket=0.75, rng="22-35", seed=0):
    """Crossed and uncrossed contract-day rows before 2021 for one depth cell."""
    r = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        strike = 95.0 if kind == "put" else 105.0
        terminal = float(100.0 * math.exp(r.normal(0.0, 0.08)))
        row = _option("H", kind, strike, 0.5, terminal=terminal, bucket=bucket, rng=rng,
                      session="2019-01-02", expiry="2019-02-01")
        rows.append(row)
    return rows


def _table(rows=None, **over):
    params = {"layout": LAYOUT, "history_start": "2017-01-01", "history_before": "2021-01-01",
              "min_depth_rows": 30, **over}
    return OvershootTable(params).build(rows if rows is not None else _history() + _history(kind="call", seed=1))


# -- the overshoot table ---------------------------------------------------------------------------------------


def test_overshoot_is_the_realized_depth_past_the_strike_in_z_units():
    row = _option("H", "put", 90.0, 0.5, terminal=80.0, session="2019-01-02", expiry="2019-02-01")
    table = OvershootTable({"layout": LAYOUT, "history_start": "2017-01-01", "history_before": "2021-01-01",
                            "min_depth_rows": 1}).build([row])
    kappa = math.log(90.0 / 100.0) / row["z"]
    expected = row["z"] - math.log(80.0 / 100.0) / kappa
    cell = ("put", "22-35", 0.75)
    assert table.rows_in(cell) == 1
    assert table.quantiles(cell, np.array([0.0, 1.0])) == pytest.approx([expected, expected])
    assert expected > 0


def test_the_overshoot_table_names_the_columns_it_reads_and_takes_rows_of_exactly_those():
    table = _table([])
    assert table.columns() == ["quote_date", "expiry", "type", "db", "zb", "z", "spot", "strike", "ST", "itm"]
    row = _option("H", "put", 90.0, 0.5, terminal=80.0, session="2019-01-02", expiry="2019-02-01")
    assert table.build([{c: row[c] for c in table.columns()}]).rows_read == 1


def test_only_crossed_rows_enter_and_quantiles_follow_sample_quantile():
    rows = _history(n=300)
    table = _table(rows)
    crossed = [r for r in rows if r["itm"]]
    values = []
    for r in crossed:
        kappa = math.log(r["strike"] / r["spot"]) / r["z"]
        values.append(r["z"] - math.log(r["ST"] / r["spot"]) / kappa)
    cell = ("put", "22-35", 0.75)
    assert table.rows_in(cell) == len(crossed)
    qs = np.array([0.0, 0.013, 0.25, 0.5, 0.9, 1.0])
    assert table.quantiles(cell, qs) == pytest.approx([stats.sample_quantile(values, q) for q in qs], rel=1e-12)


def test_building_in_chunks_equals_one_build_over_every_row():
    first, second = _history(n=300, seed=0), _history(n=300, seed=1)
    chunked = _table(first)
    chunked.build(second)
    whole = _table(first + second)
    cell = ("put", "22-35", 0.75)
    assert chunked.rows_in(cell) == whole.rows_in(cell)
    assert chunked.report() == whole.report()
    qs = np.linspace(0.0, 1.0, 11)
    assert chunked.quantiles(cell, qs) == pytest.approx(whole.quantiles(cell, qs), rel=0, abs=0)


def test_a_refused_build_leaves_the_table_as_it_was():
    table = _table(_history(n=100))
    before = table.report()
    bad = _history(n=50, seed=3)
    bad[40]["itm"] = 1 - bad[40]["itm"]
    with pytest.raises(ValueError, match="itm"):
        table.build(bad)
    assert table.report() == before


def test_a_cell_under_min_depth_rows_is_thin_and_never_answers():
    table = _table(_history(n=40), min_depth_rows=1000)
    cell = ("put", "22-35", 0.75)
    assert table.thin(cell) and table.thin(("call", "8-14", 0.25))
    with pytest.raises(ValueError, match="thin"):
        table.quantiles(cell, np.array([0.5]))


@pytest.mark.parametrize("field, value", [("expiry", "2021-01-01"), ("quote_date", "2021-01-04"),
                                          ("quote_date", "2016-12-30")])
def test_a_history_row_outside_its_window_refuses(field, value):
    rows = _history(n=5)
    rows[2][field] = value
    with pytest.raises(ValueError, match="history"):
        _table(rows)


def test_a_history_row_whose_itm_flag_disagrees_with_its_payoff_refuses():
    rows = _history(n=50)
    rows[3]["itm"] = 1 - rows[3]["itm"]
    with pytest.raises(ValueError, match="itm"):
        _table(rows)


def test_the_history_window_holds_its_first_day_and_counts_rows_at_the_money():
    rows = _history(n=40)
    for row in rows:
        row["quote_date"] = "2019-01-02"
    atm = _option("H", "put", 100.0, 0.5, terminal=90.0, session="2019-01-02", expiry="2019-02-01")
    table = _table(rows + [atm], history_start="2019-01-02")
    report = table.report()
    assert report["zero_scale"] == 1 and report["rows_read"] == 41
    assert report["cells"] == {"put|22-35|0.75": sum(r["itm"] for r in rows)}


@pytest.mark.parametrize("levels", [[-0.01], [1.01], [0.5, float("nan")]])
def test_quantile_levels_outside_zero_one_refuse(levels):
    with pytest.raises(ValueError, match="levels"):
        _table().quantiles(("put", "22-35", 0.75), np.array(levels))


def test_the_history_window_may_not_pass_the_development_seal():
    with pytest.raises(ValueError, match="2024-01-01"):
        OvershootTable({"layout": LAYOUT, "history_start": "2017-01-01", "history_before": "2024-01-02",
                        "min_depth_rows": 30})


# -- crossing and the one landing price -----------------------------------------------------------------------


def _grid(n):
    return (np.arange(n) + 0.5) / n


def test_each_option_crosses_with_exactly_its_probability():
    table = _table()
    rule = LandingRule({"layout": LAYOUT}, table)
    put, call = _option("A", "put", 95.0, 0.3), _option("A", "call", 105.0, 0.2)
    kept, _ = rule.included([put, call], {"A"})
    for option, prob in ((put, 0.3), (call, 0.2)):
        out = rule.simulate([option], {"A": _grid(10_000)})
        assert out["count"].mean() == pytest.approx(prob, abs=1e-12)
    rng = np.random.default_rng(3)
    out = rule.simulate(kept, {"A": rng.random(200_000)})
    assert out["count"].mean() == pytest.approx(0.5, abs=0.005)


def test_a_call_crosses_above_one_minus_prob_and_a_put_below_prob_on_one_uniform():
    """One stock, one uniform: the put crosses where u < p_put, the call where u > 1 - p_call (tex section 8)."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    put, call = _option("A", "put", 95.0, 0.3), _option("A", "call", 105.0, 0.4)
    u = _grid(20)
    out = rule.simulate([put, call], {"A": u})
    assert out["crossed"][0].tolist() == (u < 0.3).tolist()
    assert out["crossed"][1].tolist() == (u > 1 - 0.4).tolist()
    # p_put + p_call <= 1: the two sides never cross together on one uniform (negative association)
    assert not np.any(out["crossed"][0] & out["crossed"][1])
    assert out["both_sides"] == 0


def test_a_stock_is_in_the_money_in_a_scenario_when_any_of_its_options_crossed():
    rule = LandingRule({"layout": LAYOUT}, _table())
    book = [_option("A", "put", 90.0, 0.1), _option("A", "put", 95.0, 0.4), _option("A", "call", 105.0, 0.2)]
    u = _grid(20)
    out = rule.simulate(book, {"A": u})
    expected = (u < 0.1) | (u < 0.4) | (u > 1 - 0.2)
    assert out["stock_itm"]["A"].tolist() == expected.tolist()
    assert np.any(out["crossed"][1] & ~out["crossed"][0])    # the members cross in different scenarios


def test_a_put_and_a_call_of_one_stock_crossing_together_are_counted():
    """Landing prices are per (stock, side): a scenario where both sides cross gets two, and is counted."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    put, call = _option("A", "put", 95.0, 0.9), _option("A", "call", 105.0, 0.9)
    u = np.array([0.05, 0.5, 0.95])
    out = rule.simulate([put, call], {"A": u})
    both = (u < 0.9) & (u > 1 - 0.9)
    assert out["both_sides"] == int(both.sum()) == 1
    assert out["landing"][("A", "put")][1] < 95.0 < 105.0 < out["landing"][("A", "call")][1]


@pytest.mark.parametrize("call", ["simulate", "realized"])
def test_a_snapshot_with_no_kept_options_refuses(call):
    rule = LandingRule({"layout": LAYOUT}, _table())
    with pytest.raises(ValueError, match="no kept options"):
        rule.simulate([], {"A": np.array([0.3, 0.6])}) if call == "simulate" else rule.realized([])


@pytest.mark.parametrize("probs", [(0.10, 0.20, 0.35), (0.30, 0.10, 0.25)])
def test_one_landing_price_per_stock_and_expiry_keeps_payoffs_monotone_in_strike(probs):
    """Puts at 90, 95, 98 (the second case is not monotone in strike); calls mirror it."""
    table = _table()
    rule = LandingRule({"layout": LAYOUT}, table)
    puts = [_option("A", "put", k, p) for k, p in zip((90.0, 95.0, 98.0), probs)]
    calls = [_option("A", "call", k, p) for k, p in zip((110.0, 105.0, 102.0), probs)]
    u = np.random.default_rng(5).random(20_000)
    for group, payoff_order in ((puts, 1), (calls, -1)):
        out = rule.simulate(group, {"A": u})
        pay = out["payoff"]
        assert pay.shape == (3, u.size)
        assert np.all(np.diff(pay, axis=0) >= 0)    # rows in strike order toward the money: never less
        crossed = out["crossed"]
        any_crossed = crossed.any(axis=0)
        landing = out["landing"][("A", group[0]["type"])]
        assert np.all(np.isnan(landing[~any_crossed]))
        strikes = np.array([o["strike"] for o in group])[:, None]
        expected = np.maximum(payoff_order * (strikes - landing[None, :]), 0.0)
        assert np.allclose(np.where(any_crossed, expected, 0.0), pay)
        assert out["disagree"] == int(((pay > 0) != crossed).sum())
    out = rule.simulate(puts, {"A": u})
    if probs[0] > probs[1]:       # a deeper put crosses alone: the shallower one pays without crossing
        assert out["disagree"] > 0


def test_the_landing_is_the_lowest_implied_landing_among_crossed_puts():
    table = _table()
    rule = LandingRule({"layout": LAYOUT}, table)
    puts = [_option("A", "put", 90.0, 0.1), _option("A", "put", 95.0, 0.4)]
    u = np.array([0.05, 0.2, 0.9])
    out = rule.simulate(puts, {"A": u})
    cell = ("put", "22-35", 0.75)
    implied = []
    for option in puts:
        kappa = math.log(option["strike"] / option["spot"]) / option["z"]
        q = 1 - u / option["prediction"]
        crossed = u < option["prediction"]
        o = table.quantiles(cell, np.clip(q, 0, 1))
        implied.append(np.where(crossed, option["strike"] * np.exp(-o * kappa), np.inf))
    expected = np.min(implied, axis=0)
    landing = out["landing"][("A", "put")]
    assert np.allclose(landing[:2], expected[:2])
    assert np.isnan(landing[2])
    assert out["count"].tolist() == [2, 1, 0]


def test_the_loss_is_the_payoff_less_the_grown_bid_and_matches_seller_loss_at_the_terminal_price():
    table = _table()
    rule = LandingRule({"layout": LAYOUT}, table)
    book = [_option("A", "put", 95.0, 0.3, terminal=90.0, bid=1.0, growth=1.01),
            _option("A", "put", 92.0, 0.2, terminal=90.0, bid=2.5, growth=1.01),
            _option("B", "call", 105.0, 0.2, terminal=104.0, bid=0.7)]
    kept, excluded = rule.included(book, {"A", "B"})
    real = rule.realized(kept)
    pays = [5.0, 2.0, 0.0]
    losses = [p - o["bid"] * o["growth"] for p, o in zip(pays, book)]
    assert real["count"] == 2
    assert real["loss"] == pytest.approx(sum(losses))
    assert real["stock_itm"] == {"A": True, "B": False}
    assert [int(x > 0) for x in losses] == [o["seller_loss"] for o in book]
    flipped = copy.deepcopy(book)
    flipped[1]["seller_loss"] = 1 - flipped[1]["seller_loss"]
    with pytest.raises(ValueError, match="seller_loss"):
        rule.realized(rule.included(flipped, {"A", "B"})[0])
    flipped = copy.deepcopy(book)
    flipped[2]["itm"] = 1
    with pytest.raises(ValueError, match="itm"):
        rule.realized(rule.included(flipped, {"A", "B"})[0])


def test_the_simulated_loss_uses_the_same_formula_at_the_landing_price():
    table = _table()
    rule = LandingRule({"layout": LAYOUT}, table)
    put = _option("A", "put", 95.0, 0.3, bid=1.0, growth=1.02)
    out = rule.simulate([put], {"A": np.array([0.1, 0.5])})
    landing = out["landing"][("A", "put")][0]
    assert out["loss"].tolist() == pytest.approx([max(95.0 - landing, 0) - 1.02, -1.02])


def test_a_thin_cell_and_a_roster_absent_stock_are_excluded_from_both_sides_and_counted():
    table = _table(_history(n=300))           # puts in bucket 0.75 only: calls and bucket 1.25 are thin
    rule = LandingRule({"layout": LAYOUT}, table)
    book = [_option("A", "put", 95.0, 0.3, terminal=90.0),
            _option("A", "put", 85.0, 0.2, terminal=80.0, bucket=1.25),
            _option("B", "put", 95.0, 0.3, terminal=90.0),
            _option("A", "call", 105.0, 0.2, terminal=110.0)]
    kept, excluded = rule.included(book, {"A"})
    assert kept == [book[0]]
    assert excluded == {"thin_cell": 2, "roster_absent": 1, "zero_scale": 0}
    real = rule.realized(kept)
    assert real["count"] == 1 and real["stock_itm"] == {"A": True}
    sim = rule.simulate(kept, {"A": np.array([0.1, 0.9])})
    assert sim["count"].tolist() == [1, 0]
    with pytest.raises(ValueError, match="uniforms"):
        rule.simulate(book[2:3], {"A": np.array([0.1])})
    with pytest.raises(ValueError, match="one expiry"):
        rule.simulate([book[0], dict(book[0], expiry="2021-04-16")], {"A": np.array([0.1])})


@pytest.mark.parametrize("call", ["included", "simulate", "realized"])
def test_an_option_dated_inside_the_depth_history_refuses(call):
    """The depth history must end before every scored session: a snapshot may not read its own outcomes."""
    rule = LandingRule({"layout": LAYOUT}, _table(history_before="2021-03-02"))
    option = _option("A", "put", 95.0, 0.3)           # session 2021-03-01
    with pytest.raises(ValueError, match="history"):
        if call == "included":
            rule.included([option], {"A"})
        elif call == "simulate":
            rule.simulate([option], {"A": np.array([0.1])})
        else:
            rule.realized([option])


def test_an_option_quoted_on_the_first_day_after_the_history_is_accepted():
    rule = LandingRule({"layout": LAYOUT}, _table(history_before="2021-03-01"))
    option = _option("A", "put", 95.0, 0.3)           # session 2021-03-01 == history_before
    kept, _ = rule.included([option], {"A"})
    assert kept == [option]
    assert rule.realized(kept)["count"] == 0


@pytest.mark.parametrize("first, second", [(0.0, 5.0), (5.0, 0.0)])
def test_a_stock_is_realized_in_the_money_when_any_of_its_options_finished_in_the_money(first, second):
    """Two puts of one stock in either order: one finishing in the money makes the stock in the money."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    strikes = {0.0: 85.0, 5.0: 95.0}                  # terminal 90: the 85 put pays 0, the 95 put pays 5
    book = [_option("A", "put", strikes[first], 0.2, terminal=90.0),
            _option("A", "put", strikes[second], 0.3, terminal=90.0),
            _option("B", "put", 85.0, 0.2, terminal=90.0), _option("B", "put", 80.0, 0.1, terminal=90.0)]
    real = rule.realized(book)
    assert real["stock_itm"] == {"A": True, "B": False}
    assert real["count"] == 1


def _bad_rule_input(case):
    """Return (kept, uniforms) for one refused simulate input."""
    put = _option("A", "put", 95.0, 0.3)
    if case == "unequal uniforms":
        return [put, _option("B", "put", 95.0, 0.3)], {"A": np.array([0.1, 0.2]), "B": np.array([0.1])}
    if case == "uniform at zero":
        return [put], {"A": np.array([0.0, 0.5])}
    if case == "uniform at one":
        return [put], {"A": np.array([0.5, 1.0])}
    if case == "negative bid":
        return [dict(put, bid=-0.1)], {"A": np.array([0.1])}
    if case == "prob above one":
        return [dict(put, prediction=1.2)], {"A": np.array([0.1])}
    return [dict(put, prediction=-0.1)], {"A": np.array([0.1])}


@pytest.mark.parametrize("case, message", [("unequal uniforms", "one length"), ("uniform at zero", "inside"),
                                           ("uniform at one", "inside"), ("negative bid", "bid"),
                                           ("prob above one", "prob"), ("prob below zero", "prob")])
def test_bad_simulation_inputs_refuse(case, message):
    rule = LandingRule({"layout": LAYOUT}, _table())
    kept, uniforms = _bad_rule_input(case)
    with pytest.raises(ValueError, match=message):
        rule.simulate(kept, uniforms)


def test_a_negative_bid_refuses_on_the_realized_side_too():
    rule = LandingRule({"layout": LAYOUT}, _table())
    with pytest.raises(ValueError, match="bid"):
        rule.realized([_option("A", "put", 95.0, 0.3, bid=-0.1)])


@pytest.mark.parametrize("kind, strike", [("put", 95.0), ("call", 105.0)])
def test_a_z_of_the_wrong_sign_refuses(kind, strike):
    """kappa = ln(K/S)/z must be positive: a z whose sign disagrees with the moneyness refuses."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    option = _option("A", kind, strike, 0.3)
    with pytest.raises(ValueError, match="wrong sign"):
        rule.included([dict(option, z=-option["z"])], {"A"})


def test_a_table_built_under_another_layout_refuses():
    other = copy.deepcopy(LAYOUT)
    other["columns"]["flagged"] = "in_cells_other"
    with pytest.raises(ValueError, match="another layout"):
        LandingRule({"layout": other}, _table())


def test_an_option_at_the_money_has_no_scale_and_is_excluded_and_counted():
    rule = LandingRule({"layout": LAYOUT}, _table())
    atm = _option("A", "call", 100.0, 0.5)
    kept, excluded = rule.included([atm], {"A"})
    assert kept == [] and excluded["zero_scale"] == 1


@pytest.mark.parametrize("change", [{"z": 0.0}, {"strike": 100.0}])
def test_a_zero_z_off_the_money_or_a_money_strike_with_nonzero_z_refuses(change):
    rule = LandingRule({"layout": LAYOUT}, _table())
    bad = dict(_option("A", "put", 95.0, 0.3), **change)
    with pytest.raises(ValueError, match="inconsistent"):
        rule.included([bad], {"A"})


def test_only_flagged_options_enter_a_snapshot_and_an_unflagged_one_never_reaches_the_landing_rule():
    picker = _picker()
    snap = {"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21", "dte": 18}
    flagged = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-03-01", expiry="2021-03-19")
    unflagged = dict(flagged, strike=90.0, in_cells=0)
    assert picker.rows(snap, [flagged, unflagged]) == [flagged]
    with pytest.raises(ValueError, match="flag"):
        picker.rows(snap, [dict(flagged, in_cells=None)])
    rule = LandingRule({"layout": LAYOUT}, _table())
    with pytest.raises(ValueError, match="flag"):
        rule.included([_option("A", "put", 95.0, 0.3), dict(_option("A", "put", 90.0, 0.3), in_cells=0)], {"A"})


# -- snapshots ---------------------------------------------------------------------------------------------------


def _picker(**over):
    params = {"layout": LAYOUT, "ranges": RANGES, "session_start": "2021-01-01", "session_before": "2022-01-01",
              "outcome_bound": "2022-01-01", **over}
    return SnapshotPicker(params)


def _weekdays(first, last, skip=()):
    day, out = date.fromisoformat(first), []
    while day <= date.fromisoformat(last):
        if day.weekday() < 5 and day.isoformat() not in skip:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def test_the_snapshot_is_the_first_session_in_range():
    calendar = _weekdays("2020-10-01", "2021-12-31", skip={"2021-02-26"})
    picks = {(p["expiry"], p["range"]): p for p in _picker().pick(calendar, ["2021-03-19"])}
    # 15-21: dte in (14, 21]; 2021-02-26 (21 days) is not a session, so 2021-03-01 (18 days) is first
    assert picks[("2021-03-19", "15-21")]["session"] == "2021-03-01"
    assert picks[("2021-03-19", "15-21")]["dte"] == 18
    assert picks[("2021-03-19", "8-14")]["session"] == "2021-03-05"
    assert picks[("2021-03-19", "22-35")]["session"] == "2021-02-12"
    assert picks[("2021-03-19", "36-60")]["session"] == "2021-01-18"


def test_a_snapshot_belongs_to_the_year_of_its_session():
    calendar = _weekdays("2020-10-01", "2021-12-31", skip={"2021-01-01"})
    picks = {p["range"]: p["session"] for p in _picker().pick(calendar, ["2021-01-15"])}
    assert "36-60" not in picks and "22-35" not in picks   # their first sessions fall in 2020
    assert picks["8-14"] == "2021-01-04"


def test_a_calendar_that_starts_inside_a_window_refuses():
    with pytest.raises(ValueError, match="calendar"):
        _picker().pick(_weekdays("2021-01-04", "2021-12-31"), ["2021-02-19"])


@pytest.mark.parametrize("calendar_end, expiry", [("2022-01-03", "2021-12-17"), ("2021-12-31", "2022-01-21")])
def test_nothing_at_or_past_the_outcome_bound_is_accepted(calendar_end, expiry):
    with pytest.raises(ValueError, match="outcome_bound"):
        _picker().pick(_weekdays("2020-10-01", calendar_end), [expiry])


def test_the_outcome_bound_itself_is_refused():
    """Half-open: a day equal to outcome_bound is already past it (2022-01-03 is a Monday)."""
    picker = _picker(outcome_bound="2022-01-03")
    picker.pick(_weekdays("2020-10-01", "2021-12-31"), ["2021-12-31"])
    with pytest.raises(ValueError, match="outcome_bound"):
        picker.pick(_weekdays("2020-10-01", "2022-01-03"), ["2021-12-17"])
    with pytest.raises(ValueError, match="outcome_bound"):
        picker.pick(_weekdays("2020-10-01", "2021-12-31"), ["2022-01-03"])
    snap = {"session": "2021-12-20", "expiry": "2021-12-31", "range": "8-14", "dte": 11}
    row = _option("A", "put", 95.0, 0.3, rng="8-14", session="2021-12-20", expiry="2021-12-31")
    assert picker.rows(snap, [row]) == [row]
    with pytest.raises(ValueError, match="outcome_bound"):
        picker.rows(snap, [dict(row, expiry="2022-01-03")])


def test_a_range_holds_its_upper_edge_and_not_its_lower_edge():
    """lo < dte <= hi: with no session 15 to 21 days out, the first session at 14 days is not a 15-21 snapshot."""
    calendar = _weekdays("2020-10-01", "2021-12-31",
                         skip={"2021-02-26", "2021-03-01", "2021-03-02", "2021-03-03", "2021-03-04"})
    picks = {(p["expiry"], p["range"]): p for p in _picker().pick(calendar, ["2021-03-19"])}
    assert ("2021-03-19", "15-21") not in picks
    assert picks[("2021-03-19", "8-14")] == {"session": "2021-03-05", "expiry": "2021-03-19", "range": "8-14",
                                              "dte": 14}
    picker = _picker()
    at_hi = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-02-26", expiry="2021-03-19")
    assert picker.rows({"session": "2021-02-26", "expiry": "2021-03-19", "range": "15-21"}, [at_hi]) == [at_hi]
    at_lo = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-03-05", expiry="2021-03-19")
    with pytest.raises(ValueError, match="range"):
        picker.rows({"session": "2021-03-05", "expiry": "2021-03-19", "range": "15-21"}, [at_lo])


def test_an_expiry_whose_range_window_starts_after_the_calendar_ends_is_not_picked():
    """A range whose first day lies past the calendar's last session has no snapshot yet; the others do."""
    picks = _picker().pick(_weekdays("2020-10-01", "2021-03-01"), ["2021-03-19"])
    assert {p["range"]: p["session"] for p in picks} == {"36-60": "2021-01-18", "22-35": "2021-02-12",
                                                         "15-21": "2021-02-26"}


@pytest.mark.parametrize("calendar", [["2020-10-01", "2020-10-01"], ["2020-10-02", "2020-10-01"], []])
def test_a_calendar_that_is_not_strictly_increasing_refuses(calendar):
    with pytest.raises(ValueError, match="strictly increasing"):
        _picker().pick(calendar, ["2021-03-19"])


@pytest.mark.parametrize("over", [{"session_start": "2022-01-01"}, {"session_start": "2022-02-01"},
                                  {"outcome_bound": "2021-12-01"}])
def test_the_session_window_must_lie_before_the_outcome_bound(over):
    with pytest.raises(ValueError, match="session_start < session_before <= outcome_bound"):
        _picker(**over)


@pytest.mark.parametrize("dte", [18.5, "18", None])
def test_a_snapshot_row_with_days_that_are_not_whole_refuses(dte):
    snap = {"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21", "dte": 18}
    row = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-03-01", expiry="2021-03-19")
    with pytest.raises(ValueError, match="declared range"):
        _picker().rows(snap, [dict(row, actual_calendar_dte=dte)])


def test_the_truncated_tail_of_the_year_is_reported_per_range():
    """Expiries at or past outcome_bound are never picked: from outcome_bound - hi on, a range's snapshots are short."""
    assert _picker().truncation() == {"8-14": "2021-12-18", "15-21": "2021-12-11", "22-35": "2021-11-27",
                                      "36-60": "2021-11-02"}
    late = _picker(outcome_bound="2023-06-01")         # no range reaches back into the year: nothing truncated
    assert late.truncation() == {label: None for label in RANGES}
    clipped = _picker(session_start="2021-12-15")       # a window that starts later clips to its first day
    assert clipped.truncation() == {"8-14": "2021-12-18", "15-21": "2021-12-15", "22-35": "2021-12-15",
                                    "36-60": "2021-12-15"}


def test_snapshot_rows_are_its_session_and_expiry_and_must_carry_its_range():
    picker = _picker()
    snap = {"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21", "dte": 18}
    good = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-03-01", expiry="2021-03-19")
    other = _option("A", "put", 95.0, 0.3, rng="15-21", session="2021-03-02", expiry="2021-03-19")
    assert picker.rows(snap, [good, other]) == [good]
    wrong = dict(good, db="22-35")
    with pytest.raises(ValueError, match="range"):
        picker.rows(snap, [wrong])
    late = dict(good, expiry="2022-01-21", quote_date="2021-12-30")
    with pytest.raises(ValueError, match="outcome_bound"):
        picker.rows(snap, [late])


def test_overlapping_or_reversed_ranges_refuse():
    with pytest.raises(ValueError, match="ranges"):
        _picker(ranges={"a": [0, 14], "b": [10, 21]})
    with pytest.raises(ValueError, match="ranges"):
        _picker(ranges={"a": [14, 14]})
    with pytest.raises(ValueError, match="pooled"):
        _picker(ranges={"all": [0, 14]})


# -- the join ---------------------------------------------------------------------------------------------------

DAY_MS = 86_400_000


def _dataset_rows():
    """Two symbols, three sessions, two expiries, two strikes per type; one row has a null feature."""
    rows = []
    for sym, spot in (("A", 100.0), ("B", 50.0)):
        for day in ("2021-03-01", "2021-03-02", "2021-03-03"):
            for expiry in ("2021-03-19", "2021-04-16"):
                for kind, strikes in (("put", (0.9, 0.95)), ("call", (1.05, 1.1))):
                    for m in strikes:
                        rows.append({"symbol": sym, "quote_date": day, "expiry": expiry, "type": kind,
                                     "strike": spot * m, "spot": spot, "z": math.log(m) / 0.1,
                                     "f": 1.0, "itm": 0, "ST": spot})
    rows[5]["f"] = None
    return rows


STORE_SCHEMA = pa.schema([("symbol", pa.string()), ("quote_date", pa.string()), ("expiry", pa.string()),
                          ("type", pa.string()), ("strike", pa.float64()), ("spot", pa.float64()),
                          ("z", pa.float64()), ("f", pa.float64()), ("itm", pa.int8()), ("ST", pa.float64())])


def _store(tmp_path, rows, schema=STORE_SCHEMA):
    archive = tmp_path / "archive"
    members = {}
    for sym in ("A", "B"):
        folder = archive / f"symbol={sym}"
        folder.mkdir(parents=True)
        part = [r for r in rows if r["symbol"] == sym]
        pq.write_table(pa.table({n: [r[n] for r in part] for n in schema.names}, schema=schema),
                       folder / "part-0.parquet")
        members[sym] = str(folder / "part-0.parquet")
    ticks = itertools.count()
    start = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    patch = pytest.MonkeyPatch()
    patch.setattr(acquire_module, "utc_now",
                  lambda: (start + timedelta(seconds=next(ticks))).isoformat(timespec="seconds"))
    try:
        root = OnboardingRoot.create(str(tmp_path / "ob"))
        registry = root.registry()
        version = registry.register("source_config", {
            "name": "ds", "catalog_source": "ds", "connector": "localblobs",
            "config": {"path": str(archive), "as_of": "2026-01-01T00:00:00+00:00"}}, origin="test")
        registry.transition(version, "active", origin="test")
        run_acquisition(root, registry, "ds", "files", "backfill")
    finally:
        patch.undo()
    names = ("symbol", "quote_date", "expiry", "type", "z", "f", "itm")
    source = {"root": root.root, "source": "ds", "stream": "files",
              "snapshot": payload_files(root.root, "ds", "files")["manifest_sha256"],
              "include": ["symbol=*/part-0.parquet"], "columns": {n: n for n in names},
              "read_bounds": {"quote_date": {"end_before": "2024-01-01"}, "expiry": {"end_before": "2024-01-01"}}}
    node = TablePanelBuild("panel", {"sources": [source], "features": ["z", "f"], "label": "itm",
                                     "time": "quote_date", "keys": ["symbol", "expiry", "type"],
                                     "dates": ["quote_date", "expiry"], "missing": "drop",
                                     "root": str(tmp_path / "panels")})
    ctx = NodeContext(name="t", asof="2026-01-10", run_dir=str(tmp_path / "run"))
    return TablePanel.open(node.run(ctx, {})["panel"], verify=True), members


@pytest.fixture(scope="module")
def joined_world(tmp_path_factory):
    rows = _dataset_rows()
    panel, members = _store(tmp_path_factory.mktemp("join"), rows)
    kept = [r for r in rows if r["f"] is not None]
    return rows, kept, panel, members


def _join(**over):
    params = {"fields": ["symbol", "quote_date", "expiry", "type"], "member_field": "symbol", "match": "z",
              "columns": ["strike", "spot", "ST", "itm"],
              "read_bounds": {"quote_date": {"end_before": "2022-01-01"}, "expiry": {"end_before": "2022-01-01"}},
              "outcome_date": "expiry", **over}
    return PredictionJoin(params)


def test_the_outcome_date_must_be_projected_and_bounded():
    """Carrying ST or itm decodes outcomes dated by the expiry: it must be read under a bound."""
    with pytest.raises(ValueError, match="outcome_date"):
        _join(fields=["symbol", "quote_date", "type"], columns=["strike", "ST", "itm"],
              read_bounds={"quote_date": {"end_before": "2022-01-01"}})
    with pytest.raises(ValueError, match="outcome_date"):
        _join(fields=["symbol", "quote_date", "type"], columns=["expiry", "strike", "ST", "itm"],
              read_bounds={"quote_date": {"end_before": "2022-01-01"}})
    with pytest.raises(ValueError, match="outcome_date"):
        _join(outcome_date=None)
    with pytest.raises(ValueError, match="missing"):
        PredictionJoin({"fields": ["symbol", "quote_date"], "member_field": "symbol", "match": "z", "columns": ["ST"],
                        "read_bounds": {"quote_date": {"end_before": "2022-01-01"}}})
    _join(fields=["symbol", "quote_date", "type"], columns=["expiry", "strike", "ST", "itm"])


def _predictions(kept, rows):
    return [{"row": i, "symbol": kept[i]["symbol"], "quote_date": kept[i]["quote_date"],
             "expiry": kept[i]["expiry"], "type": kept[i]["type"], "prediction": 0.1 + 0.01 * i}
            for i in rows]


#: The predictions file's columns (configs/source-store-itm-forecast-predictions-v20261211.json).
PREDICTION_COLUMNS = ("row", "quote_date", "expiry", "symbol", "type", "db", "expiry_week", "in_cells_2020",
                      "in_cells_2021", "in_cells_2022", "in_cells_2023", "itm", "prediction", "p_flat", "p_smile",
                      "logit_flat", "logit_smile")
#: The ITM dataset columns the year's layout and join name, beside the panel's keys and features.
DATASET_SCHEMA = pa.schema([*STORE_SCHEMA, ("bid", pa.float64()), ("growth", pa.float64()),
                            ("seller_loss", pa.int8()), ("zb", pa.float64()), ("actual_calendar_dte", pa.int64()),
                            ("db", pa.string()), ("in_cells_2021", pa.int8())])


def test_the_year_s_join_carries_every_layout_column_onto_a_joined_row(tmp_path):
    """The per-year JSON's join and layout over the real predictions schema: LandingRule finds every role."""
    from index_options.joint_runs import JointRunPlan
    plan_doc = json.loads((CHILD_CONFIGS / "joint-scenarios-w2021.json").read_text())
    plan = JointRunPlan(plan_doc)
    rows = [dict(r, bid=0.4, growth=1.001, seller_loss=0, zb=0.75, db="36-60", in_cells_2021=1,
                 actual_calendar_dte=_days(r["quote_date"], r["expiry"])) for r in _dataset_rows()]
    panel, members = _store(tmp_path, rows, DATASET_SCHEMA)
    kept = [r for r in rows if r["f"] is not None]
    predictions = [{**{name: kept[i].get(name) for name in PREDICTION_COLUMNS if name in kept[i]}, "row": i,
                    "expiry_week": 1, "in_cells_2020": 0, "in_cells_2022": 0, "in_cells_2023": 0,
                    "prediction": 0.2, "p_flat": 0.18, "p_smile": 0.19, "logit_flat": -1.516,
                    "logit_smile": -1.45} for i in (0, 7, len(kept) - 1)]
    assert all(set(p) == set(PREDICTION_COLUMNS) for p in predictions)
    out = PredictionJoin(plan.consumer_params()["join"]).join(predictions, panel, members, expected=3)
    layout = plan.consumer_params()["landing"]["layout"]["columns"]
    for joined, i in zip(out, (0, 7, len(kept) - 1)):
        assert set(layout.values()) <= set(joined), sorted(set(layout.values()) - set(joined))
        assert joined["z"] == kept[i]["z"] and type(joined["z"]) is float
    LandingRule(plan.consumer_params()["landing"], plan.consumers()["depth"]).layout.scale(out[0])


def test_the_panel_row_joins_the_exact_dataset_row_past_a_dropped_row(joined_world):
    rows, kept, panel, members = joined_world
    picks = [0, 4, 5, 6, 30, len(kept) - 1]
    out = _join().join(_predictions(kept, picks), panel, members, expected=len(picks))
    assert [o["row"] for o in out] == picks
    for o, i in zip(out, picks):
        assert o["strike"] == kept[i]["strike"] and o["spot"] == kept[i]["spot"]
        assert o["prediction"] == pytest.approx(0.1 + 0.01 * i)


def test_a_prediction_that_disagrees_with_its_panel_row_refuses(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [3, 7])
    preds[1]["type"] = "call" if preds[1]["type"] == "put" else "put"
    with pytest.raises(ValueError, match="mismatch"):
        _join().join(preds, panel, members, expected=len(preds))


def test_a_duplicate_prediction_row_refuses(joined_world):
    rows, kept, panel, members = joined_world
    with pytest.raises(ValueError, match="duplicate"):
        _join().join(_predictions(kept, [3, 3]), panel, members, expected=2)


def test_a_prediction_count_other_than_the_manifest_refuses(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [3, 7, 9])
    assert len(_join().join(preds, panel, members, expected=3)) == 3
    for expected in (2, 4):
        with pytest.raises(ValueError, match="manifest"):
            _join().join(preds, panel, members, expected=expected)
    with pytest.raises(ValueError, match="manifest"):
        _join().join(preds, panel, members, expected=True)


def test_a_row_the_panel_does_not_hold_refuses(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [3])
    preds[0]["row"] = len(kept)
    with pytest.raises(ValueError, match="panel holds"):
        _join().join(preds, panel, members, expected=len(preds))


def test_no_dataset_match_refuses(joined_world, tmp_path):
    rows, kept, panel, members = joined_world
    target = kept[10]
    part = [r for r in rows if r["symbol"] == target["symbol"] and r is not target]
    schema = pq.read_schema(members[target["symbol"]])
    path = tmp_path / "short.parquet"
    pq.write_table(pa.table({n: [r[n] for r in part] for n in schema.names}, schema=schema), path)
    with pytest.raises(ValueError, match="no dataset row"):
        _join().join(_predictions(kept, [10]), panel, {**members, target["symbol"]: str(path)},
                     expected=1)


def test_a_duplicate_dataset_key_refuses(joined_world, tmp_path):
    rows, kept, panel, members = joined_world
    target = kept[10]
    part = [r for r in rows if r["symbol"] == target["symbol"]] + [dict(target, strike=-1.0)]
    schema = pq.read_schema(members[target["symbol"]])
    path = tmp_path / "dup.parquet"
    pq.write_table(pa.table({n: [r[n] for r in part] for n in schema.names}, schema=schema), path)
    with pytest.raises(ValueError, match="duplicate"):
        _join().join(_predictions(kept, [10]), panel, {**members, target["symbol"]: str(path)},
                     expected=1)


def test_a_carried_column_that_disagrees_with_the_prediction_refuses(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [2])
    preds[0]["itm"] = 1
    with pytest.raises(ValueError, match="mismatch"):
        _join().join(preds, panel, members, expected=len(preds))


def test_a_member_the_join_was_not_given_refuses(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [0, len(kept) - 1])          # one row of A, one of B
    with pytest.raises(ValueError, match="no dataset member"):
        _join().join(preds, panel, {"A": members["A"]}, expected=len(preds))


def test_a_dataset_row_with_a_null_match_value_is_skipped(joined_world, tmp_path):
    """A member row whose match value is null (a row the panel dropped) is never taken, even on the target's fields."""
    rows, kept, panel, members = joined_world
    target = kept[10]
    part = [r for r in rows if r["symbol"] == target["symbol"]] + [dict(target, z=None, strike=-1.0)]
    schema = pq.read_schema(members[target["symbol"]])
    path = tmp_path / "null-match.parquet"
    pq.write_table(pa.table({n: [r[n] for r in part] for n in schema.names}, schema=schema), path)
    (out,) = _join().join(_predictions(kept, [10]), panel, {**members, target["symbol"]: str(path)}, expected=1)
    assert out["strike"] == target["strike"]


def test_the_join_reads_nothing_past_its_bounds(joined_world):
    rows, kept, panel, members = joined_world
    with pytest.raises(ValueError, match="2024-01-01"):
        _join(read_bounds={"quote_date": {"end_before": "2024-02-01"}, "expiry": {"end_before": "2022-01-01"}})
    with pytest.raises(ValueError, match="read_bounds"):
        _join(read_bounds={"expiry": {"end_before": "2022-01-01"}}).join(_predictions(kept, [1]), panel, members,
                                                                                  expected=1)
    preds = _predictions(kept, [1])
    with pytest.raises(ValueError, match="read_bounds"):
        _join(read_bounds={"quote_date": {"end_before": "2021-03-01"},
                           "expiry": {"end_before": "2022-01-01"}}).join(preds, panel, members, expected=len(preds))


def test_a_carried_date_column_without_a_bound_refuses_before_any_row_is_read(joined_world, monkeypatch):
    rows, kept, panel, members = joined_world
    from dskit.pipeline.libs import parquet as pack
    monkeypatch.setattr(pack.DateBoundedParquet, "read", lambda self: pytest.fail("decoded an unbounded date"))
    # outcome_date names quote_date here so construction passes and the read-time guard is the one tested
    join = _join(fields=["symbol", "quote_date", "type"], columns=["expiry", "strike"],
                 read_bounds={"quote_date": {"end_before": "2022-01-01"}}, outcome_date="quote_date")
    preds = [{k: v for k, v in p.items() if k != "expiry"} for p in _predictions(kept, [1])]
    with pytest.raises(ValueError, match="expiry"):
        join.join(preds, panel, members, expected=len(preds))
    with pytest.raises(ValueError, match="read_bounds"):
        _join(read_bounds={"quote_date": {"end_before": "2022-01-01"}, "expiry": {"end_before": "2022-01-01"},
                           "settle": {"end_before": "2022-01-01"}})


# -- scores ---------------------------------------------------------------------------------------------------


def _scores(**over):
    params = {"arms": ["t", "gaussian", "independence"], "comparisons": [["t", "gaussian"], ["t", "independence"]],
              "pit_bins": 10, "n_boot": 199, "seed": 7, "alpha_family": 0.1, "resolution_factor": 1,
              "loss_intervals": None, "unit": "month", **over}
    return SnapshotScores(params)


def _fill(scores, months=10, per_month=2, seed=0):
    rng = np.random.default_rng(seed)
    for m in range(months):
        for k in range(per_month):
            session = f"2021-{m + 1:02d}-{5 + k:02d}"
            sim = {arm: {"count": rng.poisson(2.0 + i, 300).astype(float), "loss": rng.normal(i, 1.0, 300)}
                   for i, arm in enumerate(("t", "gaussian", "independence"))}
            scores.add({"session": session, "expiry": f"2021-{m + 2:02d}-19", "range": "22-35"},
                       sim, {"count": float(rng.poisson(2.0)), "loss": float(rng.normal())})
    return scores


def test_each_snapshot_is_scored_by_crps_and_pit_of_the_simulated_draws():
    scores = _scores()
    sim = {"t": {"count": np.array([0.0, 1.0, 2.0, 2.0]), "loss": np.array([-1.0, 0.5, 2.0, 3.0])},
           "gaussian": {"count": np.array([0.0, 0.0, 1.0, 3.0]), "loss": np.array([0.0, 0.1, 0.2, 0.3])},
           "independence": {"count": np.array([1.0, 1.0, 1.0, 1.0]), "loss": np.array([1.0, 1.0, 1.0, 1.0])}}
    scores.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, {"count": 2.0, "loss": 0.4})
    (row,) = scores.rows
    again = _scores()
    again.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, {"count": 2.0, "loss": 0.4})
    for measure, y in (("count", 2.0), ("loss", 0.4)):
        v = row["v"][measure]                     # one seeded uniform per snapshot and measure, shared by the arms
        assert 0 < v < 1
        for arm in sim:
            dist = SampleDistribution(sim[arm][measure].tolist())
            assert row["scores"][arm][measure]["crps"] == pytest.approx(Crps().score(dist, y))
            assert row["scores"][arm][measure]["pit"] == pytest.approx(dist.randomized_pit(y, v))
            assert "twcrps" not in row["scores"][arm][measure]
    assert again.rows == scores.rows               # the declared seed fixes every PIT
    other = _scores(seed=8)
    other.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, {"count": 2.0, "loss": 0.4})
    assert other.rows[0]["v"] != row["v"]


def test_a_discrete_count_drawn_from_the_simulated_law_is_not_rejected_as_miscalibrated():
    scores = _scores(arms=["t", "gaussian"], comparisons=[["t", "gaussian"]])
    rng = np.random.default_rng(2)
    for i in range(300):
        draws = rng.poisson(3.0, 2000).astype(float)
        session = (date(2021, 1, 4) + timedelta(days=i)).isoformat()
        y = float(rng.poisson(3.0))
        scores.add({"session": session, "expiry": "2022-06-17", "range": "22-35"},
                   {arm: {"count": draws, "loss": -draws} for arm in ("t", "gaussian")}, {"count": y, "loss": -y})
    block = scores.summary()["all"]["all"]["calibration"]["t"]
    for measure in ("count", "loss"):
        assert block[measure]["pit_ks"]["pvalue"] > 0.01
        assert block[measure]["berkowitz"]["pvalue"] > 0.01


def test_threshold_weighted_crps_runs_only_when_intervals_are_declared():
    scores = _scores(loss_intervals=[[1.0, 10.0]])
    sim = {arm: {"count": np.array([0.0, 1.0]), "loss": np.array([0.0, 2.0])} for arm in ("t", "gaussian", "independence")}
    scores.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, {"count": 1.0, "loss": 1.5})
    got = scores.rows[0]["scores"]["t"]["loss"]["twcrps"]
    assert got == pytest.approx(ThresholdWeightedCrps([[1.0, 10.0]]).score(SampleDistribution([0.0, 2.0]), 1.5))


def test_the_summary_compares_arms_on_quote_month_sums_and_tests_pits_in_order():
    scores = _fill(_scores())
    summary = scores.summary()
    block = summary["all"]["all"]
    assert block["snapshots"] == 20
    pits = [r["scores"]["t"]["count"]["pit"] for r in sorted(scores.rows, key=lambda r: (r["session"], r["expiry"]))]
    assert block["calibration"]["t"]["count"]["berkowitz"] == BerkowitzTest().evaluate(pits)
    comparison = block["comparisons"]["count"]["t-gaussian"]
    sums = {}
    for r in scores.rows:
        sums[r["session"][:7]] = sums.get(r["session"][:7], 0.0) + (   # positive: the first arm scores lower
            r["scores"]["gaussian"]["count"]["crps"] - r["scores"]["t"]["count"]["crps"])
    assert comparison["n_units"] == 10
    assert comparison["mean"] == pytest.approx(sum(sums.values()) / 10)
    quarterly = _fill(_scores(unit="quarter"), months=10).summary()["all"]["all"]["comparisons"]["count"]["t-gaussian"]
    assert quarterly["n_units"] == 4 and quarterly["p_value"] is None   # 2021Q1..Q4: too few units for a test
    with pytest.raises(ValueError, match="unit"):
        _scores(unit="week")


def test_too_few_units_report_no_test_rather_than_a_number():
    summary = _fill(_scores(), months=5).summary()
    comparison = summary["all"]["all"]["comparisons"]["loss"]["t-gaussian"]
    assert comparison["p_value"] is None and "units" in comparison["reason"]
    assert comparison["mean"] is None and comparison["bound"] is None and comparison["rejects"] is None
    assert comparison["level"] == _scores().blocked.level and comparison["n_units"] == 5


def test_a_comparison_has_one_shape_whether_or_not_it_could_be_tested():
    tested = _fill(_scores()).summary()["all"]["all"]["comparisons"]["loss"]["t-gaussian"]
    untested = _fill(_scores(), months=5).summary()["all"]["all"]["comparisons"]["loss"]["t-gaussian"]
    assert tested["p_value"] is not None and tested["reason"] is None
    assert set(tested) == set(untested)


#: Three snapshots scored by hand. Draws are {0, 2} for t and {0, 4} for gaussian, in both measures; with
#: CRPS = E|X - y| - E|X - X'| / 2 and twCRPS = the integral over [1, 10] of (F(z) - 1{y <= z})^2:
#: snapshot -> (range, session, realized count, realized loss, {arm: (count crps, loss crps, loss twcrps)}).
HAND = {"s1": ("15-21", "2021-03-01", 1.0, 3.0, {"t": (0.5, 1.5, 1.25), "gaussian": (1.0, 1.0, 0.75)}),
        "s2": ("15-21", "2021-04-01", 5.0, 4.0, {"t": (3.5, 2.5, 2.25), "gaussian": (2.0, 1.0, 0.75)}),
        "s3": ("22-35", "2021-04-02", 0.0, -1.0, {"t": (0.5, 1.5, 0.25), "gaussian": (1.0, 2.0, 0.75)})}
HAND_DRAWS = {"t": np.array([0.0, 2.0]), "gaussian": np.array([0.0, 4.0])}
HAND_PERIODS = {"S0": ("2021-01-01", "2021-03-31"), "S1": ("2021-04-01", "2021-12-31")}


def test_the_summary_means_are_the_hand_scores_averaged_per_range_and_period():
    scores = _scores(arms=["t", "gaussian"], comparisons=[["t", "gaussian"]], loss_intervals=[[1.0, 10.0]])
    for rng, session, count, loss, _ in HAND.values():
        scores.add({"session": session, "expiry": "2021-05-21", "range": rng},
                   {arm: {"count": d, "loss": d} for arm, d in HAND_DRAWS.items()}, {"count": count, "loss": loss})
    for row, (_, _, _, _, hand) in zip(scores.rows, HAND.values()):   # the hand values are the module's scores
        for arm, (count_crps, loss_crps, loss_tw) in hand.items():
            got = row["scores"][arm]
            assert (got["count"]["crps"], got["loss"]["crps"], got["loss"]["twcrps"]) == pytest.approx(
                (count_crps, loss_crps, loss_tw), abs=1e-12)
    summary = scores.summary(HAND_PERIODS)
    for label in ("all", "15-21", "22-35"):
        for period in ("all", "S0", "S1"):
            members = [h for h in HAND.values() if label in ("all", h[0])
                       and (period == "all" or HAND_PERIODS[period][0] <= h[1] <= HAND_PERIODS[period][1])]
            mean = summary[label][period]["mean"]
            assert summary[label][period]["snapshots"] == len(members)
            for arm in HAND_DRAWS:
                expected = [sum(h[4][arm][k] for h in members) / len(members) if members else None for k in range(3)]
                got = [mean[arm]["count"]["crps"], mean[arm]["loss"]["crps"], mean[arm]["loss"]["twcrps"]]
                assert got == (pytest.approx(expected, abs=1e-12) if members else expected), (label, period, arm)
                assert set(mean[arm]["count"]) == {"crps"}
    assert summary["22-35"]["S0"]["snapshots"] == 0          # an empty block keeps every key, valued None
    assert summary["all"]["all"]["mean"]["t"]["loss"]["twcrps"] == pytest.approx((1.25 + 2.25 + 0.25) / 3)


def test_regime_periods_split_the_summary_with_inclusive_ends(tmp_path):
    doc = {"a": {"periods": {"S0": ["2021-01-01", "2021-03-31"], "S1": ["2021-04-01", "2021-12-31"]}}}
    path = tmp_path / "selection.json"
    path.write_text(json.dumps(doc))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    periods = SnapshotScores.load_periods(str(path), digest, "/a/periods")
    summary = _fill(_scores()).summary(periods)
    assert summary["all"]["S0"]["snapshots"] == 6 and summary["all"]["S1"]["snapshots"] == 14
    assert summary["22-35"]["all"]["snapshots"] == 20
    with pytest.raises(ValueError, match="sha256"):
        SnapshotScores.load_periods(str(path), "0" * 64, "/a/periods")
    with pytest.raises(ValueError, match="no key 'missing'"):
        SnapshotScores.load_periods(str(path), digest, "/a/missing")
    with pytest.raises(ValueError, match="pointer"):
        SnapshotScores.load_periods(str(path), digest, "a/periods")
    with pytest.raises(ValueError, match="object"):
        SnapshotScores.load_periods(str(path), digest, "/a/periods/S0")
    with pytest.raises(ValueError, match="all"):
        _fill(_scores()).summary({"all": ("2021-01-01", "2021-12-31")})


def test_a_period_holds_a_snapshot_on_its_first_day_and_on_its_last_day(tmp_path):
    """The _fill sessions are the 5th and 6th of each month: S0 ends on one, S1 starts on the other."""
    doc = {"periods": {"S0": ["2021-01-01", "2021-03-05"], "S1": ["2021-03-06", "2021-03-06"]}}
    path = tmp_path / "selection.json"
    path.write_text(json.dumps(doc))
    periods = SnapshotScores.load_periods(str(path), hashlib.sha256(path.read_bytes()).hexdigest(), "/periods")
    summary = _fill(_scores()).summary(periods)
    assert summary["all"]["S0"]["snapshots"] == 5 and summary["all"]["S1"]["snapshots"] == 1
    path.write_text(json.dumps({"periods": {"S0": ["2021-03-06", "2021-03-05"]}}))
    with pytest.raises(ValueError, match="ends before it starts"):
        SnapshotScores.load_periods(str(path), hashlib.sha256(path.read_bytes()).hexdigest(), "/periods")


def test_comparisons_that_repeat_a_key_refuse():
    with pytest.raises(ValueError, match="repeat"):
        _scores(comparisons=[["t", "gaussian"], ["t", "gaussian"]])


def test_a_repeated_snapshot_refuses_and_leaves_the_pit_stream_where_it_was():
    sim = {arm: {"count": np.array([0.0, 1.0]), "loss": np.array([0.0, 2.0])} for arm in ("t", "gaussian", "independence")}
    snap = {"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}
    scores, clean = _scores(), _scores()
    scores.add(snap, sim, {"count": 1.0, "loss": 1.5})
    clean.add(snap, sim, {"count": 1.0, "loss": 1.5})
    with pytest.raises(ValueError, match="already scored"):
        scores.add(dict(snap), sim, {"count": 0.0, "loss": 0.0})
    later = dict(snap, session="2021-03-02")
    scores.add(later, sim, {"count": 1.0, "loss": 1.5})
    clean.add(later, sim, {"count": 1.0, "loss": 1.5})
    assert scores.rows == clean.rows


def test_an_empty_snapshot_is_counted_not_scored():
    scores = _fill(_scores())
    before = scores.summary()["all"]["all"]
    snap = {"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}
    scores.add_empty(snap)
    summary = scores.summary()
    assert summary["all"]["all"]["snapshots_empty"] == 1 and before["snapshots_empty"] == 0
    assert summary["all"]["all"]["snapshots"] == before["snapshots"]
    assert summary["all"]["all"]["mean"] == before["mean"]
    assert (summary["15-21"]["all"]["snapshots"], summary["15-21"]["all"]["snapshots_empty"]) == (0, 1)
    sim = {arm: {"count": np.array([0.0, 1.0]), "loss": np.array([0.0, 2.0])} for arm in ("t", "gaussian", "independence")}
    with pytest.raises(ValueError, match="already"):
        scores.add(snap, sim, {"count": 1.0, "loss": 1.5})
    with pytest.raises(ValueError, match="already"):
        scores.add_empty(dict(snap))
    with pytest.raises(ValueError, match="already"):
        scores.add_empty({"session": "2021-01-05", "expiry": "2021-02-19", "range": "22-35"})   # scored by _fill


def test_an_arm_that_is_not_declared_refuses():
    with pytest.raises(ValueError, match="arms"):
        _scores().add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"},
                      {"t": {"count": np.zeros(2), "loss": np.zeros(2)}}, {"count": 0.0, "loss": 0.0})


# -- pairs by rho group ----------------------------------------------------------------------------------------


PAIR_COORDS = ["A", "B", "C", "D"]
#: Upper-triangle rho 0.1 .. 0.6; its tercile edges (statistics.quantiles, exclusive) are 0.2333 and 0.4667,
#: so AB and AC are group 0, AD and BC group 1, BD and CD group 2.
PAIR_RHO = [[1.0, 0.1, 0.2, 0.3], [0.1, 1.0, 0.4, 0.5], [0.2, 0.4, 1.0, 0.6], [0.3, 0.5, 0.6, 1.0]]
#: Three snapshots: simulated in the money per scenario (four scenarios), and realized in the money.
PAIR_SNAPSHOTS = [
    ({"A": [1, 1, 0, 0], "B": [1, 0, 0, 1], "C": [0, 0, 1, 1]}, {"A": True, "B": True, "C": False}),
    ({"A": [1, 1, 1, 0], "B": [1, 1, 0, 0], "D": [0, 1, 1, 1]}, {"A": False, "B": True, "D": True}),
    ({"C": [1, 1, 0, 0], "D": [1, 0, 1, 0]}, {"C": True, "D": False})]


def _pair_snapshot(i):
    return {"session": f"2021-03-0{i + 1}", "expiry": "2021-03-19", "range": "15-21"}


def _filled_pairs():
    pairs = PairCoItm({"groups": 3}, PAIR_COORDS, np.array(PAIR_RHO))
    for i, (sim, real) in enumerate(PAIR_SNAPSHOTS):
        pairs.add(_pair_snapshot(i), {k: np.array(v, dtype=bool) for k, v in sim.items()}, real)
    return pairs


def test_every_pair_counts_its_snapshots_and_its_simulated_and_realized_co_itm():
    pairs = _filled_pairs()
    assert pairs.edges == pytest.approx([0.7 / 3, 1.4 / 3])
    # (snapshots, simulated, realized), read off PAIR_SNAPSHOTS by hand: AB is in two snapshots, realized once
    expected = {("A", "B"): (2, 0.25 + 0.5, 1), ("A", "C"): (1, 0.0, 0), ("A", "D"): (1, 0.5, 0),
                ("B", "C"): (1, 0.25, 0), ("B", "D"): (1, 0.25, 1), ("C", "D"): (1, 0.25, 0)}
    groups = {("A", "B"): 0, ("A", "C"): 0, ("A", "D"): 1, ("B", "C"): 1, ("B", "D"): 2, ("C", "D"): 2}
    rows = {(r["a"], r["b"]): r for r in pairs.pairs()}
    assert set(rows) == set(expected)
    for key, (snapshots, simulated, realized) in expected.items():
        row = rows[key]
        assert (row["snapshots"], row["realized"], row["group"]) == (snapshots, realized, groups[key])
        assert row["simulated"] == pytest.approx(simulated, abs=1e-12)
        assert row["rho"] == PAIR_RHO[PAIR_COORDS.index(key[0])][PAIR_COORDS.index(key[1])]


def test_the_rho_group_table_sums_its_pairs():
    summary = _filled_pairs().summary()
    assert summary["groups_collapsed"] is False and summary["edges"] == pytest.approx([0.7 / 3, 1.4 / 3])
    got = {g: (v["pairs"], v["pair_snapshots"], v["realized"]) for g, v in summary["groups"].items()}
    assert got == {"0": (2, 3, 1), "1": (2, 2, 0), "2": (2, 2, 1)}
    assert [summary["groups"][g]["simulated"] for g in ("0", "1", "2")] == pytest.approx([0.75, 0.75, 0.5])


def test_tied_rho_edges_are_reported_and_every_group_is_listed():
    """Zero links below the overlap rule tie at 0: the terciles collapse, which the summary says."""
    pairs = PairCoItm({"groups": 3}, ["A", "B", "C"], np.eye(3))
    pairs.add(_pair_snapshot(0), {"A": np.array([True]), "B": np.array([True]), "C": np.array([False])},
              {"A": True, "B": False, "C": False})
    summary = pairs.summary()
    assert summary["groups_collapsed"] is True
    assert {g: v["pairs"] for g, v in summary["groups"].items()} == {"0": 0, "1": 0, "2": 3}
    assert PairCoItm({"groups": 3}, ["A", "B"], np.eye(2)).summary()["groups_collapsed"] is True   # one pair


def test_a_repeated_pair_snapshot_refuses_and_counts_nothing():
    pairs = _filled_pairs()
    before = pairs.pairs()
    sim, real = PAIR_SNAPSHOTS[0]
    with pytest.raises(ValueError, match="already"):
        pairs.add(dict(_pair_snapshot(0)), {k: np.array(v, dtype=bool) for k, v in sim.items()}, real)
    assert pairs.pairs() == before
    with pytest.raises(ValueError, match="already"):   # a one-stock snapshot is remembered too
        pairs.add(_pair_snapshot(2), {"C": np.array([True])}, {"C": True})


def test_a_stock_outside_the_fitted_coordinates_refuses():
    pairs = PairCoItm({"groups": 3}, ["A", "B", "C"], np.eye(3))
    with pytest.raises(ValueError, match="coordinates"):
        pairs.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"},
                  {"Z": np.array([True])}, {"Z": True})


def test_simulated_and_realized_must_name_the_same_stocks():
    pairs = PairCoItm({"groups": 3}, ["A", "B", "C"], np.eye(3))
    with pytest.raises(ValueError, match="same stocks"):
        pairs.add(_pair_snapshot(0), {"A": np.array([True]), "B": np.array([True])}, {"A": True, "C": True})


@pytest.mark.parametrize("rho", [[[1.0, 0.2, 0.0], [0.3, 1.0, 0.0], [0.0, 0.0, 1.0]],
                                 [[1.0, float("nan"), 0.0], [float("nan"), 1.0, 0.0], [0.0, 0.0, 1.0]],
                                 [[1.0, float("inf"), 0.0], [float("inf"), 1.0, 0.0], [0.0, 0.0, 1.0]],
                                 [[1.0, 0.0], [0.0, 1.0]]])
def test_a_fitted_rho_that_is_not_finite_symmetric_and_square_refuses(rho):
    with pytest.raises(ValueError, match="finite symmetric"):
        PairCoItm({"groups": 3}, ["A", "B", "C"], np.array(rho))


def test_unknown_params_and_layout_roles_refuse():
    with pytest.raises(ValueError, match="unknown"):
        LandingRule({"layout": LAYOUT, "extra": 1}, _table())
    bad = copy.deepcopy(LAYOUT)
    bad["columns"]["nonsense"] = "x"
    with pytest.raises(ValueError, match="role"):
        LandingRule({"layout": bad}, _table())
    gone = copy.deepcopy(LAYOUT)
    del gone["columns"]["prob"]
    with pytest.raises(ValueError, match="prob"):
        LandingRule({"layout": gone}, _table())


# -- clauses pinned after mutation review ----------------------------------------------------------------------


def test_a_session_on_session_start_is_kept_and_one_on_session_before_is_not():
    """The year is [session_start, session_before): both edges fall on a picked session here."""
    calendar = _weekdays("2020-10-01", "2021-12-31", skip={"2021-02-26"})
    on_start = {p["range"]: p["session"] for p in _picker(session_start="2021-03-01").pick(calendar, ["2021-03-19"])}
    assert on_start == {"15-21": "2021-03-01", "8-14": "2021-03-05"}
    on_before = {p["range"]: p["session"] for p in _picker(session_before="2021-03-01").pick(calendar, ["2021-03-19"])}
    assert on_before == {"36-60": "2021-01-18", "22-35": "2021-02-12"}


@pytest.mark.parametrize("over", [{"outcome_bound": "2024-01-02"},
                                  {"session_before": "2024-01-02", "outcome_bound": "2024-01-02"}])
def test_a_picker_bound_past_the_development_seal_refuses(over):
    with pytest.raises(ValueError, match="2024-01-01"):
        _picker(**over)


def test_the_count_is_each_option_s_own_crossing_even_where_a_deeper_landing_pays_an_uncrossed_option():
    """A deep put's landing can pay a shallower-probability put that did not cross: count stays the crossings."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    book = [_option("A", "put", 95.0, 0.4), _option("A", "put", 90.0, 0.01)]
    out = rule.simulate(book, {"A": _grid(2_000)})
    assert out["disagree"] > 0
    assert out["count"].tolist() == out["crossed"].sum(axis=0).tolist()
    assert out["count"].tolist() != (out["payoff"] > 0).sum(axis=0).tolist()


def test_simulating_an_option_at_the_money_refuses_rather_than_failing_on_its_missing_scale():
    """included() drops it as zero_scale; a caller that skips included() is refused with a ValueError."""
    rule = LandingRule({"layout": LAYOUT}, _table())
    with pytest.raises(ValueError, match="at the money"):
        rule.simulate([_option("A", "put", 100.0, 0.5)], {"A": _grid(10)})


def test_predictions_listed_out_of_row_order_join_their_own_rows(joined_world):
    rows, kept, panel, members = joined_world
    picks = [30, 0, len(kept) - 1, 6, 4]
    out = _join().join(_predictions(kept, picks), panel, members, expected=len(picks))
    assert [o["row"] for o in out] == picks
    for o, i in zip(out, picks):
        assert (o["strike"], o["spot"], o["ST"]) == (kept[i]["strike"], kept[i]["spot"], kept[i]["ST"])


def test_a_prediction_dated_before_a_read_bounds_start_refuses_and_one_on_it_joins(joined_world):
    rows, kept, panel, members = joined_world
    join = _join(read_bounds={"quote_date": {"start": "2021-03-02", "end_before": "2022-01-01"},
                              "expiry": {"end_before": "2022-01-01"}})
    first = [i for i, r in enumerate(kept) if r["quote_date"] == "2021-03-01"][0]
    on_start = [i for i, r in enumerate(kept) if r["quote_date"] == "2021-03-02"][0]
    with pytest.raises(ValueError, match="outside read_bounds"):
        join.join(_predictions(kept, [first]), panel, members, expected=1)
    (out,) = join.join(_predictions(kept, [on_start]), panel, members, expected=1)
    assert out["strike"] == kept[on_start]["strike"]


def test_a_prediction_holding_date_objects_joins_like_one_holding_iso_strings(joined_world):
    rows, kept, panel, members = joined_world
    preds = _predictions(kept, [3, 7])
    as_dates = [dict(p, quote_date=date.fromisoformat(p["quote_date"]), expiry=date.fromisoformat(p["expiry"]))
                for p in preds]
    plain = _join().join(preds, panel, members, expected=2)
    dated = _join().join(as_dates, panel, members, expected=2)
    assert [o["strike"] for o in dated] == [o["strike"] for o in plain] == [kept[3]["strike"], kept[7]["strike"]]


@pytest.mark.parametrize("measure", ["count", "loss"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), None, True])
def test_a_realized_value_that_is_not_a_finite_number_refuses(measure, value):
    sim = {arm: {"count": np.array([0.0, 1.0]), "loss": np.array([0.0, 2.0])} for arm in ("t", "gaussian", "independence")}
    realized = dict({"count": 1.0, "loss": 1.5}, **{measure: value})
    scores = _scores()
    with pytest.raises(ValueError, match=f"realized {measure}"):
        scores.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, realized)
    assert scores.rows == []


class _EdgeStream:
    """A stand-in for the PIT stream that answers one end of the requested integer range."""

    def __init__(self, top):
        self.top = top

    def integers(self, low, high):
        return high - 1 if self.top else low


@pytest.mark.parametrize("top", [True, False])
def test_the_pit_uniform_is_strictly_inside_zero_one_at_both_ends_of_its_draw(top):
    sim = {arm: {"count": np.array([0.0, 1.0]), "loss": np.array([0.0, 2.0])} for arm in ("t", "gaussian", "independence")}
    scores = _scores()
    scores._stream = _EdgeStream(top)
    scores.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim, {"count": 1.0, "loss": 1.5})
    for v in scores.rows[0]["v"].values():
        assert 0.0 < v < 1.0


@pytest.mark.parametrize("change, message", [
    (lambda layout: layout["columns"].__setitem__("bid", layout["columns"]["strike"]), "distinct"),
    (lambda layout: layout.__setitem__("call", layout["put"]), "distinct"),
    (lambda layout: layout.__setitem__("call", ""), "distinct")])
def test_a_layout_with_a_repeated_column_or_equal_type_labels_refuses(change, message):
    bad = copy.deepcopy(LAYOUT)
    change(bad)
    with pytest.raises(ValueError, match=message):
        LandingRule({"layout": bad}, _table())
