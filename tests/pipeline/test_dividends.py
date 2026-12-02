"""Dated cash dividends known point in time, and the discrete-dividend forward (ADR-0336).

Every expected value is worked out by hand in the comment beside it; nothing
reads its expectation from the module under test.
"""

import math

import pytest

from dskit.pipeline import dividends as dv
from dskit.pipeline.base import ConfigError
from dskit.pipeline.dividends import DividendEvent, DividendSchedule, discrete_dividend_forward

ROWS = [
    # out of order on purpose: the schedule orders by (ex_date, symbol)
    {"symbol": "AAA", "ex_date": "2026-06-10", "pay_date": "2026-06-30", "amount": 1.0,
     "known_at": "2026-05-20"},
    {"symbol": "BBB", "ex_date": "2026-03-12", "pay_date": "2026-04-01", "amount": 0.5,
     "known_at": "2026-02-25"},
    {"symbol": "AAA", "ex_date": "2026-03-10", "pay_date": "2026-03-31", "amount": 1.0,
     "record_date": "2026-03-10", "known_at": "2026-02-20"},
]
# Mon 2026-03-02 .. Fri 2026-03-13, weekdays only
SESSIONS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06",
            "2026-03-09", "2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13"]


def test_all_exports():
    assert sorted(dv.__all__) == sorted(
        ["DividendEvent", "DividendSchedule", "canonical_date", "discrete_dividend_forward"])


# ---- events ---------------------------------------------------------------------------
def test_event_from_row_keeps_every_field():
    event = DividendEvent.from_row(ROWS[2])
    assert (event.symbol, event.ex_date, event.pay_date, event.amount, event.record_date,
            event.known_at, event.declaration_assumed) == (
        "AAA", "2026-03-10", "2026-03-31", 1.0, "2026-03-10", "2026-02-20", False)


@pytest.mark.parametrize("change,code", [
    ({"amount": None}, "dividend_amount_missing"),
    ({"amount": -0.01}, "dividend_amount_invalid"),
    ({"amount": float("nan")}, "dividend_amount_invalid"),
    ({"amount": True}, "dividend_amount_invalid"),
    ({"symbol": ""}, "dividend_symbol_invalid"),
    ({"symbol": 7}, "dividend_symbol_invalid"),
    ({"ex_date": "2026-3-10"}, "dividend_date_invalid"),
    ({"pay_date": "2026-02-30"}, "dividend_date_invalid"),
    ({"pay_date": 20260331}, "dividend_date_invalid"),
    ({"pay_date": "2026-03-09"}, "dividend_dates_out_of_order"),
    ({"record_date": "2026-03-09"}, "dividend_dates_out_of_order"),
    ({"record_date": "2026-04-01"}, "dividend_dates_out_of_order"),
    ({"known_at": 20260220}, "dividend_date_invalid"),
    ({"known_at": "2026-03-11"}, "dividend_declared_after_ex"),
])
def test_event_refuses_a_bad_field(change, code):
    with pytest.raises(ValueError, match=code):
        DividendEvent.from_row({**ROWS[2], **change})


def test_event_row_is_default_deny():
    with pytest.raises(ValueError, match="dividend_row_invalid"):
        DividendEvent.from_row({**ROWS[2], "currency": "USD"})
    with pytest.raises(ValueError, match="dividend_row_invalid"):
        DividendEvent.from_row({k: v for k, v in ROWS[2].items() if k != "pay_date"})
    with pytest.raises(ValueError, match="dividend_row_invalid"):
        DividendEvent.from_row(["AAA"])


def test_a_missing_amount_key_refuses_as_a_missing_amount():
    with pytest.raises(ValueError, match="dividend_amount_missing"):
        DividendEvent.from_row({k: v for k, v in ROWS[2].items() if k != "amount"})


def test_an_unannounced_pay_date_is_none_and_the_dates_still_order():
    # owner answer 2026-12-01 (1): pay_date None means "pay date not announced"
    event = DividendEvent.from_row({**ROWS[2], "pay_date": None})
    assert (event.ex_date, event.pay_date, event.record_date) == ("2026-03-10", None, "2026-03-10")
    with pytest.raises(ValueError, match="dividend_dates_out_of_order"):
        DividendEvent.from_row({**ROWS[2], "pay_date": None, "record_date": "2026-03-09"})


