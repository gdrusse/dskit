"""The joint-scenario checks of ADR-0331 amendment 2 (Path A0014), on small synthetic books.

Every expected value is restated from the plain rows a test writes, never through the module.
"""

import copy
import hashlib
import itertools
import json
import math
from datetime import date, datetime, timedelta, timezone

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
RANGES = {"8-14": [0, 14], "15-21": [14, 21], "22-35": [21, 35], "36-60": [35, 60]}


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


def test_the_truncated_tail_of_the_year_is_reported_per_range():
    """Expiries at or past outcome_bound are never picked: from outcome_bound - hi on, a range's snapshots are short."""
    assert _picker().truncation() == {"8-14": "2021-12-18", "15-21": "2021-12-11", "22-35": "2021-11-27",
                                      "36-60": "2021-11-02"}
    late = _picker(outcome_bound="2023-06-01")         # no range reaches back into the year: nothing truncated
    assert late.truncation() == {label: None for label in RANGES}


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


def _store(tmp_path, rows):
    archive = tmp_path / "archive"
    schema = pa.schema([("symbol", pa.string()), ("quote_date", pa.string()), ("expiry", pa.string()),
                        ("type", pa.string()), ("strike", pa.float64()), ("spot", pa.float64()),
                        ("z", pa.float64()), ("f", pa.float64()), ("itm", pa.int8()), ("ST", pa.float64())])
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
    with pytest.raises(ValueError, match="all"):
        _fill(_scores()).summary({"all": ("2021-01-01", "2021-12-31")})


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


def test_pairs_are_grouped_by_terciles_of_fitted_rho_and_compared_with_their_simulated_frequency():
    coords = ["A", "B", "C", "D"]
    rho = np.array([[1.0, 0.1, 0.2, 0.3], [0.1, 1.0, 0.4, 0.5], [0.2, 0.4, 1.0, 0.6], [0.3, 0.5, 0.6, 1.0]])
    pairs = PairCoItm({"groups": 3}, coords, rho)
    upper = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    assert pairs.edges == pytest.approx(stats.quantile_edges(upper, 3))
    sim = {"A": np.array([True, True, False, False]), "B": np.array([True, False, False, True]),
           "C": np.array([False, False, False, False])}
    pairs.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"}, sim,
              {"A": True, "B": True, "C": False})
    rows = {(r["a"], r["b"]): r for r in pairs.pairs()}
    assert set(rows) == {("A", "B"), ("A", "C"), ("B", "C")}
    assert rows[("A", "B")]["simulated"] == pytest.approx(0.25) and rows[("A", "B")]["realized"] == 1
    assert rows[("A", "B")]["group"] == stats.quantile_bin(0.1, pairs.edges)
    summary = pairs.summary()
    group = summary[str(rows[("A", "B")]["group"])]
    assert group["pair_snapshots"] >= 1


def test_a_stock_outside_the_fitted_coordinates_refuses():
    pairs = PairCoItm({"groups": 3}, ["A", "B", "C"], np.eye(3))
    with pytest.raises(ValueError, match="coordinates"):
        pairs.add({"session": "2021-03-01", "expiry": "2021-03-19", "range": "15-21"},
                  {"Z": np.array([True])}, {"Z": True})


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