# ---- schedule: order, point in time, window ------------------------------------------
def test_schedule_orders_by_ex_date_then_symbol():
    schedule = DividendSchedule(ROWS)
    assert [(e.ex_date, e.symbol) for e in schedule.events] == [
        ("2026-03-10", "AAA"), ("2026-03-12", "BBB"), ("2026-06-10", "AAA")]


def test_schedule_refuses_a_duplicate_symbol_and_ex_date():
    with pytest.raises(ValueError, match="dividend_duplicate"):
        DividendSchedule(ROWS + [{**ROWS[2], "amount": 2.0}])


def test_known_returns_only_events_declared_by_asof():
    schedule = DividendSchedule(ROWS)
    assert schedule.known("2026-02-19") == ()
    assert [e.symbol for e in schedule.known("2026-02-20")] == ["AAA"]       # known_at <= asof
    assert [e.ex_date for e in schedule.known("2026-05-20")] == [
        "2026-03-10", "2026-03-12", "2026-06-10"]
    with pytest.raises(ValueError, match="dividend_date_invalid"):
        schedule.known("20260220")


def test_in_window_is_after_exclusive_through_inclusive_for_one_symbol():
    schedule = DividendSchedule(ROWS)
    assert [e.ex_date for e in schedule.in_window("AAA", "2026-03-09", "2026-06-10")] == [
        "2026-03-10", "2026-06-10"]
    assert [e.ex_date for e in schedule.in_window("AAA", "2026-03-10", "2026-06-09")] == []
    assert schedule.in_window("CCC", "2026-01-01", "2026-12-31") == ()
    with pytest.raises(ValueError, match="dividend_window_inverted"):
        schedule.in_window("AAA", "2026-06-10", "2026-03-10")


def test_present_value_discounts_known_cash_to_the_pay_date_act_365():
    schedule = DividendSchedule(ROWS)
    # asof 03-01: AAA 03-10 is known (02-20) and inside (03-01, 06-19]; AAA 06-10 is not yet
    # known (05-20). Paid 03-31, 30 days on: 1.0 * exp(-0.0365 * 30 / 365) = exp(-0.003).
    assert schedule.present_value("AAA", "2026-03-01", "2026-06-19", 0.0365) == pytest.approx(
        0.997004495503373, abs=1e-15)
    # asof 05-21: only AAA 06-10 remains, paid 06-30, 40 days on: exp(-0.004)
    assert schedule.present_value("AAA", "2026-05-21", "2026-06-19", 0.0365) == pytest.approx(
        0.9960079893439915, abs=1e-15)
    # rate 0: undiscounted sum; an ex-date on asof itself is already gone
    assert schedule.present_value("AAA", "2026-03-10", "2026-06-19", 0.0) == 0.0
    assert schedule.present_value("BBB", "2026-03-01", "2026-03-12", 0.0) == 0.5
    assert schedule.present_value("BBB", "2026-03-01", "2026-03-11", 0.0) == 0.0


def test_present_value_refuses_a_due_event_without_a_pay_date():
    rows = [dict(ROWS[0]), {**ROWS[2], "pay_date": None}]
    schedule = DividendSchedule(rows)
    with pytest.raises(ValueError, match="^dividend_pay_date_unknown: AAA ex 2026-03-10"):
        schedule.present_value("AAA", "2026-03-01", "2026-06-19", 0.0)
    # not due (ex-date already gone at asof 03-10): only AAA 06-10, known 05-20, is read
    assert schedule.present_value("AAA", "2026-05-21", "2026-06-19", 0.0) == 1.0
    assert schedule.in_window("AAA", "2026-03-09", "2026-03-10")[0].pay_date is None


@pytest.mark.parametrize("args,code", [
    (("AAA", "2026-03-01", "2026-02-28", 0.0), "dividend_window_inverted"),
    (("AAA", "2026-03-01", "2026-06-19", float("inf")), "dividend_rate_invalid"),
    (("AAA", "2026-03-01", "2026-06-19", True), "dividend_rate_invalid"),
    (("AAA", "2026-3-01", "2026-06-19", 0.0), "dividend_date_invalid"),
])
def test_present_value_refuses_bad_arguments(args, code):
    with pytest.raises(ValueError, match=code):
        DividendSchedule(ROWS).present_value(*args)


# ---- the declaration policy -----------------------------------------------------------
UNDECLARED = [{k: v for k, v in row.items() if k != "known_at"} for row in ROWS[1:]]


def test_a_source_without_declaration_dates_must_state_the_policy():
    with pytest.raises(ConfigError, match="declaration_policy_missing"):
        DividendSchedule(UNDECLARED, sessions=SESSIONS)


def test_the_policy_assumes_known_n_sessions_before_ex_and_flags_it():
    schedule = DividendSchedule(UNDECLARED, {"assume_known_sessions_before_ex": 2},
                                sessions=SESSIONS)
    aaa, bbb = schedule.events
    # AAA ex Tue 03-10: two sessions back is Fri 03-06; BBB ex Thu 03-12: Tue 03-10
    assert (aaa.known_at, aaa.declaration_assumed) == ("2026-03-06", True)
    assert (bbb.known_at, bbb.declaration_assumed) == ("2026-03-10", True)
    assert [e.symbol for e in schedule.known("2026-03-06")] == ["AAA"]
    zero = DividendSchedule(UNDECLARED, {"assume_known_sessions_before_ex": 0}, sessions=SESSIONS)
    assert zero.events[0].known_at == "2026-03-10"


def test_a_declared_date_wins_over_the_policy_and_is_not_flagged():
    schedule = DividendSchedule([ROWS[2], UNDECLARED[0]], {"assume_known_sessions_before_ex": 1},
                                sessions=SESSIONS)
    declared, assumed = schedule.events
    assert (declared.known_at, declared.declaration_assumed) == ("2026-02-20", False)
    assert (assumed.known_at, assumed.declaration_assumed) == ("2026-03-11", True)


def test_many_undeclared_events_are_each_placed_on_the_one_calendar():
    # Forty names, a year of weekday sessions: every undeclared event is placed exactly N sessions
    # back on the calendar, a declared one is untouched, whatever the input order.
    from datetime import date, timedelta
    days = [date(2025, 1, 1) + timedelta(days=k) for k in range(400)]
    sessions = [d.isoformat() for d in days if d.weekday() < 5][:252]
    rows = [{"symbol": f"N{i:02d}", "ex_date": sessions[k], "pay_date": sessions[min(k + 5, 251)],
             "amount": 0.1 * (i % 7)} for i in range(40) for k in range(9 + i % 11, 252, 37)]
    rows[3] = {**rows[3], "known_at": sessions[0]}
    rows.reverse()
    schedule = DividendSchedule(rows, {"assume_known_sessions_before_ex": 3}, sessions=sessions)
    index = {day: i for i, day in enumerate(sessions)}
    want = sorted(((r["ex_date"], r["symbol"], r.get("known_at") or sessions[index[r["ex_date"]] - 3],
                    "known_at" not in r) for r in rows))
    assert [(e.ex_date, e.symbol, e.known_at, e.declaration_assumed) for e in schedule.events] == want
    assert len(want) > 200 and sum(not w[3] for w in want) == 1


def test_the_first_unplaceable_event_in_input_order_is_the_one_named():
    later = {**UNDECLARED[0], "symbol": "CCC", "ex_date": "2026-03-07", "pay_date": "2026-03-31",
             "record_date": "2026-03-07"}
    earlier = {**later, "symbol": "DDD", "ex_date": "2026-03-08", "record_date": "2026-03-08"}
    with pytest.raises(ValueError, match="dividend_ex_not_a_session: CCC ex 2026-03-07"):
        DividendSchedule([*UNDECLARED, later, earlier], {"assume_known_sessions_before_ex": 1},
                         sessions=SESSIONS)
    with pytest.raises(ValueError, match="declaration_before_calendar: BBB ex 2026-03-12 needs 4"):
        DividendSchedule([ROWS[0], UNDECLARED[0], UNDECLARED[1]], {"assume_known_sessions_before_ex": 4},
                         sessions=SESSIONS[5:])


def test_the_policy_is_checked_before_the_calendar_and_the_calendar_only_when_needed():
    with pytest.raises(ConfigError, match="declaration_policy_missing: AAA ex 2026-03-10"):
        DividendSchedule([ROWS[1], UNDECLARED[1], UNDECLARED[0]], sessions=["not", "a calendar"])
    declared = DividendSchedule(ROWS, {"assume_known_sessions_before_ex": 2}, sessions=["not", "a calendar"])
    assert len(declared.events) == 3


@pytest.mark.parametrize("rows,sessions,code", [
    (UNDECLARED, None, "dividend_sessions_missing"),
    (UNDECLARED, SESSIONS[6:], "declaration_before_calendar"),    # 03-10 is the first session
    ([{**UNDECLARED[0], "ex_date": "2026-03-07", "pay_date": "2026-03-31",
       "record_date": "2026-03-07"}], SESSIONS, "dividend_ex_not_a_session"),
    (UNDECLARED, ["2026-03-03", "2026-03-02"], "dividend_sessions_invalid"),
    (UNDECLARED, ["2026-03-02", "2026-03-02"], "dividend_sessions_invalid"),
    (UNDECLARED, ["2026-3-02"], "dividend_sessions_invalid"),
])
def test_the_policy_refuses_what_it_cannot_place(rows, sessions, code):
    with pytest.raises(ValueError, match=code):
        DividendSchedule(rows, {"assume_known_sessions_before_ex": 2}, sessions=sessions)


@pytest.mark.parametrize("params", [
    {"assume_known_sessions_before_ex": -1},
    {"assume_known_sessions_before_ex": 1.5},
    {"assume_known_sessions_before_ex": True},
    {"assume_known_sessions_before_ex": "2"},
    {"typo": 1},
])
def test_params_are_default_deny_and_checked(params):
    assert DividendSchedule.validate_params(params) != []
    with pytest.raises(ConfigError):
        DividendSchedule(UNDECLARED, params, sessions=SESSIONS)


def test_params_tuple_is_the_configurable_surface():
    assert DividendSchedule._PARAMS == ("assume_known_sessions_before_ex",)
    assert DividendSchedule.validate_params({}) == []
    assert DividendSchedule.validate_params([]) != []


def test_schedule_accepts_built_events_and_refuses_other_items():
    event = DividendEvent.from_row(ROWS[2])
    assert DividendSchedule([event]).events == (event,)
    with pytest.raises(ValueError, match="dividend_row_invalid"):
        DividendSchedule("AAA")


# ---- the discrete-dividend forward ----------------------------------------------------
def test_discrete_dividend_forward_by_hand():
    assert discrete_dividend_forward(100.0, 2.0, 0.0, 0.5) == 98.0
    # (100 - 2) * exp(0.05 * 0.5) = 98 * 1.0253151205244289
    assert discrete_dividend_forward(100.0, 2.0, 0.05, 0.5) == pytest.approx(
        100.48088181139403, abs=1e-12)
    assert discrete_dividend_forward(100.0, 0.0, 0.0, 0.0) == 100.0


@pytest.mark.parametrize("args,code", [
    ((100.0, 100.0, 0.0, 0.5), "dividend_pv_exceeds_spot"),
    ((100.0, 150.0, 0.0, 0.5), "dividend_pv_exceeds_spot"),
    ((100.0, -1.0, 0.0, 0.5), "dividend_pv_invalid"),
    ((0.0, 0.0, 0.0, 0.5), "forward_spot_invalid"),
    ((100.0, 1.0, float("nan"), 0.5), "dividend_rate_invalid"),
    ((100.0, 1.0, 0.0, -0.1), "forward_years_invalid"),
])
def test_discrete_dividend_forward_refuses(args, code):
    with pytest.raises(ValueError, match=code):
        discrete_dividend_forward(*args)


def test_forward_from_a_schedule_present_value():
    # spot 50, the 03-01 PV of AAA's 03-10 dividend exp(-0.003), 110/365 years at 3.65%:
    # (50 - exp(-0.003)) * exp(0.0365 * 110 / 365) = (50 - 0.997004495503373) * exp(0.011)
    pv = DividendSchedule(ROWS).present_value("AAA", "2026-03-01", "2026-06-19", 0.0365)
    forward = discrete_dividend_forward(50.0, pv, 0.0365, 110 / 365)
    assert forward == pytest.approx((50 - 0.997004495503373) * math.exp(0.011), abs=1e-12)


def test_canonical_date_is_the_one_iso_test():
    from datetime import date

    assert dv.canonical_date("2026-03-01") == date(2026, 3, 1)
    for bad in ("2026-3-1", "20260301", "2026-02-30", None, 5, date(2026, 3, 1)):
        assert dv.canonical_date(bad) is None
