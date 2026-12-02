"""OptionStructureLedger (ADR-0265 node 4): NBBO fills, mid marks, declared closes, optional hedge.

The worlds are synthetic and small enough to price by hand; every P&L figure below is written
out from the quotes in the fixture, never read back from the node. The hedge tests price the
chain with Black-76 itself on a known path.
"""

import math
import random
from datetime import date, timedelta

import pytest

from dskit.pipeline.libs.option_ledger import NODE_KINDS, FundedOptionAccount, OptionStructureLedger
from dskit.pipeline.node import DEFAULT_NODE_KINDS, ConfigError, NodeContext
from dskit.pipeline.option_pricing import black76, black76_delta

START = date(2020, 3, 2)

CHAIN_FIELDS = {"symbol": "symbol", "date": "date", "expiration": "expiration", "strike": "strike",
                "right": "right", "bid": "bid", "ask": "ask", "underlying": "underlying_price"}
ORDER_FIELDS = {"date": "open_date", "symbol": "symbol", "expiration": "expiration",
                "strikes": "strikes", "structure": "structure"}
STRUCTURES = {"put_spread": [["put", 1], ["put", -1]], "straddle": [["put", 1], ["call", 1]],
              "naked_call": [["call", -1]]}
BASE = {"chain_fields": CHAIN_FIELDS, "order_fields": ORDER_FIELDS, "structures": STRUCTURES,
        "multiplier": 100, "contracts": 2, "fee_per_contract": 0.65}


@pytest.fixture
def ctx(tmp_path):
    return NodeContext(name="ledger", asof="2025-12-31", run_dir=str(tmp_path))


def day(i):
    return START + timedelta(days=i)


def row(symbol, i, strike, right, bid, ask, under, expiration=4):
    return {"symbol": symbol, "date": day(i).isoformat(), "expiration": day(expiration).isoformat(),
            "strike": strike, "right": right, "bid": bid, "ask": ask, "underlying_price": under}


def order(symbol="ABC", strikes=(95, 100), structure="put_spread", open_day=0, expiration=4, **extra):
    return {"open_date": day(open_day).isoformat(), "symbol": symbol,
            "expiration": day(expiration).isoformat(), "strikes": list(strikes),
            "structure": structure, **extra}


def spread_chain(symbol="ABC"):
    """A put spread world: open day 0, expiry day 4; day 3 has no quote for the traded strikes."""
    rows = []
    quotes = {0: ((0.9, 1.1), (2.0, 2.2), 101.0), 1: ((0.7, 0.9), (1.4, 1.6), 99.0),
              2: ((0.5, 0.7), (1.9, 2.1), 98.0), 4: ((0.0, 0.05), (3.0, 3.1), 97.0)}
    for i, (low, high, under) in quotes.items():
        rows += [row(symbol, i, 95, "put", *low, under), row(symbol, i, 100, "put", *high, under)]
    rows.append(row(symbol, 3, 50, "put", 0.0, 0.05, 97.0))      # day 3: only an unrelated strike
    return rows


def run(ctx, chain, orders, **over):
    return OptionStructureLedger("ledger", {**BASE, **over}).run(
        ctx, {"chain": chain, "orders": orders})


# -- the worked put spread, to expiry ----------------------------------------------------------

def test_a_put_spread_opens_at_the_nbbo_marks_at_the_mid_and_settles_intrinsic(ctx):
    out = run(ctx, spread_chain(), [order()])
    (trade,) = out["trades"]
    # long 95 put bought at its ask 1.1, short 100 put sold at its bid 2.0: 0.9 a share, 2 x 100
    assert trade["premium_usd"] == pytest.approx(180.0)
    assert trade["open_fees_usd"] == pytest.approx(0.65 * 2 * 2)
    assert trade["credit_usd"] == pytest.approx(180.0 - 2.6)
    # settles at 97: the 100 put is 3 in the money, the 95 put expires
    assert trade["close_cash_usd"] == pytest.approx(-600.0)
    assert trade["close_fees_usd"] == 0.0
    assert trade["pnl_usd"] == pytest.approx(180.0 - 600.0 - 2.6)
    assert trade["pnl_over_premium"] == pytest.approx((180.0 - 600.0 - 2.6) / 180.0)
    assert trade["max_loss_usd"] == pytest.approx(2 * (500.0 - 88.7))
    assert (trade["open_date"], trade["close_date"]) == (day(0).isoformat(), day(4).isoformat())
    assert (trade["reason_closed"], trade["status"], trade["exit_refused"]) == ("expiry", "closed", False)
    assert trade["fees_usd"] == pytest.approx(2.6)
    assert trade["strikes"] == [95.0, 100.0] and trade["contracts"] == 2


def test_the_mark_series_is_the_mid_never_the_close_and_carries_a_missing_day(ctx):
    chain = spread_chain()
    for r in chain:
        r["close"] = 999.0                     # a column the ledger must never read
    out = run(ctx, chain, [order()])
    marks = out["marks"]
    assert [m["date"] for m in marks] == [day(i).isoformat() for i in range(5)]
    assert [m["phase"] for m in marks] == ["open", "mark", "mark", "mark", "settle"]
    # value of closing at the mid = 200 * (mid95 - mid100)
    assert [m["mark_value_usd"] for m in marks[:3]] == pytest.approx([-220.0, -140.0, -280.0])
    assert [m["pnl_usd"] for m in marks[:3]] == pytest.approx([-42.6, 37.4, -102.6])
    # day 3 has no quote for the traded strikes: the last mark carries, flagged
    assert marks[3]["carried"] is True and marks[3]["carry_reason"] == "leg_not_quoted"
    assert marks[3]["mark_value_usd"] == pytest.approx(-280.0)
    assert not any(m["carried"] for i, m in enumerate(marks) if i != 3)
    assert marks[4]["mark_value_usd"] == pytest.approx(-600.0)
    assert marks[4]["pnl_usd"] == pytest.approx(out["trades"][0]["pnl_usd"])
    assert out["trades"][0]["mark_days"] == 4 and out["trades"][0]["carried_days"] == 1
    assert out["summary"]["marks_carried"] == {"leg_not_quoted": 1}
    assert marks[0]["underlying"] == 101.0


def test_a_crossed_quote_on_a_mark_day_carries_with_its_reason(ctx):
    chain = spread_chain()
    for r in chain:
        if r["date"] == day(2).isoformat() and r["strike"] == 100:
            r["bid"], r["ask"] = 2.1, 1.9
    out = run(ctx, chain, [order()])
    assert out["marks"][2]["carried"] and out["marks"][2]["carry_reason"] == "quote_crossed"
    assert out["marks"][2]["mark_value_usd"] == pytest.approx(-140.0)


def test_a_mid_fill_is_the_sensitivity_switch_not_the_default(ctx):
    nbbo = run(ctx, spread_chain(), [order()])["trades"][0]["premium_usd"]
    mid = run(ctx, spread_chain(), [order()], fill="mid")["trades"][0]["premium_usd"]
    assert nbbo == pytest.approx(180.0)
    assert mid == pytest.approx(200 * (2.1 - 1.0))


# -- execution cost against the mid (ADR-0337 item 1) ------------------------------------------

def test_an_open_at_the_nbbo_costs_the_half_spreads_and_a_settlement_costs_nothing(ctx):
    (trade,) = run(ctx, spread_chain(), [order()])["trades"]
    # mid cash of the open: sell the 100 put at 2.1, buy the 95 put at 1.0, x 200 = 220; filled 180
    assert trade["open_mid_usd"] == pytest.approx(220.0)
    # settlement is intrinsic, no spread: the close's mid cash is its cash, -600
    assert trade["close_mid_usd"] == pytest.approx(-600.0)
    assert trade["execution_cost_usd"] == pytest.approx(40.0)


def test_an_exit_adds_its_closing_half_spreads_to_the_execution_cost(ctx):
    out = run(ctx, exit_chain(), [order(exit_date=day(3).isoformat())], **EXIT)
    (trade,) = out["trades"]
    # day 3 mids: 95 put 0.5, 100 put 1.1; closing at the mid is 200 * (0.5 - 1.1) = -120, filled -160
    assert trade["close_mid_usd"] == pytest.approx(-120.0)
    assert trade["execution_cost_usd"] == pytest.approx(40.0 + 40.0)


def test_a_long_straddle_paying_the_ask_is_a_positive_cost(ctx):
    (trade,) = run(ctx, straddle_chain(110.0), [order(strikes=(100, 100), structure="straddle")],
                   contracts=1)["trades"]
    # mid cash: -(2.1 + 3.2) x 100 = -530; paid -560
    assert trade["open_mid_usd"] == pytest.approx(-530.0)
    assert trade["execution_cost_usd"] == pytest.approx(30.0)


def test_a_mid_fill_has_exactly_zero_execution_cost_on_both_sides(ctx):
    for chain, orders, over in ((spread_chain(), [order()], {}),
                                (exit_chain(), [order(exit_date=day(3).isoformat())], EXIT)):
        (trade,) = run(ctx, chain, orders, fill="mid", **over)["trades"]
        assert trade["open_mid_usd"] == trade["premium_usd"]
        assert trade["close_mid_usd"] == trade["close_cash_usd"]
        assert trade["execution_cost_usd"] == 0.0


def test_a_trade_open_at_the_end_has_its_open_cost_and_no_close_mid(ctx):
    chain = [r for r in spread_chain() if r["date"] <= day(2).isoformat()]
    (trade,) = run(ctx, chain, [order()])["trades"]
    assert trade["close_mid_usd"] is None
    assert trade["execution_cost_usd"] == pytest.approx(40.0)



def test_the_ledgers_trades_close_the_five_part_attribution_identity(ctx):
    from dskit.pipeline.option_exposure import ImplementationAttribution

    trades = (run(ctx, spread_chain(), [order()], settle_fee_per_contract=1.0)["trades"]
              + run(ctx, exit_chain(), [order(exit_date=day(3).isoformat())], **EXIT)["trades"])
    out = ImplementationAttribution("attr", {"tolerance": 1e-9}).run(None, {"trades": trades})
    assert out["total"]["n_trades"] == 2
    # settled: 220 at the mid, -600 intrinsic, fees 2 x 2 x 0.65 + 2 x 1.0 ITM-leg settle fees, open spread 40
    assert out["trades"][0]["fees_usd"] == pytest.approx(-(2.6 + 2.0))
    assert out["trades"][0]["execution_usd"] == pytest.approx(-40.0)
    assert out["total"]["execution_usd"] == pytest.approx(-120.0)


def test_attribution_account_line_kinds_are_the_accounts():
    from dskit.pipeline.option_exposure import ImplementationAttribution

    assert ImplementationAttribution.ACCOUNT_LINE_KINDS == FundedOptionAccount.LINE_KINDS
    assert set(ImplementationAttribution.FINANCING_KINDS) <= set(FundedOptionAccount.LINE_KINDS)


def test_attribution_financing_reads_an_accounts_interest_and_dividend_lines():
    from dskit.pipeline.option_exposure import ImplementationAttribution

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", cash_rate=0.0365)
    account.advance("2019-01-12", {})  # 10 days at 3.65% on 10000: interest 10.0
    account.post("2019-01-12", "dividend", -4.0)
    total = ImplementationAttribution("attr", {"tolerance": 1e-9}).run(
        None, {"trades": [], "lines": account.lines})["total"]
    assert total["n_financing_lines"] == 2
    assert total["financing_usd"] == pytest.approx(6.0)
    assert total["net_pnl_usd"] == pytest.approx(6.0)


# -- a declared exit ---------------------------------------------------------------------------

def exit_chain():
    chain = [r for r in spread_chain() if r["date"] != day(3).isoformat()]
    chain += [row("ABC", 3, 95, "put", 0.4, 0.6, 96.0), row("ABC", 3, 100, "put", 1.0, 1.2, 96.0)]
    return chain


EXIT = {"close_rule": "exit", "order_fields": {**ORDER_FIELDS, "exit": "exit_date"}}


def test_an_exit_closes_at_the_nbbo_on_the_declared_date(ctx):
    out = run(ctx, exit_chain(), [order(exit_date=day(3).isoformat())], **EXIT)
    (trade,) = out["trades"]
    # sell the long 95 at its bid .4, buy back the short 100 at its ask 1.2: -0.8 a share
    assert trade["close_cash_usd"] == pytest.approx(-160.0)
    assert trade["close_fees_usd"] == pytest.approx(2.6)
    assert trade["pnl_usd"] == pytest.approx(180.0 - 160.0 - 2.6 - 2.6)
    assert (trade["reason_closed"], trade["close_date"]) == ("exit", day(3).isoformat())
    assert [m["phase"] for m in out["marks"]] == ["open", "mark", "mark", "exit"]
    assert out["summary"]["closed"] == {"exit": 1}


def test_an_exit_that_cannot_be_quoted_is_counted_and_the_trade_runs_to_expiry(ctx):
    out = run(ctx, spread_chain(), [order(exit_date=day(3).isoformat())], **EXIT)
    (trade,) = out["trades"]
    assert trade["exit_refused"] is True and trade["reason_closed"] == "expiry"
    assert trade["pnl_usd"] == pytest.approx(180.0 - 600.0 - 2.6)
    assert out["summary"]["exit_refused"] == {"leg_not_quoted": 1}


def test_an_exit_date_the_chain_never_shows_is_counted_not_silent(ctx):
    chain = [r for r in spread_chain() if r["date"] != day(3).isoformat()]
    out = run(ctx, chain, [order(exit_date=day(3).isoformat())], **EXIT)
    assert out["summary"]["exit_refused"] == {"exit_date_not_in_chain": 1}
    assert out["trades"][0]["reason_closed"] == "expiry"


@pytest.mark.parametrize("exit_day,reason", [(0, "exit_not_after_open"), (5, "exit_after_expiry")])
def test_an_exit_date_outside_the_trade_life_is_refused_and_counted(ctx, exit_day, reason):
    good = order(exit_date=day(3).isoformat())
    out = run(ctx, exit_chain(), [order(exit_date=day(exit_day).isoformat()), good], **EXIT)
    assert len(out["trades"]) == 1 and out["summary"]["refused_at_open"] == {reason: 1}


# -- refusals at the open ----------------------------------------------------------------------

def refusal_world():
    """One order per refusal reason, on its own symbol; ``G`` fills."""
    good = ((0.9, 1.1), (2.0, 2.2))
    worlds = {"A": ((0.9, 1.1), (0.0, 0.2)),          # sold leg with no bid
              "B": ((0.9, 1.1), (2.3, 2.2)),          # crossed
              "C": ((0.9, 1.1), (2.0, 2.0)),          # locked
              "F": ((0.9, 1.1), (float("nan"), 2.2)),  # not finite
              "H": ((0.0, 0.0), (2.0, 2.2)),          # bought leg with no ask
              "G": good}
    chain = []
    for symbol, (low, high) in worlds.items():
        chain += [row(symbol, 0, 95, "put", *low, 100.0), row(symbol, 0, 100, "put", *high, 100.0),
                  row(symbol, 4, 95, "put", 0.0, 0.1, 98.0), row(symbol, 4, 100, "put", 2.0, 2.1, 98.0)]
    chain.append(row("D", 0, 100, "put", 2.0, 2.2, 100.0))        # D: the 95 put has no row
    chain.append(row("D", 4, 100, "put", 2.0, 2.1, 98.0))
    chain.append(row("E", 1, 95, "put", 0.9, 1.1, 100.0))        # E: nothing on the open date
    return chain, [order(s) for s in "ABCFHGDE"]


def test_every_refusal_is_counted_under_one_reason(ctx):
    chain, orders = refusal_world()
    out = run(ctx, chain, orders + [order("G", expiration=0), order("G", open_day=4, expiration=2)])
    assert [t["symbol"] for t in out["trades"]] == ["G"]
    summary = out["summary"]
    assert summary["refused_at_open"] == {
        "sold_leg_no_bid": 1, "crossed": 1, "locked": 1, "not_finite": 1, "bought_leg_no_ask": 1,
        "leg_not_quoted": 1, "no_rows_on_open_date": 1, "expiry_not_after_open": 2}
    assert summary["orders_in"] == 10 and summary["orders_refused"] == 9
    assert summary["orders_opened"] == 1


# -- ending without a close --------------------------------------------------------------------

def test_a_trade_the_data_ends_before_is_open_at_the_end_with_no_realized_pnl(ctx):
    chain = [r for r in spread_chain() if r["date"] <= day(2).isoformat()]
    out = run(ctx, chain, [order()])
    (trade,) = out["trades"]
    assert trade["status"] == "open_at_end" and trade["pnl_usd"] is None
    assert trade["reason_closed"] is None and trade["close_date"] is None
    assert trade["marked_pnl_usd"] == pytest.approx(-102.6)
    assert out["summary"]["open_at_end"] == 1 and out["summary"]["totals"]["closed_trades"] == 0


def test_an_expiry_with_no_underlying_is_unsettled_not_guessed(ctx):
    chain = [r for r in spread_chain() if r["date"] != day(4).isoformat()]
    chain.append(row("ZZZ", 5, 10, "put", 0.1, 0.2, 10.0, expiration=9))   # the data runs past expiry
    out = run(ctx, chain, [order(), order("ZZZ", (10, 10), "straddle", open_day=5, expiration=9)])
    abc = next(t for t in out["trades"] if t["symbol"] == "ABC")
    assert abc["status"] == "unsettled" and abc["unsettled_reason"] == "no_rows_on_expiry"
    assert abc["pnl_usd"] is None
    assert out["summary"]["unsettled"] == {"no_rows_on_expiry": 1}


def test_an_expiry_row_with_no_underlying_is_a_different_unsettled_reason(ctx):
    chain = spread_chain()
    for r in chain:
        if r["date"] == day(4).isoformat():
            r["underlying_price"] = None
    out = run(ctx, chain, [order()])
    assert out["trades"][0]["unsettled_reason"] == "no_underlying_on_expiry"
    assert out["summary"]["unsettled"] == {"no_underlying_on_expiry": 1}


# -- other structures --------------------------------------------------------------------------

def straddle_chain(final_under):
    return [row("ABC", 0, 100, "put", 2.0, 2.2, 100.0), row("ABC", 0, 100, "call", 3.0, 3.4, 100.0),
            row("ABC", 4, 100, "put", 0.0, 0.1, final_under), row("ABC", 4, 100, "call", 9.9, 10.1, final_under)]


def test_a_long_straddle_pays_the_ask_and_its_max_loss_is_the_debit(ctx):
    out = run(ctx, straddle_chain(110.0), [order(strikes=(100, 100), structure="straddle")],
              contracts=1)
    (trade,) = out["trades"]
    assert trade["premium_usd"] == pytest.approx(-560.0)          # (2.2 + 3.4) x 100 paid
    assert trade["credit_usd"] == pytest.approx(-561.3)
    assert trade["close_cash_usd"] == pytest.approx(1000.0)
    assert trade["pnl_usd"] == pytest.approx(-560.0 + 1000.0 - 1.3)
    assert trade["max_loss_usd"] == pytest.approx(561.3)
    assert trade["pnl_over_premium"] == pytest.approx((1000.0 - 561.3) / 560.0)


def test_an_unbounded_loss_is_reported_as_null_with_a_flag(ctx):
    chain = [row("ABC", 0, 100, "call", 3.0, 3.4, 100.0), row("ABC", 4, 100, "call", 0.0, 0.1, 99.0)]
    (trade,) = run(ctx, chain, [order(strikes=(100,), structure="naked_call")])["trades"]
    assert trade["max_loss_usd"] is None and trade["max_loss_unbounded"] is True
    assert trade["premium_usd"] == pytest.approx(2 * 100 * 3.0)


def test_a_settlement_fee_is_charged_per_leg_that_finishes_in_the_money(ctx):
    out = run(ctx, spread_chain(), [order()], settle_fee_per_contract=1.0)
    assert out["trades"][0]["close_fees_usd"] == pytest.approx(1.0 * 2 * 1)   # one ITM leg x 2 contracts


# -- the delta hedge ---------------------------------------------------------------------------

SIGMA, RATE, DAYS = 0.30, 0.02, 30


def hedge_world(up_days, seed=2, half_spread=0.005):
    """A +/- sigma sqrt(dt) path whose realized variance equals the implied one exactly, with
    Black-76 quotes at that vol: a long ATM straddle, expiry on day DAYS."""
    signs = [1] * up_days + [-1] * (DAYS - up_days)
    random.Random(seed).shuffle(signs)
    step = SIGMA * math.sqrt(1 / 365)
    path = [100.0]
    for sign in signs:
        path.append(path[-1] * math.exp(sign * step))
    chain = []
    for i in range(DAYS + 1):
        years = (DAYS - i) / 365
        for right in ("put", "call"):
            if years > 0:
                mid = black76(right, path[i] * math.exp(RATE * years), 100.0, SIGMA, years, RATE)
            else:
                mid = max(100.0 - path[i], 0.0) if right == "put" else max(path[i] - 100.0, 0.0)
            half = min(half_spread, mid)            # symmetric, so the NBBO mid is the model price
            chain.append(row("ABC", i, 100, right, mid - half, mid + half, path[i], expiration=DAYS))
    return chain, path


HEDGE_ORDER = order(strikes=(100, 100), structure="straddle", expiration=DAYS)


def test_a_delta_hedge_makes_a_long_straddle_flat_on_a_known_black76_path(ctx):
    chain, path = hedge_world(up_days=21)
    base = dict(contracts=1, fee_per_contract=0.0, year_days=365)
    unhedged = run(ctx, chain, [HEDGE_ORDER], **base)["trades"][0]
    hedged = run(ctx, chain, [HEDGE_ORDER], **base,
                 hedge={"rebalance": "daily", "rate": RATE})["trades"][0]
    assert abs(path[-1] / path[0] - 1) > 0.15                       # a path that really moved
    assert abs(unhedged["pnl_usd"]) > 300.0
    assert abs(hedged["pnl_usd"]) < 0.1 * abs(unhedged["pnl_usd"])
    assert hedged["option_pnl_usd"] == pytest.approx(unhedged["option_pnl_usd"])
    assert hedged["pnl_usd"] == pytest.approx(hedged["option_pnl_usd"] + hedged["hedge_pnl_usd"])


def test_the_hedge_pnl_is_shares_held_times_the_underlying_change(ctx):
    chain, path = hedge_world(up_days=18, seed=5)
    out = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.0,
              hedge={"rebalance": "daily", "rate": RATE})
    shares, total = [], 0.0
    for i in range(DAYS):                                           # independent Black-76 deltas
        years = (DAYS - i) / 365
        forward = path[i] * math.exp(RATE * years)
        delta = sum(black76_delta(r, forward, 100.0, SIGMA, years, RATE) for r in ("put", "call"))
        shares.append(-100 * delta * math.exp(RATE * years))
    for i in range(1, DAYS + 1):
        total += shares[i - 1] * (path[i] - path[i - 1])
    marks = out["marks"]
    assert [m["hedge_shares"] for m in marks[:DAYS]] == pytest.approx(shares, abs=1e-6)
    assert out["trades"][0]["hedge_pnl_usd"] == pytest.approx(total, rel=1e-6)
    assert marks[-1]["hedge_shares"] == 0.0                        # flattened at the close
    assert out["summary"]["hedge"]["rebalances"] == DAYS


def test_ex_date_dividends_accrue_on_held_hedge_shares_for_long_and_short(ctx):
    chain, _ = hedge_world(up_days=18, seed=5)
    events = [
        {"symbol": "ABC", "date": day(0).isoformat(), "dividend_amount": 2.0},
        {"symbol": "ABC", "date": day(1).isoformat(), "dividend_amount": 0.5},
        {"symbol": "ABC", "date": day(DAYS).isoformat(), "dividend_amount": 0.1},
        {"symbol": "OTHER", "date": day(1).isoformat(), "dividend_amount": 7.0},
    ]
    for signs in ([1, 1], [-1, -1]):
        structures = {"position": [["put", signs[0]], ["call", signs[1]]]}
        requested = order(strikes=(100, 100), structure="position", expiration=DAYS)
        params = {"contracts": 1, "fee_per_contract": 0.0, "structures": structures,
                  "hedge": {"rebalance": "daily", "rate": RATE}}
        plain = run(ctx, chain, [requested], **params)
        paid = OptionStructureLedger("ledger", {**BASE, **params}).run(
            ctx, {"chain": chain, "orders": [requested], "dividends": events})
        expected = plain["marks"][0]["hedge_shares"] * 0.5
        expected += plain["marks"][-2]["hedge_shares"] * 0.1
        assert paid["trades"][0]["hedge_dividend_usd"] == pytest.approx(expected)
        assert paid["trades"][0]["hedge_pnl_usd"] - plain["trades"][0]["hedge_pnl_usd"] == pytest.approx(expected)
        assert paid["trades"][0]["pnl_usd"] - plain["trades"][0]["pnl_usd"] == pytest.approx(expected)
        assert paid["marks"][0]["hedge_dividend_usd"] == 0.0
        assert paid["marks"][1]["hedge_dividend_usd"] == pytest.approx(
            plain["marks"][0]["hedge_shares"] * 0.5)
        assert paid["marks"][-1]["hedge_dividend_usd"] == pytest.approx(expected)


def test_dividend_cash_on_unquoted_mark_day_survives_to_open_exposure(ctx):
    chain, _ = hedge_world(up_days=18, seed=5)
    chain = [row for row in chain if row["date"] <= day(2).isoformat()]
    for row in chain:
        if row["date"] == day(2).isoformat():
            row["underlying_price"] = None
    params = {"contracts": 1, "fee_per_contract": 0.0,
              "hedge": {"rebalance": "daily", "rate": RATE}}
    plain = run(ctx, chain, [HEDGE_ORDER], **params)
    paid = OptionStructureLedger("ledger", {**BASE, **params}).run(ctx, {
        "chain": chain, "orders": [HEDGE_ORDER], "dividends": [
            {"symbol": "ABC", "date": day(2).isoformat(), "dividend_amount": 0.25}]})
    cash = plain["marks"][1]["hedge_shares"] * 0.25
    assert paid["trades"][0]["status"] == "open_at_end"
    assert paid["trades"][0]["hedge_dividend_usd"] == pytest.approx(cash)
    assert paid["trades"][0]["marked_pnl_usd"] - plain["trades"][0]["marked_pnl_usd"] == pytest.approx(cash)
    assert paid["marks"][-1]["hedge_dividend_usd"] == pytest.approx(cash)


def test_malformed_or_duplicate_dividends_fail_closed(ctx):
    chain, _ = hedge_world(up_days=18, seed=5)
    node = OptionStructureLedger("ledger", {**BASE, "contracts": 1,
        "hedge": {"rebalance": "daily", "rate": RATE}})
    good = {"symbol": "ABC", "date": day(1).isoformat(), "dividend_amount": 0.2}
    for events in ([good, good], [{**good, "dividend_amount": -0.1}],
                   [{**good, "date": "not-a-date"}]):
        with pytest.raises(ValueError, match="dividend"):
            node.run(ctx, {"chain": chain, "orders": [HEDGE_ORDER], "dividends": events})


def test_hedge_fees_are_per_share_traded_and_enter_the_total(ctx):
    chain, _ = hedge_world(up_days=21)
    free = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.0,
               hedge={"rebalance": "daily", "rate": RATE})["trades"][0]
    paid = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.0,
               hedge={"rebalance": "daily", "rate": RATE, "fee_per_share": 0.01})["trades"][0]
    assert paid["hedge_fees_usd"] > 0.0
    assert paid["pnl_usd"] == pytest.approx(free["pnl_usd"] - paid["hedge_fees_usd"])
    assert paid["fees_usd"] == pytest.approx(paid["hedge_fees_usd"])


def test_a_ledger_hedged_trade_closes_the_six_part_attribution_with_hedge_fees_once(ctx):
    from dskit.pipeline.option_exposure import ImplementationAttribution

    chain, _ = hedge_world(up_days=21)
    (trade,) = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.65,
                   hedge={"rebalance": "daily", "rate": RATE, "fee_per_share": 0.01})["trades"]
    assert trade["hedge_fees_usd"] > 0.0 and trade["hedge_pnl_usd"] != 0.0
    (row,) = ImplementationAttribution("attr", {"tolerance": 1e-9}).run(None, {"trades": [trade]})["trades"]
    assert row["hedge_usd"] == trade["hedge_pnl_usd"]                    # before the hedge fees
    assert row["fees_usd"] == pytest.approx(-(trade["open_fees_usd"] + trade["close_fees_usd"]
                                              + trade["hedge_fees_usd"]))  # the hedge fees, once


@pytest.mark.parametrize("rule", [{"rebalance": "band_delta", "band": 0.05},
                                  {"rebalance": "band_delta", "band": 0.2},
                                  {"rebalance": "every_n", "every_n": 3}])
def test_every_hedge_rule_with_full_costs_closes_attribution_and_counts_hedge_fees_once(ctx, rule):
    from dskit.pipeline.option_exposure import ImplementationAttribution

    chain, _ = hedge_world(up_days=21)
    out = run(ctx, chain, [HEDGE_ORDER], contracts=2, fee_per_contract=0.65,
              hedge={**rule, "rate": RATE, "fee_per_share": 0.01, "half_spread_bps": 3.0,
                     "borrow_rate": 0.02})
    trades = out["trades"]
    assert trades and sum(t["hedge_fees_usd"] for t in trades) > 0.0
    full = {"rate": RATE, "fee_per_share": 0.01, "half_spread_bps": 3.0, "borrow_rate": 0.02}

    def hedge_cost(**override):
        got = run(ctx, chain, [HEDGE_ORDER], contracts=2, fee_per_contract=0.65,
                  hedge={**rule, **full, **override})
        return sum(t["hedge_fees_usd"] for t in got["trades"])

    total = sum(t["hedge_fees_usd"] for t in trades)
    assert hedge_cost(half_spread_bps=0.0) < total                  # the half-spread contributes
    assert hedge_cost(borrow_rate=0.0) < total                      # the short borrow contributes
    daily = run(ctx, chain, [HEDGE_ORDER], contracts=2, fee_per_contract=0.65,
                hedge={"rebalance": "daily", **full})
    assert total != pytest.approx(sum(t["hedge_fees_usd"] for t in daily["trades"]))
    for t in trades:
        assert t["fees_usd"] == pytest.approx(t["open_fees_usd"] + t["close_fees_usd"]
                                              + t["hedge_fees_usd"], abs=1e-9)
    attr = ImplementationAttribution("attr", {"tolerance": 1e-9}).run(None, {"trades": trades})
    for t, row in zip(trades, attr["trades"]):
        assert abs(row["residual_usd"]) <= 1e-9
        assert row["fees_usd"] == pytest.approx(-t["fees_usd"], abs=1e-9)
    assert abs(sum(r["residual_usd"] for r in attr["trades"])) <= 1e-9


def test_the_rebalance_rules_every_n_and_threshold(ctx):
    chain, _ = hedge_world(up_days=15)
    every = run(ctx, chain, [HEDGE_ORDER], contracts=1,
                hedge={"rebalance": "every_n", "every_n": 5, "rate": RATE})
    assert every["summary"]["hedge"]["rebalances"] == 6            # calendar steps 0, 5, ..., 25
    never = run(ctx, chain, [HEDGE_ORDER], contracts=1,
                hedge={"rebalance": "threshold", "threshold": 1e9, "rate": RATE})
    assert never["summary"]["hedge"]["rebalances"] == 0
    assert all(m["hedge_shares"] == 0.0 for m in never["marks"])
    some = run(ctx, chain, [HEDGE_ORDER], contracts=1,
               hedge={"rebalance": "threshold", "threshold": 5.0, "rate": RATE})
    assert 0 < some["summary"]["hedge"]["rebalances"] < DAYS


# -- ADR-0339 item 1: the delta-unit band and the full stock-hedge costs -------------------------

def _trades_and_marks(out):
    """The trade records and mark rows, the parts two hedge rules must agree on."""
    return {key: out[key] for key in ("trades", "marks")}


def test_a_band_wide_enough_never_to_trade_equals_the_unhedged_arm(ctx):
    chain, _ = hedge_world(up_days=21)
    unhedged = run(ctx, chain, [HEDGE_ORDER], contracts=1)
    wide = run(ctx, chain, [HEDGE_ORDER], contracts=1,
               hedge={"rebalance": "band_delta", "band": 1e9, "rate": RATE, "fee_per_share": 0.01})
    assert wide["summary"]["hedge"]["rebalances"] == 0
    assert wide["trades"][0]["pnl_usd"] == unhedged["trades"][0]["pnl_usd"]
    assert [m["pnl_usd"] for m in wide["marks"]] == [m["pnl_usd"] for m in unhedged["marks"]]
    assert all(m["hedge_shares"] == 0.0 for m in wide["marks"])


def test_a_zero_band_equals_daily(ctx):
    chain, _ = hedge_world(up_days=21)
    costs = {"rate": RATE, "fee_per_share": 0.01, "half_spread_bps": 3.0, "borrow_rate": 0.02}
    daily = run(ctx, chain, [HEDGE_ORDER], contracts=2, hedge={"rebalance": "daily", **costs})
    zero = run(ctx, chain, [HEDGE_ORDER], contracts=2,
               hedge={"rebalance": "band_delta", "band": 0.0, **costs})
    assert _trades_and_marks(zero) == _trades_and_marks(daily)
    assert zero["summary"]["hedge"] == daily["summary"]["hedge"]


def test_the_band_trades_to_target_only_when_off_by_more_than_band_delta_per_contract(ctx):
    chain, _ = hedge_world(up_days=21)
    targets = [m["hedge_shares"] for m in run(ctx, chain, [HEDGE_ORDER], contracts=2,
                                              hedge={"rebalance": "daily", "rate": RATE})["marks"][:-1]]
    band, scale = 0.05, 100 * 2                          # 0.05 delta per contract, 2 contracts of 100
    held, expected = 0.0, []
    for target in targets:                               # restated by hand, not read from the node
        if abs(target - held) > band * scale:
            held = target
        expected.append(held)
    out = run(ctx, chain, [HEDGE_ORDER], contracts=2,
              hedge={"rebalance": "band_delta", "band": band, "rate": RATE})
    assert [m["hedge_shares"] for m in out["marks"][:-1]] == expected
    assert 0 < out["summary"]["hedge"]["rebalances"] < len(set(targets))


def test_zero_stock_costs_reproduce_the_per_share_fee_exactly(ctx):
    chain, _ = hedge_world(up_days=21)
    plain = run(ctx, chain, [HEDGE_ORDER], contracts=1,
                hedge={"rebalance": "daily", "rate": RATE, "fee_per_share": 0.01})
    zero = run(ctx, chain, [HEDGE_ORDER], contracts=1,
               hedge={"rebalance": "daily", "rate": RATE, "fee_per_share": 0.01,
                      "half_spread_bps": 0.0, "borrow_rate": 0.0})
    assert zero == plain
    fees, held = 0.0, 0.0
    for mark in plain["marks"]:                          # today's rule: fee x |shares traded|
        fees += 0.01 * abs(mark["hedge_shares"] - held)
        held = mark["hedge_shares"]
    assert plain["trades"][0]["hedge_fees_usd"] == fees


def test_stock_hedge_trades_pay_half_spread_and_shorts_pay_borrow_by_carry_costs(ctx):
    chain, _ = hedge_world(up_days=21)
    fee, bps, borrow = 0.01, 4.0, 0.03
    out = run(ctx, chain, [HEDGE_ORDER], contracts=1,
              hedge={"rebalance": "daily", "rate": RATE, "fee_per_share": fee,
                     "half_spread_bps": bps, "borrow_rate": borrow})
    marks = out["marks"]
    assert any(m["hedge_shares"] < 0 for m in marks)     # the up path makes the hedge short
    trade = carry = 0.0
    held, last = 0.0, None
    for mark in marks:
        price = mark["underlying"]
        if last is not None:                             # one calendar day short at the prior close
            carry += max(-held, 0.0) * last * borrow * 1 / 365
        trade += abs(mark["hedge_shares"] - held) * (fee + price * bps / 1e4)
        held, last = mark["hedge_shares"], price
    assert out["trades"][0]["hedge_fees_usd"] == pytest.approx(trade + carry, rel=1e-12)
    assert carry > 0.0
    free = run(ctx, chain, [HEDGE_ORDER], contracts=1, hedge={"rebalance": "daily", "rate": RATE})
    assert out["trades"][0]["pnl_usd"] == pytest.approx(free["trades"][0]["pnl_usd"] - trade - carry)


def test_borrow_accrues_per_calendar_day_across_a_gap_in_the_quotes(ctx):
    chain, _ = hedge_world(up_days=21)
    gap = {day(i).isoformat() for i in (12, 13, 14)}     # three missing quote days mid-life
    chain = [r for r in chain if r["date"] not in gap]
    borrow = 0.03
    out = run(ctx, chain, [HEDGE_ORDER], contracts=1,
              hedge={"rebalance": "daily", "rate": RATE, "borrow_rate": borrow})
    free = run(ctx, chain, [HEDGE_ORDER], contracts=1, hedge={"rebalance": "daily", "rate": RATE})
    carry, held, last = 0.0, 0.0, None
    spans = []
    for mark in out["marks"]:
        when = date.fromisoformat(mark["date"])
        if last is not None:
            spans.append((when - last[0]).days)
            carry += max(-held, 0.0) * last[1] * borrow * (when - last[0]).days / 365
        held, last = mark["hedge_shares"], (when, mark["underlying"])
    assert max(spans) == 4                               # the gap is charged for all four days
    assert carry > 0.0
    assert out["trades"][0]["hedge_fees_usd"] == pytest.approx(carry, rel=1e-12)
    assert out["trades"][0]["pnl_usd"] == pytest.approx(free["trades"][0]["pnl_usd"] - carry)


def test_a_deviation_of_exactly_the_band_does_not_trade():
    from dskit.pipeline.libs.option_ledger import _Hedge
    hedge = _Hedge({"rebalance": "band_delta", "band": 0.5}, 365, 100, 1)
    assert hedge.due(50.0) is False                      # exactly 0.5 delta per contract: no trade
    assert hedge.due(-50.0) is False
    assert hedge.due(50.0 + 1e-9) is True
    assert hedge.due(-50.0 - 1e-9) is True


@pytest.mark.parametrize("hedge", [
    {"rebalance": "band_delta"},                                     # the band is required
    {"rebalance": "band_delta", "band": -0.1},
    {"rebalance": "band_delta", "band": float("nan")},
    {"rebalance": "band_delta", "band": True},
    {"rebalance": "daily", "band": 0.1},                             # band only for band_delta
    {"rebalance": "daily", "half_spread_bps": -1.0},
    {"rebalance": "daily", "borrow_rate": -0.01},
    {"rebalance": "daily", "borrow_rate": 1.0},
    {"rebalance": "daily", "borrow_rate": "x"}])
def test_bad_band_or_stock_cost_params_are_rejected(hedge):
    params = {**BASE, "hedge": hedge}
    assert OptionStructureLedger.validate_params(params)
    with pytest.raises(ConfigError):
        OptionStructureLedger("ledger", params)


def test_band_and_stock_costs_are_accepted():
    for hedge in ({"rebalance": "band_delta", "band": 0.0},
                  {"rebalance": "daily", "half_spread_bps": 2.0, "borrow_rate": 0.01}):
        assert OptionStructureLedger.validate_params({**BASE, "hedge": hedge}) == []


def test_a_day_the_hedge_cannot_be_priced_keeps_the_old_hedge_and_is_counted(ctx):
    chain, _ = hedge_world(up_days=21)
    chain = [r for r in chain if not (r["date"] == day(10).isoformat() and r["right"] == "put")]
    out = run(ctx, chain, [HEDGE_ORDER], contracts=1,
              hedge={"rebalance": "daily", "rate": RATE})
    marks = out["marks"]
    assert marks[10]["carried"] and marks[10]["hedge_shares"] == marks[9]["hedge_shares"]
    skipped = out["summary"]["hedge"]["skipped"]
    assert skipped["no_leg_quote"] == 1
    # a leg whose mid has collapsed to zero near expiry admits no implied vol: also counted
    assert out["summary"]["hedge"]["rebalances"] == DAYS - sum(skipped.values())


# -- the census, determinism, refusals ---------------------------------------------------------

def test_the_chain_census_counts_what_was_dropped_and_what_conflicted(ctx):
    chain = spread_chain()
    chain.append(row("OTHER", 0, 100, "put", 1.0, 1.2, 50.0))
    chain.append({**row("ABC", 1, 95, "put", 0.7, 0.9, 99.0), "date": "not-a-date"})
    chain.append({**row("ABC", 0, 60, "put", 0.1, 0.2, 101.5)})        # not a needed strike, other underlying
    out = run(ctx, chain, [order()])
    census = out["summary"]["chain"]
    assert census["rows_in"] == len(chain) and census["rows_used"] == 8
    assert census["dropped"]["other_symbol"] == 1 and census["dropped"]["bad_date"] == 1
    assert census["dropped"]["not_needed"] >= 1
    assert census["underlying_conflicts"] == 1
    assert out["marks"][0]["underlying"] == 101.0                  # first seen wins


def test_the_result_is_deterministic_and_independent_of_chain_row_order(ctx):
    chain, orders = refusal_world()
    orders += [order("G", open_day=0, expiration=4)]
    first = run(ctx, chain, orders)
    assert first == run(ctx, list(chain), orders)
    shuffled = list(chain)
    random.Random(4).shuffle(shuffled)
    assert run(ctx, shuffled, orders) == first


@pytest.mark.parametrize("chain,orders,match", [
    ([], [order()], "no chain rows"),
    (spread_chain(), [], "no orders"),
    (spread_chain(), ["x"], "must be a mapping"),
    (spread_chain(), [{**order(), "structure": "iron_fly"}], "unknown structure"),
    (spread_chain(), [{**order(), "strikes": [95]}], "one positive strike per leg"),
    (spread_chain(), [{**order(), "strikes": [95, -1]}], "one positive strike per leg"),
    (spread_chain(), [{**order(), "open_date": "03/02/2020"}], "ISO date"),
    (spread_chain(), [{k: v for k, v in order().items() if k != "symbol"}], "lacks the field"),
    (spread_chain() + [spread_chain()[0]], [order()], "repeats"),
    (["x"], [order()], "must be a mapping")])
def test_a_degenerate_or_malformed_input_refuses(ctx, chain, orders, match):
    with pytest.raises(ValueError, match=match):
        run(ctx, chain, orders)


def test_an_exit_rule_order_without_its_exit_date_refuses(ctx):
    with pytest.raises(ValueError, match="lacks the field 'exit_date'"):
        run(ctx, exit_chain(), [order()], **EXIT)


@pytest.mark.parametrize("over", [
    {"bogus": 1}, {"multiplier": 0}, {"multiplier": 1.5}, {"contracts": 0},
    {"fee_per_contract": -1.0}, {"settle_fee_per_contract": "x"}, {"fill": "last"},
    {"close_rule": "never"}, {"year_days": 0}, {"structures": {}},
    {"structures": {"a": [["swap", 1]]}}, {"structures": {"a": [["put", 0]]}},
    {"structures": {"a": []}}, {"chain_fields": {"symbol": "s"}},
    {"chain_fields": {**CHAIN_FIELDS, "close": "close"}},
    {"order_fields": {**ORDER_FIELDS, "exit": "x"}},
    {"close_rule": "exit"},
    {"hedge": {"rebalance": "hourly"}}, {"hedge": {"rebalance": "every_n"}},
    {"hedge": {"rebalance": "daily", "every_n": 3}},
    {"hedge": {"rebalance": "threshold"}}, {"hedge": {"rebalance": "threshold", "threshold": -1}},
    {"hedge": {"rebalance": "daily", "fee_per_share": -1}},
    {"hedge": {"rebalance": "daily", "bogus": 1}}, {"hedge": "daily"}])
def test_default_deny_params(over):
    assert OptionStructureLedger.validate_params({**BASE, **over})
    with pytest.raises(ConfigError):
        OptionStructureLedger("ledger", {**BASE, **over})


def test_the_required_params_are_required():
    for name in ("chain_fields", "order_fields", "structures", "multiplier"):
        assert OptionStructureLedger.validate_params({k: v for k, v in BASE.items() if k != name})
    assert OptionStructureLedger.validate_params(BASE) == []


def test_it_is_wired_by_import_path_and_registers_nothing():
    assert NODE_KINDS == ()
    assert "OptionStructureLedger" not in DEFAULT_NODE_KINDS
    assert OptionStructureLedger.role == "transform"
    assert OptionStructureLedger.outputs == ("trades", "marks", "summary")


# -- exits are not free fills (review finding 1) ---------------------------------------------

def zero_exit_chain(short_quote, long_quote=(0.4, 0.6)):
    chain = [r for r in spread_chain() if r["date"] != day(3).isoformat()]
    chain += [row("ABC", 3, 95, "put", *long_quote, 96.0), row("ABC", 3, 100, "put", *short_quote, 96.0)]
    return chain


def test_a_short_leg_cannot_be_bought_back_for_free_on_exit(ctx):
    chain = zero_exit_chain((0.0, 0.0))
    out = run(ctx, chain, [order(exit_date=day(3).isoformat())], **EXIT)
    (trade,) = out["trades"]
    assert out["summary"]["exit_refused"] == {"quote_bought_leg_no_ask": 1}
    assert trade["exit_refused"] is True and trade["reason_closed"] == "expiry"
    assert trade["pnl_usd"] == pytest.approx(180.0 - 600.0 - 2.6)       # not +400


def test_a_long_leg_with_no_bid_refuses_the_exit_by_default(ctx):
    chain = zero_exit_chain((1.0, 1.2), long_quote=(0.0, 0.1))
    out = run(ctx, chain, [order(exit_date=day(3).isoformat())], **EXIT)
    assert out["summary"]["exit_refused"] == {"exit_zero_bid_long": 1}
    assert out["trades"][0]["reason_closed"] == "expiry"


def test_a_zero_bid_long_may_close_at_nothing_when_declared_and_is_counted(ctx):
    chain = zero_exit_chain((1.0, 1.2), long_quote=(0.0, 0.1))
    out = run(ctx, chain, [order(exit_date=day(3).isoformat())], exit_zero_bid="allow", **EXIT)
    (trade,) = out["trades"]
    assert trade["reason_closed"] == "exit" and out["summary"]["exit_refused"] == {}
    assert out["summary"]["exit_zero_bid_long"] == 1
    assert trade["close_cash_usd"] == pytest.approx(200 * (0.0 - 1.2))


def test_the_exit_zero_bid_param_is_default_deny():
    bad = {**BASE, **EXIT, "exit_zero_bid": "maybe"}
    assert OptionStructureLedger.validate_params(bad)


# -- fees follow the quantities (review finding 4) ----------------------------------------------

def test_fees_scale_with_the_absolute_leg_quantities_not_the_leg_count(ctx):
    structures = {**STRUCTURES, "ratio": [["put", 1], ["put", -2]]}
    out = run(ctx, spread_chain(), [order(structure="ratio")], structures=structures,
              settle_fee_per_contract=1.0)
    (trade,) = out["trades"]
    assert trade["open_fees_usd"] == pytest.approx(0.65 * 3 * 2)         # 3 contracts a unit, x2 units
    assert trade["close_fees_usd"] == pytest.approx(1.0 * 2 * 2)         # the 2-lot short put is ITM


# -- every order refused (review finding 5) -----------------------------------------------------

def test_when_every_order_is_refused_the_node_raises_with_the_counts(ctx):
    with pytest.raises(ValueError, match=r"every order was refused.*expiry_not_after_open.*2"):
        run(ctx, spread_chain(), [order(expiration=0), order(expiration=0)])
    with pytest.raises(ValueError, match="sold_leg_no_bid"):
        chain, orders = refusal_world()
        run(ctx, chain, [o for o in orders if o["symbol"] == "A"])


# -- post-solve labels and descriptive groups --------------------------------------------------

def test_strategy_labels_preserve_outer_size_and_group_only_closed_pnl(ctx):
    chain = spread_chain("CLOSED")
    chain += [row("OPEN", 0, 95, "put", .9, 1.1, 101, expiration=6),
              row("OPEN", 0, 100, "put", 2., 2.2, 101, expiration=6),
              row("MISSING", 0, 95, "put", .9, 1.1, 101),
              row("MISSING", 0, 100, "put", 2., 2.2, 101)]
    out = run(ctx, chain, [order("CLOSED"), order("OPEN", expiration=6), order("MISSING")])
    assert [t["status"] for t in out["trades"]] == ["closed", "open_at_end", "unsettled"]
    for trade in out["trades"]:
        label = trade["option_strategy"]
        assert label["name"] == "bull_put_spread" and label["units"] == 2
        assert [leg["quantity"] for leg in label["legs"]] == [2, -2]
        assert label["input_contract_count"] == label["net_contract_count"] == 4
        assert trade["structure"] == "put_spread"
    (group,) = out["summary"]["strategy_groups"]
    assert group == {
        "name": "bull_put_spread", "family": "vertical", "variant": None,
        "opened": 3, "closed": 1, "open_at_end": 1, "unsettled": 1,
        "gross_contracts_opened": 12, "unbounded_loss_opened": 0,
        "closed_pnl_usd": pytest.approx(-422.6), "closed_option_pnl_usd": pytest.approx(-422.6),
        "closed_fees_usd": pytest.approx(2.6), "option_wins": 0, "option_losses": 1, "option_flats": 0,
        "mean_closed_option_pnl_usd": pytest.approx(-422.6), "closed_option_win_rate": 0.}


def test_strategy_groups_with_no_closed_trade_have_no_mean_or_win_rate(ctx):
    out = run(ctx, [r for r in spread_chain() if r["date"] < day(4).isoformat()], [order()])
    (group,) = out["summary"]["strategy_groups"]
    assert group["closed"] == 0 and group["open_at_end"] == 1
    assert group["closed_option_pnl_usd"] == group["closed_pnl_usd"] == 0.
    assert group["mean_closed_option_pnl_usd"] is group["closed_option_win_rate"] is None
    assert group["option_wins"] == group["option_losses"] == group["option_flats"] == 0


def test_strategy_flat_option_book_keeps_gross_fees_and_is_never_cash(ctx):
    chain = [row("ABC", 0, 100, "call", 2., 3., 101),
             row("ABC", 4, 100, "call", 10., 10.1, 110)]
    out = run(ctx, chain, [order(strikes=(100, 100), structure="offset")],
              structures={"offset": [["call", 1], ["call", -1]]}, contracts=3)
    (trade,) = out["trades"]
    label = trade["option_strategy"]
    assert label["name"] == "flat_option_book" and label["units"] == 0
    assert label["input_contract_count"] == 6 and label["net_contract_count"] == 0
    assert trade["pnl_usd"] == pytest.approx(-303.9)
    group = out["summary"]["strategy_groups"][0]
    assert group["gross_contracts_opened"] == 6 and group["closed_fees_usd"] == pytest.approx(3.9)
    assert group["closed_option_pnl_usd"] == pytest.approx(-303.9)


def test_strategy_groups_separate_sizes_wings_and_signed_outcomes(ctx):
    structures = {"a": [["put", 1], ["put", -1], ["call", -1], ["call", 1]],
                  "b": [["put", 2], ["put", -2], ["call", -2], ["call", 2]]}
    chain, orders = [], []
    for symbol, strikes, structure, spot in (
            ("A", (80, 90, 110, 120), "a", 100),
            ("B", (80, 90, 110, 120), "b", 130),
            ("C", (80, 90, 110, 125), "a", 100)):
        orders.append(order(symbol, strikes, structure))
        for right, strike, market in zip(("put", "put", "call", "call"), strikes,
                                        ((.9, 1.1), (2., 2.2), (2., 2.2), (.9, 1.1))):
            chain.append(row(symbol, 0, strike, right, *market, 100))
            chain.append(row(symbol, 4, strike, right, .01, .02, spot))
    out = run(ctx, chain, orders, structures=structures, contracts=1)
    groups = out["summary"]["strategy_groups"]
    equal, unequal = groups
    assert equal["variant"] == "equal_wings" and unequal["variant"] == "unequal_wings"
    # A earns 180 - 2.6; B earns 360 - 2000 - 5.2. Sizes share the anatomy group.
    assert equal["opened"] == equal["closed"] == 2 and equal["gross_contracts_opened"] == 12
    assert equal["closed_option_pnl_usd"] == pytest.approx(177.4 - 1645.2)
    assert equal["option_wins"] == equal["option_losses"] == 1 and equal["option_flats"] == 0
    assert equal["closed_option_win_rate"] == .5
    assert equal["mean_closed_option_pnl_usd"] == pytest.approx((177.4 - 1645.2)/2)
    assert unequal["closed"] == 1 and unequal["closed_option_pnl_usd"] == pytest.approx(177.4)


def test_strategy_groups_keep_option_and_hedge_results_distinct(ctx):
    chain, _ = hedge_world(up_days=21)
    out = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.,
              hedge={"rebalance": "daily", "rate": RATE})
    trade = out["trades"][0]
    group = out["summary"]["strategy_groups"][0]
    assert trade["option_strategy"]["name"] == group["name"] == "long_straddle"
    assert group["closed_option_pnl_usd"] == pytest.approx(trade["option_pnl_usd"])
    assert group["closed_pnl_usd"] == pytest.approx(trade["option_pnl_usd"] + trade["hedge_pnl_usd"])
    assert abs(group["closed_option_pnl_usd"] - group["closed_pnl_usd"]) > 300.


def test_strategy_groups_count_flat_pnl_and_unbounded_loss(ctx):
    chain = [row("ABC", 0, 100, "call", 1., 1.1, 100),
             row("ABC", 4, 100, "call", 1., 1.1, 101)]
    out = run(ctx, chain, [order(strikes=(100,), structure="naked_call")],
              contracts=1, fee_per_contract=0.)
    (group,) = out["summary"]["strategy_groups"]
    assert group["name"] == "short_call" and group["unbounded_loss_opened"] == 1
    assert group["option_flats"] == 1 and group["option_wins"] == group["option_losses"] == 0
    assert group["closed_option_pnl_usd"] == group["mean_closed_option_pnl_usd"] == 0.
    assert group["closed_option_win_rate"] == 0.



def test_funded_account_contributions_overlap_and_atomic_admission():
    """Deposits are not profit; outstanding risk consumes shared capital."""
    from dskit.pipeline.libs import option_ledger as pack

    assert hasattr(pack, "FundedOptionAccount"), "missing funded shared account"
    account = pack.FundedOptionAccount(10000., 1000., 14, "2019-01-02")
    assert account.advance("2019-01-02", {}) == 0.
    a = {"id": "a", "symbol": "X", "expiry": "2019-02-01", "reserve": 2000., "credit": 200.}
    limits = [{"members": ["X", "Y"], "upper": 2500.}]
    assert account.admit("2019-01-02", [a], limits)
    assert account.funding == 10000. and account.cash == 10200.
    assert account.remaining(["X", "Y"], 1.) == 8000.
    before = account.cash
    assert not account.admit("2019-01-02", [
        {"id": "b", "symbol": "Y", "expiry": "2019-02-01", "reserve": 3000., "credit": -3000.}], limits)
    assert account.cash == before and set(account.open) == {"a"}
    assert account.advance("2019-01-16", {}) == 1000.
    assert account.advance("2019-02-01", {"a": -1500.}) == 1000.
    assert account.funding == 10500. and account.cash == 10500.
    assert account.contributions == 12000. and account.realized == -1500.
    assert not account.open



def test_funded_account_invalid_settlement_and_debit_are_atomic():
    """A missed maturity or unfunded guaranteed-payoff debit is never admitted."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(100., 10., 14, "2019-01-02")
    with pytest.raises(ValueError):
        account.admit("2019-01-02", [
            {"id": "box", "symbol": "X", "expiry": "2019-02-01", "reserve": 0., "credit": -150.}],
            [{"members": ["X"], "upper": 100.}])
    assert account.cash == 100. and not account.open
    assert account.admit("2019-01-02", [
        {"id": "a", "symbol": "X", "expiry": "2019-01-16", "reserve": 50., "credit": 10.}],
        [{"members": ["X"], "upper": 100.}])
    with pytest.raises(ValueError):
        account.advance("2019-01-16", {})
    assert account.contributions == 100. and account.cash == 110.
    with pytest.raises(ValueError):
        account.advance("2019-01-17", {"a": 0.})
    with pytest.raises(ValueError):
        account.advance("2019-01-16", {"a": -60.})
    assert account.advance("2019-01-16", {"a": -50.}) == 10.
    assert account.cash == 60.

def test_standard_split_converts_open_contracts_on_effective_date(ctx):
    """The split changes held contracts, not the original fill or its fee."""
    chain = [row("ABC", 0, 610, "call", 10.0, 11.0, 600.0)]
    chain += [row("ABC", i, 61, "call", bid, bid + 0.2, under)
              for i, bid, under in [(1, 2.0, 62.0), (2, 3.0, 64.0),
                                    (3, 5.0, 66.0), (4, 8.9, 70.0)]]
    event = {"symbol": "ABC", "root_before": "ABC", "root_after": "ABC",
             "deliverable_shares": 100, "published": "2020-02-28",
             "effective": day(1).isoformat(), "ratio": 10, "strike_divisor": 10,
             "multiplier": 100, "basis_before": 0.1, "basis_after": 1.0}
    out = OptionStructureLedger("ledger", BASE).run(
        ctx, {"chain": chain, "orders": [order(strikes=(610,), structure="naked_call")],
              "adjustments": [event]})
    trade = out["trades"][0]
    assert trade["strikes"] == [610.0] and trade["contracts"] == 2
    assert trade["premium_usd"] == 2000.0
    assert trade["open_fees_usd"] == 1.3
    assert out["marks"][1]["carried"] is False
    assert out["marks"][1]["mark_value_usd"] == pytest.approx(-4200.0)
    assert trade["close_cash_usd"] == pytest.approx(-18000.0)
    assert trade["pnl_usd"] == pytest.approx(-16001.3)


@pytest.mark.parametrize("change", [
    {"root_after": "ABC1"},
    {"deliverable_shares": 1000},
    {"ratio": 1},
    {"strike_divisor": 5},
    {"multiplier": 10},
    {"basis_after": 2.},
    {"published": "2020-03-02"},
])
def test_standard_split_refuses_nonstandard_or_inconsistent_event(change):
    """Only a same-root standard integer conversion may change held contracts."""
    from dskit.pipeline.libs.option_ledger import StandardSplitAdjustment
    event = {"symbol": "ABC", "root_before": "ABC", "root_after": "ABC",
             "deliverable_shares": 100, "published": "2020-02-28",
             "effective": "2020-03-01", "ratio": 10, "strike_divisor": 10,
             "multiplier": 100, "basis_before": 0.1, "basis_after": 1.}
    event.update(change)
    with pytest.raises(ValueError, match="unsupported"):
        StandardSplitAdjustment.parse([event], 100)


# -- the fixed forward hedge (ADR-0312 Amendment 1, S2) ----------------------------------------
# Units and the parity forwards are INPUTS: the order carries the book's held shares and the child
# supplies F_t per (order, day) through ``hedge_forwards``. The ledger computes no forward and no
# delta; the cost rule is StaticDeltaHedge.carry_costs, imported.

from dskit.pipeline.option_exposure import StaticDeltaHedge  # noqa: E402

FIXED = {"rebalance": "fixed", "instrument": "forward", "fee_per_share": 0.0, "half_spread_bps": 0.0}
HEDGE_ORDER_FIELDS = {**ORDER_FIELDS, "hedge_units": "hedge_units"}
UNITS = -50.0


def fixed_order(units=UNITS, **extra):
    return {**HEDGE_ORDER, "hedge_units": units, **extra}


def forwards(path, order_index=0, carried=(), skip=(), last=DAYS - 1):
    """The child's parity forwards: spot carried at the rate, a distinct F_t each day."""
    return [{"order": order_index, "date": day(i).isoformat(),
             "forward": path[i] * math.exp(RATE * (DAYS - i) / 365) * (1.0 + 0.001 * i),
             "carried": i in carried}
            for i in range(last + 1) if i not in skip]


def fwd(path, i):
    return path[i] * math.exp(RATE * (DAYS - i) / 365) * (1.0 + 0.001 * i)


def runf(ctx, chain, orders, rows, **over):
    params = {**BASE, "contracts": 1, "fee_per_contract": 0.0, "order_fields": HEDGE_ORDER_FIELDS,
              "hedge": FIXED, **over}
    inputs = {"chain": chain, "orders": orders}
    if rows is not None:
        inputs["hedge_forwards"] = rows
    return OptionStructureLedger("ledger", params).run(ctx, inputs)


def test_absent_fixed_forward_options_leave_every_existing_output_byte_identical(ctx):
    """Parity: sha256 of full outputs, pinned on unmodified main 9e6f5cf (equal to the old S2 pins).

    ADR-0337 adds three trade fields; without them every output is the pinned one, so every older field
    and value is unchanged.
    """
    import hashlib
    import json

    added = ("open_mid_usd", "close_mid_usd", "execution_cost_usd")

    def digest(out):
        assert all(set(added) <= set(t) for t in out["trades"])
        out = {**out, "trades": [{k: v for k, v in t.items() if k not in added} for t in out["trades"]]}
        return hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode()).hexdigest()[:16]
    chain, _ = hedge_world(up_days=21)
    pinned = {
        "none": (None, "2de2a3131d18d75e"),
        "daily": ({"rebalance": "daily", "rate": RATE}, "ae9a156883627877"),
        "every_n": ({"rebalance": "every_n", "every_n": 5, "rate": RATE}, "45830ca1aaa03a24"),
        "threshold": ({"rebalance": "threshold", "threshold": 5.0, "rate": RATE,
                       "fee_per_share": 0.01}, "e0f51fabc05ba6c6")}
    for name, (hedge, want) in pinned.items():
        over = {"hedge": hedge} if hedge else {}
        assert digest(run(ctx, chain, [HEDGE_ORDER], **over)) == want, name
    assert digest(run(ctx, spread_chain(), [order()])) == "d0419059f207beaa"


def test_forward_fields_are_absent_when_no_forward_hedge_and_the_old_columns_stay(ctx):
    chain, _ = hedge_world(up_days=21)
    for over in ({}, {"hedge": {"rebalance": "daily", "rate": RATE}}):
        out = run(ctx, chain, [HEDGE_ORDER], **over)
        rows = [out["trades"][0], *out["marks"]]
        assert all("hedge_reference" not in r and "mark_forward_carried" not in r for r in rows)
        assert "mark_forward_carried" not in out["summary"].get("hedge", {})
        for column in ("hedge_pnl_usd", "hedge_dividend_usd"):
            assert column in out["trades"][0] and column in out["marks"][0]
        assert "hedge_fees_usd" in out["trades"][0] and "hedge_shares" in out["marks"][0]
    plain = run(ctx, chain, [HEDGE_ORDER])
    assert plain["trades"][0]["hedge_fees_usd"] == 0.0
    assert all(m["hedge_shares"] == 0.0 and m["hedge_pnl_usd"] == 0.0 for m in plain["marks"])


@pytest.mark.parametrize("units", [UNITS, 37.0])
def test_a_fixed_forward_settles_units_times_settle_minus_reference_with_no_entry_cash(ctx, units):
    chain, path = hedge_world(up_days=21)
    plain = run(ctx, chain, [HEDGE_ORDER], contracts=1, fee_per_contract=0.0)
    out = runf(ctx, chain, [fixed_order(units)], forwards(path))
    trade, ref = out["trades"][0], fwd(path, 0)
    assert trade["hedge_pnl_usd"] == pytest.approx(units * (path[-1] - ref), rel=1e-12)
    assert trade["hedge_reference"] == ref
    assert trade["hedge_dividend_usd"] == 0.0
    assert trade["premium_usd"] == plain["trades"][0]["premium_usd"]          # no cash at entry
    assert trade["option_pnl_usd"] == pytest.approx(plain["trades"][0]["option_pnl_usd"])
    assert trade["pnl_usd"] == pytest.approx(trade["option_pnl_usd"] + trade["hedge_pnl_usd"])


def test_the_mark_is_units_times_the_supplied_forward_minus_the_reference_not_spot(ctx):
    chain, path = hedge_world(up_days=18, seed=5)
    out = runf(ctx, chain, [fixed_order()], forwards(path))
    ref = fwd(path, 0)
    assert out["marks"][0]["hedge_pnl_usd"] == 0.0                             # day 0: no carry artifact
    assert out["marks"][0]["hedge_reference"] == ref
    for i, m in enumerate(out["marks"][:-1]):
        assert m["hedge_pnl_usd"] == pytest.approx(UNITS * (fwd(path, i) - ref), rel=1e-12, abs=1e-12)
        assert m["hedge_pnl_usd"] != pytest.approx(UNITS * (path[i] - ref)) or i == 0
    assert out["marks"][-1]["hedge_pnl_usd"] == out["trades"][0]["hedge_pnl_usd"]
    assert out["marks"][-1]["hedge_pnl_usd"] == pytest.approx(UNITS * (path[-1] - ref))


def test_a_fixed_hedge_holds_its_units_and_never_rebalances(ctx):
    chain, path = hedge_world(up_days=18, seed=5)
    out = runf(ctx, chain, [fixed_order()], forwards(path))
    assert [m["hedge_shares"] for m in out["marks"][:-1]] == [UNITS] * DAYS
    assert out["marks"][-1]["hedge_shares"] == 0.0                             # settled
    assert out["summary"]["hedge"]["rebalances"] == 0
    assert out["summary"]["hedge"]["skipped"] == {}


def test_a_fixed_forward_pays_no_dividend_cash(ctx):
    chain, path = hedge_world(up_days=18, seed=5)
    params = {**BASE, "contracts": 1, "fee_per_contract": 0.0, "order_fields": HEDGE_ORDER_FIELDS,
              "hedge": FIXED}
    out = OptionStructureLedger("ledger", params).run(
        None, {"chain": chain, "orders": [fixed_order()], "hedge_forwards": forwards(path),
               "dividends": [{"symbol": "ABC", "date": day(10).isoformat(), "dividend_amount": 0.5}]})
    assert out["trades"][0]["hedge_dividend_usd"] == 0.0
    assert out["trades"][0]["hedge_pnl_usd"] == pytest.approx(UNITS * (path[-1] - fwd(path, 0)))


@pytest.mark.parametrize("units", [UNITS, 37.0])
def test_costs_are_the_imported_carry_costs_fee_both_legs_half_spread_both_prices_borrow_zero(ctx, units):
    chain, path = hedge_world(up_days=21)
    hedge = {**FIXED, "fee_per_share": 0.02, "half_spread_bps": 7.0}
    out = runf(ctx, chain, [fixed_order(units)], forwards(path), hedge=hedge)
    rule = StaticDeltaHedge({"hedge_fee_per_share": 0.02, "hedge_half_spread_bps": 7.0,
                             "hedge_borrow_rate": 0.9})
    ref = fwd(path, 0)
    want = rule.carry_costs(units, ref, path[-1], DAYS)["trade_costs"]
    free = runf(ctx, chain, [fixed_order(units)], forwards(path))["trades"][0]
    trade = out["trades"][0]
    assert want == pytest.approx(abs(units) * (0.04 + (ref + path[-1]) * 7.0 / 1e4))
    assert trade["hedge_fees_usd"] == pytest.approx(want, rel=1e-12)       # no borrow, though rate 0.9 exists
    assert trade["fees_usd"] == pytest.approx(want)
    assert trade["pnl_usd"] == pytest.approx(free["pnl_usd"] - want)
    # the entry half is on the open row (fee and half-spread at F_fill), all of it on the settle row
    entry = rule.carry_costs(units, ref, ref, DAYS)["trade_costs"] / 2
    assert out["marks"][0]["pnl_usd"] == pytest.approx(out["marks"][0]["option_pnl_usd"] - entry)
    assert out["marks"][-1]["pnl_usd"] == pytest.approx(trade["pnl_usd"])


@pytest.mark.parametrize(("units", "held"), [(-288.6, -288), (-288.4, -288), (288.9, 288), (0.7, 0)])
def test_round_units_truncates_toward_zero_not_half_away_or_half_even(ctx, units, held):
    chain, path = hedge_world(up_days=21)
    out = runf(ctx, chain, [fixed_order(units)], forwards(path),
               hedge={**FIXED, "round_units": True})
    assert out["marks"][0]["hedge_shares"] == held
    assert out["trades"][0]["hedge_pnl_usd"] == pytest.approx(held * (path[-1] - fwd(path, 0)), abs=1e-9)
    raw = runf(ctx, chain, [fixed_order(units)], forwards(path))
    assert raw["marks"][0]["hedge_shares"] == units                             # off: units as supplied


def test_a_fixed_forward_exit_unwinds_at_the_exit_day_forward_with_the_closing_cost(ctx):
    chain, path = hedge_world(up_days=21)
    hedge = {**FIXED, "fee_per_share": 0.02, "half_spread_bps": 7.0}
    out = runf(ctx, chain, [fixed_order(exit=day(12).isoformat())], forwards(path), hedge=hedge,
               close_rule="exit", order_fields={**HEDGE_ORDER_FIELDS, "exit": "exit"})
    trade, ref = out["trades"][0], fwd(path, 0)
    rule = StaticDeltaHedge({"hedge_fee_per_share": 0.02, "hedge_half_spread_bps": 7.0,
                             "hedge_borrow_rate": 0.0})
    assert trade["reason_closed"] == "exit"
    assert trade["hedge_pnl_usd"] == pytest.approx(UNITS * (fwd(path, 12) - ref), rel=1e-12)
    assert trade["hedge_pnl_usd"] != pytest.approx(UNITS * (path[12] - ref))      # not last spot
    assert trade["hedge_fees_usd"] == pytest.approx(
        rule.carry_costs(UNITS, ref, fwd(path, 12), 12)["trade_costs"])


def test_a_missing_forward_row_refuses_the_hedged_order_and_never_falls_back_to_spot(ctx):
    chain, path = hedge_world(up_days=21)
    # no row at all, and none on the open day: the order is refused at open, counted
    for rows in (None, forwards(path, skip=(0,))):
        with pytest.raises(ValueError, match="hedge_forward_missing"):
            runf(ctx, chain, [fixed_order()], rows)
    second = fixed_order()
    out = runf(ctx, chain, [second, fixed_order()],
               forwards(path, order_index=1))                                   # order 0 has no rows
    assert out["summary"]["refused_at_open"] == {"hedge_forward_missing": 1}
    assert [t["order_index"] for t in out["trades"]] == [1]
    # a mark day without a row carries the last forward, flagged and counted under the stable code
    out = runf(ctx, chain, [fixed_order()], forwards(path, skip=(7,)))
    assert out["trades"][0]["hedge_forward_missing"] == 1 and out["trades"][0]["mark_forward_carried"] == 1
    flagged = [m for m in out["marks"] if m["mark_forward_carried"]]
    assert [m["date"] for m in flagged] == [day(7).isoformat()]
    assert flagged[0]["hedge_pnl_usd"] == out["marks"][[m["date"] for m in out["marks"]].index(day(6).isoformat())]["hedge_pnl_usd"]
    # the exit day needs its row: without it the exit is REFUSED under a stable code (S3 note) and the
    # trade runs on to its expiration, where the forward settles at the underlying
    out = runf(ctx, chain, [fixed_order(exit=day(12).isoformat())], forwards(path, skip=(12,)),
               close_rule="exit", order_fields={**HEDGE_ORDER_FIELDS, "exit": "exit"})
    assert out["summary"]["exit_refused"] == {"hedge_forward_missing": 1}
    assert out["trades"][0]["reason_closed"] == "expiry" and out["trades"][0]["exit_refused"] is True
    runf(ctx, chain, [fixed_order()], forwards(path, last=DAYS - 1))             # no expiry-day row: fine


def test_carried_marks_are_counted_and_flagged_not_hidden(ctx):
    chain, path = hedge_world(up_days=21)
    out = runf(ctx, chain, [fixed_order()], forwards(path, carried=(3, 4, 9)))
    assert out["trades"][0]["mark_forward_carried"] == 3
    assert out["summary"]["hedge"]["mark_forward_carried"] == 3
    flagged = [i for i, m in enumerate(out["marks"]) if m["mark_forward_carried"]]
    assert flagged == [3, 4, 9]
    clean = runf(ctx, chain, [fixed_order()], forwards(path))
    assert clean["trades"][0]["mark_forward_carried"] == 0
    assert clean["summary"]["hedge"]["mark_forward_carried"] == 0


def test_a_fixed_forward_order_without_hedge_units_or_with_bad_forward_rows_refuses(ctx):
    chain, path = hedge_world(up_days=21)
    bare = {k: v for k, v in HEDGE_ORDER.items()}
    with pytest.raises(ValueError, match="hedge_units"):
        runf(ctx, chain, [bare], forwards(path))
    good = forwards(path)
    for bad in ([{**good[0], "forward": -1.0}, *good[1:]], [{**good[0], "forward": float("nan")}, *good[1:]],
                [*good, good[3]], [{**good[0], "date": "nope"}, *good[1:]],
                [{k: v for k, v in good[0].items() if k != "carried"}, *good[1:]]):
        with pytest.raises(ValueError, match="hedge_forwards"):
            runf(ctx, chain, [fixed_order()], bad)


@pytest.mark.parametrize("hedge", [
    {"rebalance": "fixed"},                                                  # fixed needs the forward
    {"rebalance": "daily", "instrument": "forward", "fee_per_share": 0.0, "half_spread_bps": 0.0},
    {"rebalance": "fixed", "instrument": "swap"},
    {**FIXED, "every_n": 3}, {**FIXED, "threshold": 1.0}, {**FIXED, "rate": 0.01},
    {**FIXED, "ratio": 0.5}, {**FIXED, "round_units": "yes"}, {**FIXED, "bogus": 1},
    {"rebalance": "fixed", "instrument": "forward", "fee_per_share": 0.0},   # half-spread required
    {"rebalance": "fixed", "instrument": "forward", "half_spread_bps": 0.0},  # fee required
    {**FIXED, "half_spread_bps": -1.0}, {**FIXED, "half_spread_bps": True},
    {**FIXED, "fee_per_share": -0.1}, {**FIXED, "borrow_rate": 0.01},
    {"rebalance": "daily", "round_units": True}, {"rebalance": "daily", "half_spread_bps": 1.0},
    {"rebalance": "daily", "instrument": "stock", "bogus": 1}])
def test_fixed_forward_params_are_rejected(hedge):
    params = {**BASE, "order_fields": HEDGE_ORDER_FIELDS, "hedge": hedge}
    assert OptionStructureLedger.validate_params(params)
    with pytest.raises(ConfigError):
        OptionStructureLedger("ledger", params)


def test_the_order_field_hedge_units_is_declared_exactly_when_the_forward_hedge_is():
    ok = {**BASE, "order_fields": HEDGE_ORDER_FIELDS, "hedge": FIXED}
    assert OptionStructureLedger.validate_params(ok) == []
    assert OptionStructureLedger.validate_params({**ok, "order_fields": ORDER_FIELDS})
    assert OptionStructureLedger.validate_params({**ok, "hedge": {"rebalance": "daily"}})
    assert OptionStructureLedger.validate_params(
        {**BASE, "order_fields": ORDER_FIELDS, "hedge": FIXED})


def test_the_stock_instrument_named_explicitly_is_the_existing_hedge(ctx):
    chain, _ = hedge_world(up_days=21)
    a = run(ctx, chain, [HEDGE_ORDER], hedge={"rebalance": "daily", "rate": RATE})
    b = run(ctx, chain, [HEDGE_ORDER],
            hedge={"rebalance": "daily", "instrument": "stock", "rate": RATE})
    assert a == b


# ADR-0314: causal, fully cash-funded long-stock inventory; all inputs synthetic.
def _daily_stock_inputs(deltas=(-5, 0, 0, 0, 0), prices=(100, 100, 110, 110, 110)):
    sessions = [f"2020-03-{n:02d}" for n in range(2, 7)]
    return {"sessions": sessions, "symbols": ["ABC"], "decision_dates": [sessions[0]],
            "coverage": {"raw_prices": True, "dividends_complete": True,
                         "corporate_actions": "none"},
            "cash": [{"date": d, "free_cash": 1000.} for d in sessions],
            "market": [{"date": d, "symbol": "ABC", "delta_sh": delta,
                        "active": delta != 0, "known_at": d,
                        "execution_price": price, "close": price}
                       for d, delta, price in zip(sessions, deltas, prices)],
            "dividends": []}


def _daily_stock_run(ctx, inputs, **params):
    import dskit.pipeline.libs.option_ledger as ledger
    assert hasattr(ledger, "DailyStockHedge"), "missing causal daily inventory replay"
    config = {"ratio": 1., "fee_per_share": 0., "half_spread_bps": 0.,
              "capital_charge_rate": 0., "name_cap_usd": 10000.,
              "gross_cap_usd": 10000., "settlement_lag_sessions": 2}
    return ledger.DailyStockHedge("daily_stock", {**config, **params}).run(ctx, inputs)


def test_daily_stock_causal_cash_settlement_oracle(ctx):
    out = _daily_stock_run(ctx, _daily_stock_inputs())
    assert [(r["date"], r["shares"]) for r in out["trades"]] == [
        ("2020-03-03", 5), ("2020-03-04", -5)]
    assert [r["available_cash"] for r in out["daily"]] == [1000, 500, 500, 500, 1050]
    assert [r["sale_receivables"] for r in out["daily"]] == [0, 0, 550, 550, 0]
    assert out["summary"]["stock_pnl_usd"] == 50
    assert out["summary"]["open_shares"] == {"ABC": 0}


def test_daily_stock_costs_dividends_and_capital_by_hand(ctx):
    inputs = _daily_stock_inputs()
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": "2020-03-06", "amount": 2.}]
    out = _daily_stock_run(ctx, inputs, fee_per_share=1., half_spread_bps=100.,
                           capital_charge_rate=.365)
    # Buy cost 5*(1+1)=10; sell cost 5*(1+1.10)=10.50; one overnight costs .50.
    assert out["summary"]["trade_costs_usd"] == 20.5
    assert out["summary"]["capital_charge_usd"] == .5
    assert out["summary"]["dividend_income_usd"] == 10
    assert out["summary"]["stock_pnl_usd"] == 39
    assert out["daily"][2]["dividend_receivables"] == 10
    assert out["daily"][2]["available_cash"] == 479
    assert out["daily"][-1]["available_cash"] == 1039


def test_daily_stock_no_current_exposure_or_close_lookahead(ctx):
    original = _daily_stock_inputs()
    _daily_stock_tail(original)
    expected = _daily_stock_run(ctx, original)["trades"][0]
    original["market"][1].update(delta_sh=-9, active=True, close=12345.)
    actual = _daily_stock_run(ctx, original)["trades"][0]
    assert actual == expected


def test_daily_stock_decision_skip_does_not_defer_old_signal(ctx):
    inputs = _daily_stock_inputs(deltas=(-5, 0, 0, 0, 0))
    inputs["decision_dates"].append("2020-03-03")
    out = _daily_stock_run(ctx, inputs)
    assert out["trades"] == []
    # A fresh decision-day signal may execute the following non-decision day.
    inputs["market"][1].update(delta_sh=-2, active=True)
    inputs["market"][2].update(delta_sh=-2, active=True)
    inputs["market"][3].update(delta_sh=-2, active=True)
    out = _daily_stock_run(ctx, inputs)
    assert [(r["date"], r["shares"]) for r in out["trades"]] == [("2020-03-04", 2)]


@pytest.mark.parametrize("delta,ratio", [(20, 1.), (-5, 0.)])
def test_daily_stock_positive_delta_or_zero_ratio_never_buys(ctx, delta, ratio):
    out = _daily_stock_run(ctx, _daily_stock_inputs(deltas=(delta,)*5), ratio=ratio)
    assert out["trades"] == []
    assert out["summary"]["stock_pnl_usd"] == 0


def test_daily_stock_caps_priority_cash_persistence_and_pure_replay(ctx):
    import copy
    inputs = _daily_stock_inputs(deltas=(-8.9,)*5, prices=(100,)*5)
    inputs["symbols"] = ["XYZ", "ABC"]
    inputs["market"] += [{**r, "symbol": "XYZ"} for r in list(inputs["market"])]
    before = copy.deepcopy(inputs)
    out = _daily_stock_run(ctx, inputs, name_cap_usd=600., gross_cap_usd=900.)
    assert [(r["symbol"], r["shares"]) for r in out["trades"]] == [("ABC", 6), ("XYZ", 3)]
    assert out["daily"][-1]["available_cash"] == 100
    assert out["summary"]["open_shares"] == {"ABC": 6, "XYZ": 3}
    assert inputs == before
    inputs["symbols"].reverse()
    inputs["market"].reverse()
    inputs["cash"].reverse()
    assert _daily_stock_run(ctx, inputs, name_cap_usd=600., gross_cap_usd=900.) == out


def test_daily_stock_cash_clips_and_sale_proceeds_do_not_fund_same_day_buy(ctx):
    inputs = _daily_stock_inputs(deltas=(-8, 0, 0, 0, 0), prices=(100,)*5)
    inputs["symbols"].append("XYZ")
    inputs["market"] += [{**r, "symbol": "XYZ", "delta_sh": -8 if i == 1 else 0,
                           "active": i == 1}
                          for i, r in enumerate(list(inputs["market"]))]
    _daily_stock_tail(inputs)
    out = _daily_stock_run(ctx, inputs)
    assert [(r["date"], r["symbol"], r["shares"]) for r in out["trades"]] == [
        ("2020-03-03", "ABC", 8), ("2020-03-04", "ABC", -8),
        ("2020-03-04", "XYZ", 2), ("2020-03-05", "XYZ", -2)]


def test_daily_stock_weekend_charge_and_price_drift_are_disclosed(ctx):
    inputs = _daily_stock_inputs(deltas=(-5,)*5, prices=(100, 100, 120, 120, 120))
    dates = ["2020-03-05", "2020-03-06", "2020-03-09", "2020-03-10", "2020-03-11"]
    inputs["sessions"] = dates
    inputs["decision_dates"] = dates[:1]
    for i, day in enumerate(dates):
        inputs["market"][i].update(date=day, known_at=day)
        inputs["cash"][i]["date"] = day
    out = _daily_stock_run(ctx, inputs, name_cap_usd=500., gross_cap_usd=500.,
                           capital_charge_rate=.365)
    assert out["summary"]["capital_charge_usd"] == pytest.approx(2.7)
    assert out["daily"][2]["gross_cap_breach"] is True
    assert out["daily"][2]["name_cap_breaches"] == ["ABC"]
    assert out["summary"]["open_shares"] == {"ABC": 5}


def test_daily_stock_dividend_on_purchase_day_excludes_new_shares(ctx):
    inputs = _daily_stock_inputs()
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-03",
                            "pay_date": "2020-03-03", "amount": 2.}]
    assert _daily_stock_run(ctx, inputs)["summary"]["dividend_income_usd"] == 0


def test_daily_stock_refuses_negative_cash_after_external_reserve_change(ctx):
    inputs = _daily_stock_inputs()
    inputs["cash"][2]["free_cash"] = 400.
    with pytest.raises(ValueError, match="insufficient settled cash"):
        _daily_stock_run(ctx, inputs)


def test_daily_stock_requires_tail_only_for_actual_trades(ctx):
    inputs = _daily_stock_inputs(deltas=(0, 0, 0, -2, 0))
    with pytest.raises(ValueError, match="incomplete settlement tail"):
        _daily_stock_run(ctx, inputs)
    inputs["market"][3].update(delta_sh=0, active=False)
    assert _daily_stock_run(ctx, inputs)["trades"] == []
    inputs["sessions"] = inputs["sessions"][:1]
    inputs["market"] = inputs["market"][:1]
    inputs["cash"] = inputs["cash"][:1]
    assert _daily_stock_run(ctx, inputs)["summary"]["stock_pnl_usd"] == 0


def test_settlement_due_float_lag_keeps_the_base_refusal():
    from dskit.pipeline.libs.option_ledger import _settlement_due
    calendar = [f"2020-01-{day:02d}" for day in range(1, 21)]
    with pytest.raises(TypeError):
        _settlement_due(calendar, 3, 2.0, set(), "w")


@pytest.mark.parametrize("mutation", [
    lambda x: x["market"].pop(),
    lambda x: x["market"].append(dict(x["market"][0])),
    lambda x: x["market"][0].update(known_at="2020-03-03"),
    lambda x: x["market"][0].update(delta_sh=float("nan")),
    lambda x: x["market"][0].update(active=False),
    lambda x: x["market"][0].update(execution_price=0),
    lambda x: x["market"][0].update(close=float("inf")),
    lambda x: x["market"][0].update(assignment=100),
    lambda x: x["cash"].pop(),
    lambda x: x["cash"].append(dict(x["cash"][0])),
    lambda x: x["sessions"].reverse(),
    lambda x: x["symbols"].append("ABC"),
    lambda x: x["decision_dates"].append("2020-03-01"),
    lambda x: x["decision_dates"].append("2020-03-02"),
    lambda x: x["coverage"].update(raw_prices=False),
    lambda x: x["coverage"].update(corporate_actions="split"),
    lambda x: x["coverage"].update(dividends_complete=False),
    lambda x: x["dividends"].append({"symbol": "ABC", "ex_date": "2020-03-04",
                                    "pay_date": "2020-03-09", "amount": 1.}),
    lambda x: x["coverage"].update(corporate_actions=[
        {"symbol": ["ABC"], "date": "2020-03-02", "kind": "split"}]),
])
def test_daily_stock_bad_inputs_refuse_atomically(ctx, mutation):
    inputs = _daily_stock_inputs()
    mutation(inputs)
    with pytest.raises(ValueError):
        _daily_stock_run(ctx, inputs)


@pytest.mark.parametrize("params", [{"ratio": 1.1}, {"ratio": True}, {"fee_per_share": -1},
                                    {"half_spread_bps": float("inf")}, {"name_cap_usd": 0},
                                    {"settlement_lag_sessions": 0}, {"borrow_rate": .1}])
def test_daily_stock_config_default_deny(ctx, params):
    with pytest.raises(ConfigError):
        _daily_stock_run(ctx, _daily_stock_inputs(), **params)


def test_daily_stock_existing_greeks_owner_supplies_short_call_signal(ctx):
    from dskit.pipeline.option_exposure import LegGreeks
    owner = LegGreeks({"rate": 0., "multiplier": 100., "min_years": 1e-6, "vol_floor": 0.})
    leg = {"right": "call", "strike": 100., "sign": -1, "quantity": 1,
           "expiry": "2020-04-03"}
    greeks, reason = owner.of(leg, {"bid": 2., "ask": 2.1, "iv": .2},
                             100., 100., "2020-03-02")
    assert reason is None
    assert -52 < greeks["delta_sh"] < -50
    inputs = _daily_stock_inputs(deltas=(greeks["delta_sh"],)*5, prices=(100,)*5)
    for row in inputs["cash"]:
        row["free_cash"] = 10000.
    out = _daily_stock_run(ctx, inputs)
    assert out["summary"]["open_shares"] == {"ABC": 51}
    assert len(out["trades"]) == 1


def _daily_stock_tail(inputs):
    """Add a real later session so late liquidation can settle T+2."""
    day = "2020-03-09"
    inputs["sessions"].append(day)
    inputs["cash"].append({"date": day, "free_cash": 1000.})
    for symbol in inputs["symbols"]:
        previous = next(r for r in reversed(inputs["market"]) if r["symbol"] == symbol)
        inputs["market"].append({**previous, "date": day, "known_at": day,
                                  "delta_sh": 0., "active": False})


def test_daily_stock_deferred_dividend_stays_nonspendable(ctx):
    inputs = _daily_stock_inputs(deltas=(-5, -5, -5, -5, -5), prices=(100,)*5)
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": None, "amount": 2.}]
    out = _daily_stock_run(ctx, inputs, defer_unpaid_dividends=True)
    assert out["summary"]["dividend_receivables"] == 10.
    assert out["daily"][-1]["available_cash"] == 500.
    assert out["summary"]["stock_pnl_usd"] == 10.


def _daily_stock_schedule_spy(monkeypatch):
    """Record every DividendSchedule the hedge builds (ADR-0336 decision 3)."""
    import dskit.pipeline.libs.option_ledger as ledger
    from dskit.pipeline.dividends import DividendSchedule
    built = []

    class Spy(DividendSchedule):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            built.append(self)

    monkeypatch.setattr(ledger, "DividendSchedule", Spy, raising=False)
    return built


def test_daily_stock_reads_dated_dividends_through_the_one_schedule(ctx, monkeypatch):
    built = _daily_stock_schedule_spy(monkeypatch)
    inputs = _daily_stock_inputs()
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": "2020-03-06", "amount": 2.}]
    out = _daily_stock_run(ctx, inputs, fee_per_share=1., half_spread_bps=100.,
                           capital_charge_rate=.365)
    assert len(built) == 1
    assert [(e.symbol, e.ex_date, e.pay_date, e.amount) for e in built[0].events] == [
        ("ABC", "2020-03-04", "2020-03-06", 2.)]
    assert out["summary"]["dividend_income_usd"] == 10  # unchanged by the routing
    assert out["summary"]["stock_pnl_usd"] == 39


def test_daily_stock_deferred_dividend_goes_through_the_one_schedule(ctx, monkeypatch):
    # owner answer 2026-12-01 (1), (3): an unannounced pay date is a DividendEvent too,
    # known on its ex-date and flagged declaration_assumed; the numbers are unchanged.
    built = _daily_stock_schedule_spy(monkeypatch)
    inputs = _daily_stock_inputs(deltas=(-5, -5, -5, -5, -5), prices=(100,)*5)
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": None, "amount": 2.}]
    out = _daily_stock_run(ctx, inputs, defer_unpaid_dividends=True)
    assert [[(e.symbol, e.ex_date, e.pay_date, e.amount, e.known_at, e.declaration_assumed)
             for e in b.events] for b in built] == [
        [("ABC", "2020-03-04", None, 2., "2020-03-04", True)]]
    assert out["summary"]["dividend_receivables"] == 10.
    assert out["daily"][-1]["available_cash"] == 500.
    # the assumption is visible in the output, not only inside the intake
    assert out["summary"]["dividend_declarations_assumed"] == [
        {"symbol": "ABC", "ex_date": "2020-03-04", "known_at": "2020-03-04"}]


def test_daily_stock_without_dividends_has_no_declaration_key(ctx):
    inputs = _daily_stock_inputs(deltas=(-5, -5, -5, -5, -5), prices=(100,)*5)
    inputs["dividends"] = []
    out = _daily_stock_run(ctx, inputs)
    assert "dividend_declarations_assumed" not in out["summary"]


@pytest.mark.parametrize("amount", [None, -1., True, float("nan"), "2"])
def test_daily_stock_deferred_refusals_keep_the_hedge_message(ctx, amount):
    inputs = _daily_stock_inputs()
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": None, "amount": amount}]
    with pytest.raises(ValueError, match="^daily_stock: invalid dividend event$"):
        _daily_stock_run(ctx, inputs, defer_unpaid_dividends=True)


@pytest.mark.parametrize("row", [
    {"symbol": "ABC", "ex_date": "2020-03-04", "pay_date": "2020-03-06", "amount": None},
    {"symbol": "ABC", "ex_date": "2020-03-04", "pay_date": "2020-03-06", "amount": -1.},
    {"symbol": "ABC", "ex_date": "2020-03-04", "pay_date": "2020-03-06", "amount": True},
    {"symbol": "ABC", "ex_date": "2020-03-05", "pay_date": "2020-03-04", "amount": 1.},
])
def test_daily_stock_schedule_refusals_keep_the_hedge_message(ctx, row):
    inputs = _daily_stock_inputs()
    inputs["dividends"] = [row]
    with pytest.raises(ValueError, match="^daily_stock: invalid dividend event$"):
        _daily_stock_run(ctx, inputs)


def test_daily_stock_duplicate_ex_date_refuses_with_the_hedge_message(ctx):
    inputs = _daily_stock_inputs()
    row = {"symbol": "ABC", "ex_date": "2020-03-04", "pay_date": "2020-03-06", "amount": 1.}
    inputs["dividends"] = [row, dict(row, pay_date="2020-03-05")]
    with pytest.raises(ValueError, match="^daily_stock: invalid dividend event$"):
        _daily_stock_run(ctx, inputs)


def test_daily_stock_date_only_settlement_tail(ctx):
    inputs = _daily_stock_inputs(deltas=(-5, -5, -5, 0, 0), prices=(100,)*5)
    inputs["settlement_sessions"] = inputs["sessions"] + ["2020-03-09", "2020-03-10"]
    out = _daily_stock_run(ctx, inputs)
    assert out["trades"][-1]["settlement_date"] == "2020-03-10"
    assert out["daily"][-1]["sale_receivables"] == 500.
    assert out["daily"][-1]["available_cash"] == 500.
    assert len(out["daily"]) == 5


@pytest.mark.parametrize("tail", [[], ["2020-03-09"], ["2020-03-06"], ["2020-03-09", "2020-03-09"]])
def test_daily_stock_invalid_settlement_calendar_refuses(ctx, tail):
    inputs = _daily_stock_inputs(deltas=(-5, -5, -5, 0, 0))
    inputs["settlement_sessions"] = tail
    with pytest.raises(ValueError):
        _daily_stock_run(ctx, inputs)


@pytest.mark.parametrize("deltas", [(-5, -5, 0, 0, 0), (0, -5, 0, 0, 0)])
def test_daily_stock_event_refuses_inventory_or_stale_target(ctx, deltas):
    inputs = _daily_stock_inputs(deltas=deltas)
    inputs["coverage"]["corporate_actions"] = [{"symbol": "ABC", "date": "2020-03-04",
                                               "kind": "unsupported"}]
    with pytest.raises(ValueError, match="corporate action"):
        _daily_stock_run(ctx, inputs)


def test_daily_stock_event_refuses_prior_active_zero_delta(ctx):
    inputs = _daily_stock_inputs(deltas=(0,)*5)
    inputs["market"][0]["active"] = True
    inputs["coverage"]["corporate_actions"] = [{"symbol": "ABC", "date": inputs["sessions"][1],
                                               "kind": "unsupported"}]
    with pytest.raises(ValueError, match="corporate action"):
        _daily_stock_run(ctx, inputs)



def test_daily_stock_event_flat_control(ctx):
    inputs = _daily_stock_inputs(deltas=(0,)*5)
    inputs["coverage"]["corporate_actions"] = [{"symbol": "ABC", "date": "2020-03-04",
                                               "kind": "unsupported"}]
    assert _daily_stock_run(ctx, inputs)["trades"] == []


@pytest.mark.parametrize("sale,holiday,due", [
    ("2019-10-10", "2019-10-14", "2019-10-15"),
    ("2019-10-11", "2019-10-14", "2019-10-16"),
    ("2019-10-14", "2019-10-14", "2019-10-16"),
    ("2019-11-07", "2019-11-11", "2019-11-12"),
    ("2019-11-08", "2019-11-11", "2019-11-13"),
    ("2019-11-11", "2019-11-11", "2019-11-13"),
])
def test_daily_stock_settlement_bank_holiday_oracles(ctx, sale, holiday, due):
    from datetime import date, timedelta
    start = date.fromisoformat(sale)-timedelta(days=10)
    end = date.fromisoformat(due)+timedelta(days=2)
    days = [(start+timedelta(days=i)).isoformat()
            for i in range((end-start).days+1)
            if (start+timedelta(days=i)).weekday() < 5]
    inputs = _daily_stock_inputs()
    inputs["sessions"] = days
    inputs["decision_dates"] = []
    inputs["non_settlement_dates"] = [holiday]
    zero_from = days[days.index(sale)-1]
    inputs["cash"] = [{"date": d, "free_cash": 1000.} for d in days]
    inputs["market"] = [{"date": d, "symbol": "ABC", "delta_sh": -5. if d < zero_from else 0.,
                         "active": d < zero_from, "known_at": d,
                         "execution_price": 100., "close": 100.} for d in days]
    out = _daily_stock_run(ctx, inputs)
    sold = [r for r in out["trades"] if r["shares"] < 0]
    assert len(sold) == 1
    assert (sold[0]["date"], sold[0]["settlement_date"]) == (sale, due)
    for row in out["daily"]:
        if sale <= row["date"] < due:
            assert row["sale_receivables"] == 500.
            assert row["available_cash"] == 500.
        if row["date"] == due:
            assert row["sale_receivables"] == 0.
            assert row["available_cash"] == 1000.


def test_daily_stock_empty_settlement_exclusions_preserve_legacy(ctx):
    inputs = _daily_stock_inputs()
    before = _daily_stock_run(ctx, inputs)
    inputs["non_settlement_dates"] = []
    assert _daily_stock_run(ctx, inputs) == before


@pytest.mark.parametrize("excluded", [None, "2020-03-03", [True], ["2020-3-3"],
                                       ["2020-03-03", "2020-03-03"], ["2020-03-09"]])
def test_daily_stock_invalid_settlement_exclusions(ctx, excluded):
    inputs = _daily_stock_inputs()
    inputs["non_settlement_dates"] = excluded
    with pytest.raises(ValueError):
        _daily_stock_run(ctx, inputs)


def test_daily_stock_insufficient_eligible_tail_only_refuses_trade(ctx):
    inputs = _daily_stock_inputs(deltas=(-5,)*5)
    inputs["non_settlement_dates"] = inputs["sessions"][2:]
    with pytest.raises(ValueError, match="incomplete settlement tail"):
        _daily_stock_run(ctx, inputs)
    for row in inputs["market"]:
        row.update(delta_sh=0., active=False)
    assert _daily_stock_run(ctx, inputs)["trades"] == []


def _availability_market(inputs):
    for row in inputs["market"]:
        row.update(signal_available=True, price_available=True)


def test_daily_stock_unknown_close_preserves_inventory_until_known_zero(ctx):
    inputs = _daily_stock_inputs()
    inputs["settlement_sessions"] = inputs["sessions"] + ["2020-03-09", "2020-03-10"]
    _availability_market(inputs)
    for row in inputs["market"][1:3]:
        row.update(active=True, signal_available=False, delta_sh=None)
    inputs["dividends"] = [{"symbol": "ABC", "ex_date": "2020-03-04",
                            "pay_date": "2020-03-05", "amount": 2}]
    out = _daily_stock_run(ctx, inputs, explicit_availability=True)
    assert [(r["date"], r["shares"]) for r in out["trades"]] == [
        ("2020-03-03", 5), ("2020-03-06", -5)]
    assert out["daily"][2]["residual_delta_sh"] == {"ABC": None}
    assert out["daily"][2]["inventory_usd"] == 550
    assert out["summary"]["dividend_income_usd"] == 10
    assert out["daily"][3]["residual_delta_sh"] == {"ABC": 5}


@pytest.mark.parametrize("update", [
    {"signal_available": 1}, {"price_available": 1},
    {"signal_available": False}, {"signal_available": False, "delta_sh": None},
    {"delta_sh": None}, {"delta_sh": float("nan")},
    {"price_available": False}, {"execution_price": None}, {"close": None},
])
def test_daily_stock_rejects_contradictory_availability(ctx, update):
    inputs = _daily_stock_inputs(deltas=(0,)*5)
    _availability_market(inputs)
    inputs["market"][1].update(update)
    with pytest.raises(ValueError, match="market"):
        _daily_stock_run(ctx, inputs, explicit_availability=True)


@pytest.mark.parametrize("exposure", [None, "stock", "prior", "current", "candidate", "dividend"])
def test_daily_stock_unpriced_action_exposure(ctx, exposure):
    inputs = _daily_stock_inputs(deltas=(0,)*5)
    _availability_market(inputs)
    row = inputs["market"][2]
    row.update(price_available=False, execution_price=None, close=None)
    inputs["coverage"]["corporate_actions"] = [
        {"symbol": "ABC", "date": row["date"], "kind": "unsupported_action_no_anchor"}]
    if exposure == "stock":
        inputs["market"][0].update(delta_sh=-1, active=True)
    elif exposure in ("prior", "current"):
        inputs["market"][1 if exposure == "prior" else 2].update(
            active=True, signal_available=False, delta_sh=None)
    elif exposure == "candidate":
        inputs["market"][1].update(active=True, delta_sh=-1)
    elif exposure == "dividend":
        inputs["dividends"] = [{"symbol": "ABC", "ex_date": row["date"],
                                "pay_date": row["date"], "amount": 1}]
    if exposure:
        with pytest.raises(ValueError, match="corporate action|unavailable"):
            _daily_stock_run(ctx, inputs, explicit_availability=True)
    else:
        out = _daily_stock_run(ctx, inputs, explicit_availability=True)
        assert len(out["daily"]) == len(inputs["sessions"])
        assert out["daily"][2]["inventory_usd"] == 0


def test_daily_stock_skipped_name_leaves_cash_for_alphabetical_candidates(ctx):
    inputs = _daily_stock_inputs(deltas=(-10, -10, -10, -10, -10))
    inputs["symbols"] += ["XYZ"]
    _availability_market(inputs)
    inputs["market"] += [{**row, "symbol": "XYZ"} for row in inputs["market"]]
    inputs["market"][0].update(signal_available=False, delta_sh=None)
    out = _daily_stock_run(ctx, inputs, explicit_availability=True)
    assert [(t["symbol"], t["shares"]) for t in out["trades"]] == [("XYZ", 10)]
    assert out["summary"]["availability"]["suppressed_opens"] == [
        {"date": "2020-03-03", "symbol": "ABC", "signal_date": "2020-03-02",
         "reason": "absent_prior_close_signal"}]
    assert "other fills can change" in out["summary"]["availability"]["cash_allocation"]


def test_mark_carry_with_legs_marks_the_forward_as_of_the_day_its_option_legs_carry(ctx):
    """ADR-0316 Amendment 3: a day with no usable leg quote carries the option mark; ``with_legs`` carries the forward.

    The default (``independent``) marks the forward at the day's supplied level beside yesterday's option mark: here
    the supplied forward doubles on the day the puts are unquoted (a live spot on a day the chain has no rows for the
    book, GME 2021-01-28 / 2021-02-24 in the real archive), so the row books a loss the book never had.
    """
    chain, path = hedge_world(up_days=18, seed=5)
    chain = [r for r in chain if not (r["date"] == day(10).isoformat() and r["right"] == "put")]
    rows = forwards(path)
    rows[10]["forward"] *= 2.0
    old = runf(ctx, chain, [fixed_order()], rows)
    new = runf(ctx, chain, [fixed_order()], rows, hedge={**FIXED, "mark_carry": "with_legs"})
    ref = fwd(path, 0)
    assert old["marks"][10]["carried"] and new["marks"][10]["carried"]
    assert old["marks"][10]["hedge_pnl_usd"] == pytest.approx(UNITS * (2 * fwd(path, 10) - ref))
    assert old["marks"][10]["pnl_usd"] < old["marks"][9]["pnl_usd"] - 4000.
    assert new["marks"][10]["hedge_pnl_usd"] == new["marks"][9]["hedge_pnl_usd"]
    assert new["marks"][10]["pnl_usd"] == new["marks"][9]["pnl_usd"] and new["marks"][10]["mark_forward_carried"]
    assert [m for i, m in enumerate(old["marks"]) if i != 10] == [m for i, m in enumerate(new["marks"]) if i != 10]
    counts = ("mark_forward_carried", "hedge_held_with_legs")
    assert new["trades"][0]["hedge_held_with_legs"] == 1 and "hedge_held_with_legs" not in old["trades"][0]
    assert new["trades"][0]["mark_forward_carried"] == old["trades"][0]["mark_forward_carried"] + 1
    assert ({k: v for k, v in old["trades"][0].items() if k not in counts}
            == {k: v for k, v in new["trades"][0].items() if k not in counts}), "settlement is unchanged"
    # a day the legs quote is marked at the supplied forward under both rules
    clean = runf(ctx, hedge_world(up_days=18, seed=5)[0], [fixed_order()], forwards(path),
                 hedge={**FIXED, "mark_carry": "with_legs"})
    assert clean["marks"] == runf(ctx, hedge_world(up_days=18, seed=5)[0], [fixed_order()], forwards(path))["marks"]


@pytest.mark.parametrize("hedge,problem", [
    ({**FIXED, "mark_carry": "sometimes"}, "mark_carry"),
    ({"rebalance": "daily", "rate": RATE, "mark_carry": "with_legs"}, "mark_carry")])
def test_mark_carry_is_a_forward_key_with_two_values(hedge, problem):
    params = {**BASE, "contracts": 1, "order_fields": HEDGE_ORDER_FIELDS, "hedge": hedge}
    assert any(problem in p for p in OptionStructureLedger.validate_params(params))
    assert not any("mark_carry" in p for p in OptionStructureLedger.validate_params(
        {**params, "hedge": {**FIXED, "mark_carry": "independent"}}))


# -- ADR-0336 item 4: account interest, settlement lags and posted lines --------------------------
# Every figure is written out by hand: act/365 interest on SETTLED cash only, premiums and payouts that
# settle the Nth eligible calendar session later and fund nothing until then, one dated line per movement,
# and settled + unsettled cash reconciled to contributions + posted lines each day.

LAG_CALENDAR = ["2019-01-02", "2019-01-03", "2019-01-04", "2019-01-07", "2019-01-08"]


def _book(key="a", expiry="2019-01-03", reserve=500., credit=100.):
    """One synthetic book on symbol X."""
    return {"id": key, "symbol": "X", "expiry": expiry, "reserve": reserve, "credit": credit}


def _account_script(**policy):
    """Run the pre-ADR scripted sequence; return the account."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 1000., 14, "2019-01-02", **policy)
    account.advance("2019-01-02", {})
    limits = [{"members": ["X", "Y"], "upper": 2500.}]
    account.admit("2019-01-02", [_book("a", "2019-02-01", 2000., 200.)], limits)
    account.admit("2019-01-02", [_book("e", "2019-03-01", 100., .1)], limits)
    account.advance("2019-01-16", {})
    account.close_early("2019-01-16", "e", -.3, close_fees=.2)
    account.advance("2019-02-01", {"a": -1500.})
    return account


def test_funded_account_defaults_reproduce_pre_adr_results_exactly():
    """No policy and the explicit zero policy give today's numbers, plus lines that reconcile."""
    for account in (_account_script(), _account_script(
            cash_rate=None, premium_settlement_lag_sessions=0, exercise_settlement_lag_sessions=0)):
        cash = 10000.
        for move in (200., .1, 1000., -.3-.1, 1000., -1500.-200.):   # today's order of cash moves
            cash += move
        assert account.cash == cash
        assert account.realized == -.3+-1500. and account.funding == 12000.+(-.3+-1500.)
        assert account.deposits == [{"date": "2019-01-16", "amount": 1000.},
                                    {"date": "2019-02-01", "amount": 1000.}]
        assert [(b["id"], b["pnl"], b["close_date"]) for b in account.closed] == [
            ("e", -.3, "2019-01-16"), ("a", -1500., "2019-02-01")]
        assert [(line["date"], line["kind"], line["amount"], line["settles"], line["book"])
                for line in account.lines] == [
            ("2019-01-02", "premium", 200., "2019-01-02", "a"),
            ("2019-01-02", "premium", .1, "2019-01-02", "e"),
            ("2019-01-16", "payout", -.3-.1+.2, "2019-01-16", "e"),
            ("2019-01-16", "fee", -.2, "2019-01-16", "e"),
            ("2019-02-01", "payout", -1700., "2019-02-01", "a")]
        assert not account.pending
        assert [row["date"] for row in account.reconciliation] == ["2019-01-02", "2019-01-16", "2019-02-01"]
        last = account.reconciliation[-1]
        assert last["unsettled"] == 0. and last["reserved"] == 0.
        assert last["cash"] == account.cash and last["equity"] == pytest.approx(account.cash, abs=1e-9)


def test_funded_account_accrues_act365_interest_on_settled_cash():
    """10000 at 3.65% for 10 days is 10.00; the next 10 days accrue on 10210 (credit banked) = 10.21."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", cash_rate=.0365)
    account.advance("2019-01-02", {})
    assert account.lines == []
    account.advance("2019-01-12", {})
    assert account.cash == pytest.approx(10010.) and account.funding == pytest.approx(10010.)
    assert account.lines == [{"date": "2019-01-12", "kind": "interest", "amount": pytest.approx(10.),
                              "settles": "2019-01-12", "book": None}]
    assert account.admit("2019-01-12", [_book(expiry="2019-02-01", credit=200.)],
                         [{"members": ["X"], "upper": 1e6}])
    account.advance("2019-01-22", {})
    assert account.lines[-1]["amount"] == pytest.approx(10.21)
    assert account.cash == pytest.approx(10220.21)
    assert account.funding == pytest.approx(10020.21)            # the open credit never funds


def test_funded_account_premium_lag_funds_nothing_until_it_settles():
    """T+1 with 01-03 not a settlement date: the 01-02 credit settles 01-04 and earns interest only from then."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", cash_rate=.0365,
                                  premium_settlement_lag_sessions=1, settlement_sessions=LAG_CALENDAR,
                                  non_settlement_dates=["2019-01-03"])
    account.advance("2019-01-02", {})
    assert account.admit("2019-01-02", [_book(expiry="2019-01-08", credit=200.)],
                         [{"members": ["X"], "upper": 1e6}])
    assert account.cash == 10000. and account.funding == 10000.
    assert account.pending == [{"due": "2019-01-04", "amount": 200., "book": "a"}]
    assert account.lines == [{"date": "2019-01-02", "kind": "premium", "amount": 200.,
                              "settles": "2019-01-04", "book": "a"}]
    assert account.reconciliation[-1]["unsettled"] == 200.
    account.advance("2019-01-03", {})
    assert account.cash == pytest.approx(10001.)                  # 10000 x .0001 x 1 day
    account.advance("2019-01-04", {})
    assert account.cash == pytest.approx(10001.+1.0001+200.)
    assert account.pending == []


def test_funded_account_refuses_to_skip_a_pending_settlement():
    """An advance past an unsettled date refuses before any change."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", premium_settlement_lag_sessions=2,
                                  settlement_sessions=LAG_CALENDAR)
    account.advance("2019-01-02", {})
    account.admit("2019-01-02", [_book(expiry="2019-01-08")], [{"members": ["X"], "upper": 1e6}])
    with pytest.raises(ValueError, match="pending settlement"):
        account.advance("2019-01-07", {})
    assert account.day == "2019-01-02" and account.cash == 10000.


def test_funded_account_exercise_lag_holds_a_gain_out_of_funding():
    """Expiry 01-03 at P&L 300 (credit 100 banked): the 200 payout settles T+2 on 01-07 and funds nothing before."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", exercise_settlement_lag_sessions=2,
                                  settlement_sessions=LAG_CALENDAR)
    account.advance("2019-01-02", {})
    account.admit("2019-01-02", [_book()], [{"members": ["X"], "upper": 1e6}])
    account.advance("2019-01-03", {"a": 300.})
    assert account.cash == 10100. and account.realized == 300.
    assert account.funding == 10100. and account.remaining(["X"], 1.) == 10100.
    assert account.lines[-1] == {"date": "2019-01-03", "kind": "payout", "amount": 200.,
                                 "settles": "2019-01-07", "book": "a"}
    account.advance("2019-01-04", {})
    assert account.cash == 10100.
    account.advance("2019-01-07", {})
    assert account.cash == 10300. and account.funding == 10300.


def test_funded_account_exercise_lag_payable_binds_at_once():
    """A 500 loss payout pending T+2 reduces funding at once: 10100 settled less 500 owed funds 9600, not 9650."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02", exercise_settlement_lag_sessions=2,
                                  settlement_sessions=LAG_CALENDAR)
    account.advance("2019-01-02", {})
    account.admit("2019-01-02", [_book()], [{"members": ["X"], "upper": 1e6}])
    account.advance("2019-01-03", {"a": -400.})
    assert account.cash == 10100. and account.funding == 9600.
    assert account.reconciliation[-1]["unsettled"] == -500.
    assert not account.admit("2019-01-03", [_book("b", "2019-01-04", 9650., -9650.)],
                             [{"members": ["X"], "upper": 1e6}])
    assert account.admit("2019-01-03", [_book("b", "2019-01-04", 9600., -9600.)], [{"members": ["X"], "upper": 1e6}])
    assert account.cash == 500. and account.reconciliation[-1]["reserved"] == 9600.


def test_funded_account_refuses_a_payout_that_would_settle_before_its_premium():
    """Premium T+2 on a book expiring next session: the payout (T+0) would spend premium not yet arrived."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(1000., 0., 14, "2019-01-02", premium_settlement_lag_sessions=2,
                                  settlement_sessions=LAG_CALENDAR)
    account.advance("2019-01-02", {})
    book = {"id": "a", "symbol": "X", "expiry": "2019-01-03", "reserve": 950., "credit": 900.}
    with pytest.raises(ValueError, match="before its premium"):
        account.admit("2019-01-02", [book], [{"members": ["X"], "upper": 1e6}])
    assert account.open == {} and account.cash == 1000. and account.lines == []
    # an expiry after the premium settles is admitted, and an early close before it is refused
    later = {**book, "expiry": "2019-01-07"}
    assert account.admit("2019-01-02", [later], [{"members": ["X"], "upper": 1e6}])
    account.advance("2019-01-03", {})
    with pytest.raises(ValueError, match="before its premium"):
        account.close_early("2019-01-03", "a", 0.)
    assert "a" in account.open and account.cash == 1000.
    account.advance("2019-01-04", {})
    account.close_early("2019-01-04", "a", 0.)
    assert account.cash == 1000.


def test_funded_account_early_close_posts_payout_and_fee_lines():
    """Close at P&L 50 after 2 of closing fees: cash moves -50, posted as payout -48 and fee -2."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02")
    account.advance("2019-01-02", {})
    account.admit("2019-01-02", [_book(expiry="2019-01-08")], [{"members": ["X"], "upper": 1e6}])
    account.close_early("2019-01-02", "a", 50., close_fees=2.)
    assert account.cash == 10050.
    assert [(line["kind"], line["amount"]) for line in account.lines] == [
        ("premium", 100.), ("payout", -48.), ("fee", -2.)]


def test_funded_account_posts_a_dividend_settling_on_its_pay_date():
    """A 30 dividend dated 01-02 paying 01-07 is unsettled and unfunded until 01-07."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02")
    account.advance("2019-01-02", {})
    account.post("2019-01-02", "dividend", 30., settles="2019-01-07")
    assert account.cash == 10000. and account.funding == 10000.
    assert account.lines == [{"date": "2019-01-02", "kind": "dividend", "amount": 30.,
                              "settles": "2019-01-07", "book": None}]
    account.advance("2019-01-07", {})
    assert account.cash == 10030. and account.funding == 10030.
    account.post("2019-01-07", "fee", -5.)
    assert account.cash == 10025. and account.funding == 10025.


@pytest.mark.parametrize("kind, amount, settles", [
    ("premium", 1., None), ("interest", 1., None), ("fee", 1., None),
    ("dividend", math.nan, None), ("dividend", 1., "2019-01-01"), ("dividend", 1., "2019-1-7")])
def test_funded_account_post_refuses_invalid_lines(kind, amount, settles):
    """Only fee (never positive) and dividend lines are posted from outside, finite, settling no earlier."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02")
    with pytest.raises(ValueError):
        account.post("2019-01-02", kind, amount, settles=settles)
    assert account.lines == [] and account.cash == 10000.


def test_funded_account_refuses_a_day_that_does_not_reconcile():
    """Cash moved outside a posted line is a mismatch, and the account refuses."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-02")
    account.advance("2019-01-02", {})
    account.cash += 1.
    with pytest.raises(ValueError, match="reconcile"):
        account.advance("2019-01-03", {})


@pytest.mark.parametrize("policy", [
    {"unknown": 1},
    {"cash_rate": math.inf},
    {"cash_rate": "0.05"},
    {"premium_settlement_lag_sessions": -1, "settlement_sessions": LAG_CALENDAR},
    {"exercise_settlement_lag_sessions": True, "settlement_sessions": LAG_CALENDAR},
    {"exercise_settlement_lag_sessions": 1.5, "settlement_sessions": LAG_CALENDAR},
    {"premium_settlement_lag_sessions": 1},
    {"premium_settlement_lag_sessions": 1, "settlement_sessions": ["2019-01-03", "2019-01-02"]},
    {"premium_settlement_lag_sessions": 1, "settlement_sessions": LAG_CALENDAR,
     "non_settlement_dates": ["2019-01-05"]},
])
def test_funded_account_refuses_invalid_policy(policy):
    """Unknown keys, nonfinite rates, non-integer lags and a missing or disordered calendar are ConfigErrors."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    with pytest.raises(ConfigError):
        FundedOptionAccount(10000., 0., 14, "2019-01-02", **policy)


def test_funded_account_refuses_an_event_off_or_past_the_calendar():
    """A lagged premium needs the admission date in the calendar and N eligible sessions after it."""
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount

    account = FundedOptionAccount(10000., 0., 14, "2019-01-05", premium_settlement_lag_sessions=1,
                                  settlement_sessions=LAG_CALENDAR)
    with pytest.raises(ValueError, match="settlement session"):
        account.admit("2019-01-05", [_book(expiry="2019-01-08")], [{"members": ["X"], "upper": 1e6}])
    late = FundedOptionAccount(10000., 0., 14, "2019-01-07", exercise_settlement_lag_sessions=1,
                               settlement_sessions=LAG_CALENDAR)
    with pytest.raises(ValueError, match="settlement tail"):
        late.admit("2019-01-07", [_book(expiry="2019-01-08")], [{"members": ["X"], "upper": 1e6}])
    assert not late.open and late.cash == 10000.


def test_close_early_refuses_nonfinite_fees_without_mutating():
    """ADR-0336 C2N1: a refused early close leaves the account untouched and reconcilable."""
    import pytest
    from dskit.pipeline.libs.option_ledger import FundedOptionAccount
    account = FundedOptionAccount(1000., 0., 14, "2019-01-02")
    account.advance("2019-01-02", {})
    account.admit("2019-01-02", [{"id": "a", "symbol": "X", "expiry": "2019-01-10", "reserve": 100., "credit": 50.}],
                  [{"members": ["X"], "upper": 1e9}])
    for bad in (float("nan"), float("inf"), True, "1"):
        before = (dict(account.open), account.cash)
        with pytest.raises(ValueError):
            account.close_early("2019-01-02", "a", 10., close_fees=bad)
        assert (dict(account.open), account.cash) == before
    account.close_early("2019-01-02", "a", 10., close_fees=1.)
# -- HedgePolicyComparison (ADR-0339 item 3) ---------------------------------------------------

from datetime import datetime, timezone  # noqa: E402

from dskit.pipeline.libs.option_ledger import HedgePolicyComparison  # noqa: E402
from dskit.pipeline.synthetic_paths import SynthGbmPaths, SynthSmileChain  # noqa: E402

SYN_FIELDS = {f: f for f in ("symbol", "date", "expiration", "strike", "right", "bid", "ask", "underlying")}
SYN_ORDER_FIELDS = {"date": "date", "symbol": "symbol", "expiration": "expiration", "strikes": "strikes",
                    "structure": "structure"}
#: A flat smile, a constant 0.05 half-spread and no rate: the call and put at the forward share one mid.
SYN_QUOTES = {"atm_ratio": 1.0, "put_skew_per_z": 0.0, "call_skew_per_z": 0.0, "smile_curvature": 0.0,
              "iv_floor": 0.01, "iv_ceiling": 3.0, "half_spread_min": 0.05, "half_spread_frac": 0.0,
              "rate": 0.0, "strike_step": 5.0, "strike_band": 0.1, "expiry_cycle_days": 14,
              "max_days_to_expiry": 28}
#: The costs every hedged arm pays: 1 cent a share, 2 bps half-spread, 3.65% a year to borrow.
COSTS = {"fee_per_share": 0.01, "half_spread_bps": 2.0, "borrow_rate": 0.0365}
POLICIES = {"unhedged": None, "daily": {"rebalance": "daily", **COSTS},
            "every_5": {"rebalance": "every_n", "every_n": 5, **COSTS},
            "band": {"rebalance": "band_delta", "band": 0.05, **COSTS},
            "wide": {"rebalance": "band_delta", "band": 1e9, **COSTS},
            "shares": {"rebalance": "threshold", "threshold": 1.0, **COSTS}}
COMPARE = {"chain_fields": SYN_FIELDS, "order_fields": SYN_ORDER_FIELDS,
           "structures": {"synthetic_forward": [["call", 1], ["put", -1]],
                          "short_straddle": [["call", -1], ["put", -1]]},
           "multiplier": 100, "policies": POLICIES, "unhedged": "unhedged", "fixed_cadence": "daily",
           "alpha": 0.5}
OPEN = date(2020, 3, 2)


def _ms(d):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def synth_chain(**path_params):
    records = SynthGbmPaths("paths", {"n_days": 15, "n_paths": 2, "start_ms": _ms(OPEN), "s0": 100.0,
                                      **path_params}).run(None, {})["records"]
    return SynthSmileChain("chain", SYN_QUOTES).run(None, {"records": records})["chain"]


def synth_orders(structure="synthetic_forward", strikes=(100.0, 100.0)):
    return [{"date": OPEN.isoformat(), "symbol": s, "expiration": (OPEN + timedelta(days=14)).isoformat(),
             "strikes": list(strikes), "structure": structure} for s in ("SYN-000", "SYN-001")]


def compare(ctx, chain, orders, **over):
    return HedgePolicyComparison("compare", {**COMPARE, **over}).run(ctx, {"chain": chain, "orders": orders})


def test_on_a_zero_volatility_path_every_policys_pnl_is_known_by_hand(ctx):
    # The underlying never moves, so no hedge earns or loses on price. The book, a call bought at
    # the ask and a put sold at the bid at the forward, has a spot delta of exactly +1 a share
    # whatever the vol: every hedging arm sells 100 shares at the open and buys them back at the
    # expiry. Option P&L: 100 x (put bid - call ask) = 100 x -(0.05 + 0.05) = -10, settled at zero.
    # Hedge cost: two trades of 100 shares at 0.01 + 100 x 2bps = 0.03 a share = 6, plus borrow on
    # 100 shorted shares at 100 for 14 days: 10000 x 0.0365 x 14 / 365 = 14. Total 20, P&L -30.
    out = compare(ctx, synth_chain(vol=0.0, iv_premium=0.2), synth_orders())
    rows = {r["policy"]: r for r in out["policies"]}
    assert list(rows) == list(POLICIES)
    for name in ("unhedged", "wide"):
        assert rows[name]["mean_pnl_usd"] == pytest.approx(-10.0, abs=1e-9)
        assert rows[name]["hedge_cost_usd"] == 0.0
        assert rows[name]["peak_capital_usd"] == 0.0
        assert rows[name]["closeout_cost_usd"] == 0.0
    for name in ("daily", "every_5", "band", "shares"):
        assert rows[name]["mean_pnl_usd"] == pytest.approx(-30.0, abs=1e-9)
        assert rows[name]["hedge_cost_usd"] == pytest.approx(40.0, abs=1e-9)
        assert rows[name]["closeout_cost_usd"] == pytest.approx(6.0, abs=1e-9)
        assert rows[name]["peak_capital_usd"] == pytest.approx(10000.0, abs=1e-6)
    for row_ in rows.values():
        assert row_["trades_closed"] == 2
        assert row_["pnl_variance"] == pytest.approx(0.0, abs=1e-12)
        assert row_["cvar_usd"] == pytest.approx(row_["mean_pnl_usd"], abs=1e-9)
    assert rows["band"]["rebalances"] == rows["shares"]["rebalances"] == 2
    assert rows["every_5"]["rebalances"] == 6          # days 0, 5 and 10 of each trade
    assert rows["wide"]["rebalances"] == 0
    pairs = {(p["policy"], p["baseline"]): p for p in out["pairs"]}
    for name in ("daily", "every_5", "band", "shares"):
        assert pairs[(name, "unhedged")]["mean_pnl_diff_usd"] == pytest.approx(-20.0, abs=1e-9)
        assert pairs[(name, "unhedged")]["hedge_cost_diff_usd"] == pytest.approx(40.0, abs=1e-9)
        assert pairs[(name, "unhedged")]["n_paired"] == 2
    for name in ("every_5", "band", "shares"):
        assert pairs[(name, "daily")]["mean_pnl_diff_usd"] == pytest.approx(0.0, abs=1e-9)
    assert pairs[("wide", "unhedged")]["mean_pnl_diff_usd"] == 0.0
    assert pairs[("daily", "unhedged")]["se_pnl_diff_usd"] == pytest.approx(0.0, abs=1e-9)
    assert ("unhedged", "unhedged") not in pairs and ("daily", "daily") not in pairs
    assert ("unhedged", "daily") in pairs


def test_each_arm_is_the_ledger_run_alone_with_that_hedge(ctx):
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    orders = synth_orders("short_straddle")
    out = compare(ctx, chain, orders)
    base = {k: v for k, v in COMPARE.items() if k not in ("policies", "unhedged", "fixed_cadence", "alpha")}
    for name, block in POLICIES.items():
        alone = OptionStructureLedger("ledger", {**base, **({"hedge": block} if block else {})}).run(
            ctx, {"chain": chain, "orders": orders})
        mine = [t for t in out["trades"] if t["policy"] == name]
        assert [t["pnl_usd"] for t in mine] == [t["pnl_usd"] for t in alone["trades"]]
        assert [t["hedge_fees_usd"] for t in mine] == [t["hedge_fees_usd"] for t in alone["trades"]]
        assert [m["hedge_shares"] for m in out["marks"] if m["policy"] == name] == [
            m["hedge_shares"] for m in alone["marks"]]


def test_the_pnl_moments_are_the_closed_trades_and_cvar_is_the_lower_tail_mean(ctx):
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    out = compare(ctx, chain, synth_orders("short_straddle"))
    for row_ in out["policies"]:
        pnls = [t["pnl_usd"] for t in out["trades"] if t["policy"] == row_["policy"]]
        assert row_["mean_pnl_usd"] == pytest.approx(sum(pnls) / 2)
        assert row_["pnl_variance"] == pytest.approx((pnls[0] - pnls[1]) ** 2 / 2)
        assert row_["cvar_usd"] == min(pnls)                   # alpha 0.5 of two: the worse one
    by = {(t["policy"], t["order_index"]): t["pnl_usd"] for t in out["trades"]}
    (pair,) = [p for p in out["pairs"] if (p["policy"], p["baseline"]) == ("band", "daily")]
    diffs = [by[("band", i)] - by[("daily", i)] for i in (0, 1)]
    assert pair["mean_pnl_diff_usd"] == pytest.approx(sum(diffs) / 2)
    assert pair["se_pnl_diff_usd"] == pytest.approx(abs(diffs[0] - diffs[1]) / 2)


def test_alpha_sets_the_cvar_tail_in_policy_rows_and_pairs(ctx):
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    orders = synth_orders("short_straddle")
    out = compare(ctx, chain, orders, alpha=0.4)          # tail = ceil(0.6 x 2) = both trades
    for row_ in out["policies"]:
        pnls = [t["pnl_usd"] for t in out["trades"] if t["policy"] == row_["policy"]]
        assert row_["cvar_usd"] == pytest.approx(sum(pnls) / 2)
    by = {(t["policy"], t["order_index"]): t["pnl_usd"] for t in out["trades"]}
    for pair in out["pairs"]:
        mine = [by[(pair["policy"], i)] for i in (0, 1)]
        theirs = [by[(pair["baseline"], i)] for i in (0, 1)]
        assert pair["cvar_diff_usd"] == pytest.approx(sum(mine) / 2 - sum(theirs) / 2)


def test_pair_variance_and_cvar_differences_are_policy_minus_baseline(ctx):
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    out = compare(ctx, chain, synth_orders("short_straddle"))
    by = {(t["policy"], t["order_index"]): t["pnl_usd"] for t in out["trades"]}
    (pair,) = [p for p in out["pairs"] if (p["policy"], p["baseline"]) == ("band", "daily")]
    mine = [by[("band", i)] for i in (0, 1)]
    theirs = [by[("daily", i)] for i in (0, 1)]
    assert pair["pnl_variance_diff"] == pytest.approx(
        (mine[0] - mine[1]) ** 2 / 2 - (theirs[0] - theirs[1]) ** 2 / 2)
    assert pair["cvar_diff_usd"] == pytest.approx(min(mine) - min(theirs))
    assert pair["pnl_variance_diff"] != 0 or pair["cvar_diff_usd"] != 0


def test_only_closed_trades_enter_a_policys_moments_and_pairs(ctx):
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    orders = synth_orders("short_straddle")
    orders[1] = {**orders[1], "expiration": (OPEN + timedelta(days=28)).isoformat()}   # past the data
    out = compare(ctx, chain, orders)
    assert {t["status"] for t in out["trades"]} == {"closed", "open_at_end"}
    for row_ in out["policies"]:
        mine = [t for t in out["trades"] if t["policy"] == row_["policy"]]
        closed = [t for t in mine if t["status"] == "closed"]
        assert (row_["trades_opened"], row_["trades_closed"]) == (2, 1) == (len(mine), len(closed))
        assert row_["mean_pnl_usd"] == closed[0]["pnl_usd"]
        assert row_["hedge_cost_usd"] == closed[0]["hedge_fees_usd"]
    assert all(p["n_paired"] == 1 for p in out["pairs"])


def test_pairing_uses_only_trades_closed_in_both_arms():
    # Every arm reads the same chain and orders, so the public node closes the same trades in each
    # arm; the one-arm case is therefore tested at the pairing seam itself.
    node = HedgePolicyComparison("compare", COMPARE)

    def trade(pnl, fees):
        return {"pnl_usd": pnl, "hedge_fees_usd": fees}
    closed = {"unhedged": {0: trade(1.0, 0.0), 1: trade(3.0, 0.0)},
              "daily": {0: trade(0.0, 2.0), 1: trade(1.0, 2.0), 2: trade(100.0, 2.0)}}
    pair = node._pair("daily", "unhedged", closed)
    assert pair["n_paired"] == 2
    assert pair["mean_pnl_diff_usd"] == pytest.approx(-1.5)
    assert pair["hedge_cost_diff_usd"] == pytest.approx(4.0)
    reverse = node._pair("unhedged", "daily", closed)
    assert reverse["n_paired"] == 2 and reverse["mean_pnl_diff_usd"] == pytest.approx(1.5)


def test_a_policy_sees_only_past_rows(ctx):
    # Replace every row after the cut with another world's rows, in shuffled order: no hedge
    # decision or mark on or before the cut may change, and the later ones must.
    cut = (OPEN + timedelta(days=6)).isoformat()
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    other = [r for r in synth_chain(vol=0.6, vol_of_vol=1.0, seed=9) if r["date"] > cut]
    random.Random(1).shuffle(other)
    altered = [r for r in chain if r["date"] <= cut] + other
    orders = synth_orders("short_straddle")
    first, second = compare(ctx, chain, orders), compare(ctx, altered, orders)

    def view(out, past):
        return [(m["policy"], m["order_index"], m["date"], m["hedge_shares"], m["pnl_usd"])
                for m in out["marks"] if (m["date"] <= cut) == past]

    assert view(first, True) == view(second, True)
    assert view(first, False) != view(second, False)


def test_the_comparison_is_listed_in_all_and_registers_no_kind():
    from dskit.pipeline.libs import option_ledger
    assert "HedgePolicyComparison" in option_ledger.__all__
    assert HedgePolicyComparison.role == "transform"
    assert set(HedgePolicyComparison._PARAMS) == (set(OptionStructureLedger._PARAMS) - {"hedge"}) | {
        "policies", "unhedged", "fixed_cadence", "alpha"}


@pytest.mark.parametrize("over", [
    {"policies": None}, {"policies": {}}, {"policies": {"unhedged": None}},
    {"policies": {**POLICIES, "bad": {"rebalance": "sometimes"}}},
    {"policies": {**POLICIES, "bad": {"rebalance": "daily", "typo": 1}}},
    {"policies": {**POLICIES, "bad": "daily"}},
    {"unhedged": "missing"}, {"unhedged": "daily"},
    {"fixed_cadence": "missing"}, {"fixed_cadence": "band"}, {"fixed_cadence": "unhedged"},
    {"alpha": 0.0}, {"alpha": 1.0}, {"alpha": True}, {"alpha": "0.5"},
    {"hedge": {"rebalance": "daily"}}, {"typo": 1}, {"multiplier": 0},
])
def test_hedge_policy_comparison_refuses_a_bad_declaration(over):
    with pytest.raises(ConfigError):
        HedgePolicyComparison("compare", {**COMPARE, **over})


@pytest.mark.parametrize("missing", ["policies", "unhedged", "fixed_cadence", "alpha", "chain_fields"])
def test_hedge_policy_comparison_requires_its_keys(missing):
    params = {**COMPARE}
    del params[missing]
    with pytest.raises(ConfigError):
        HedgePolicyComparison("compare", params)


def test_hedge_policy_comparison_accepts_a_valid_declaration():
    assert HedgePolicyComparison.validate_params(COMPARE) == []
    assert HedgePolicyComparison.validate_params(
        {**COMPARE, "fixed_cadence": "every_5", "contracts": 2, "fee_per_contract": 0.65}) == []


def test_every_arm_output_is_the_ledger_run_alone_and_a_rerun_repeats_it(ctx):
    # The arms read the chain once and share it: each arm's marks and summary must still be exactly
    # the ledger run alone with that hedge, refused orders and dividends included, and a second run
    # of the same node must repeat the first (nothing an arm mutates is shared).
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    orders = synth_orders("short_straddle") + synth_orders("synthetic_forward", (95.0, 95.0))
    orders.append({**orders[0], "expiration": OPEN.isoformat()})           # refused at the open
    dividends = [{"symbol": "SYN-000", "date": (OPEN + timedelta(days=3)).isoformat(),
                  "dividend_amount": 0.4},
                 {"symbol": "SYN-001", "date": (OPEN + timedelta(days=9)).isoformat(),
                  "dividend_amount": 0.25}]
    inputs = {"chain": chain, "orders": orders, "dividends": dividends}
    node = HedgePolicyComparison("compare", COMPARE)
    out = node.run(ctx, inputs)
    base = {k: v for k, v in COMPARE.items() if k not in ("policies", "unhedged", "fixed_cadence", "alpha")}
    for name, block in POLICIES.items():
        alone = OptionStructureLedger("compare", {**base, **({"hedge": block} if block else {})}).run(
            ctx, {"chain": chain, "orders": orders, "dividends": dividends})
        assert out["summary"]["ledgers"][name] == alone["summary"]
        assert [{k: v for k, v in m.items() if k != "policy"}
                for m in out["marks"] if m["policy"] == name] == alone["marks"]
        mine = [t for t in out["trades"] if t["policy"] == name]
        assert [(t["order_index"], t["status"], t["pnl_usd"], t["hedge_fees_usd"]) for t in mine] == [
            (t["order_index"], t["status"], t["pnl_usd"], t["hedge_fees_usd"]) for t in alone["trades"]]
    assert out["summary"]["ledgers"]["unhedged"]["refused_at_open"] == {"expiry_not_after_open": 1}
    assert any(t["hedge_fees_usd"] for t in out["trades"])
    assert node.run(ctx, inputs) == out


def test_a_hedged_arm_still_refuses_a_split_adjustment_after_an_unhedged_arm_ran(ctx):
    # The split refusal depends on the arm's hedge, so it is checked per arm, after the shared read.
    # The split takes effect after the book expires: the unhedged arm runs, the daily arm refuses.
    chain = synth_chain(vol=0.3, vol_of_vol=1.0, seed=5)
    adjustments = [{"symbol": "SYN-000", "root_before": "SYN-000", "root_after": "SYN-000",
                    "deliverable_shares": 100, "published": "2020-02-28",
                    "effective": (OPEN + timedelta(days=20)).isoformat(), "ratio": 10,
                    "strike_divisor": 10, "multiplier": 100, "basis_before": 0.1, "basis_after": 1.0}]
    node = HedgePolicyComparison("compare", COMPARE)
    with pytest.raises(ValueError) as caught:
        node.run(ctx, {"chain": chain, "orders": synth_orders(), "adjustments": adjustments})
    base = {k: v for k, v in COMPARE.items() if k not in ("policies", "unhedged", "fixed_cadence", "alpha")}
    with pytest.raises(ValueError) as alone:
        OptionStructureLedger("compare", {**base, "hedge": POLICIES["daily"]}).run(
            ctx, {"chain": chain, "orders": synth_orders(), "adjustments": adjustments})
    assert str(caught.value) == str(alone.value)
    assert "unhedged expiry close only" in str(caught.value)


def _daily_stock_grid(n_sessions=24, n_symbols=9, seed=7):
    """A seeded many-name grid whose caps, cash, lag, exclusions and dividends all bind somewhere."""
    rng = random.Random(seed)
    full = [d.isoformat() for d in (date(2019, 1, 1) + timedelta(days=k) for k in range(60))
            if d.weekday() < 5][:n_sessions + 4]
    sessions, symbols = full[:n_sessions], [f"S{i:02d}" for i in range(n_symbols)]
    price = {s: 20. + 7 * i for i, s in enumerate(symbols)}
    market = []
    for k, d in enumerate(sessions):
        for s in symbols:
            price[s] = round(price[s] * (1 + rng.gauss(0, .02)), 2)
            active = rng.random() < .7 and k < n_sessions - 3
            market.append({"date": d, "symbol": s, "delta_sh": -float(rng.randint(1, 400)) if active else 0.,
                           "active": active, "known_at": d, "execution_price": price[s], "close": price[s]})
    dividends = [{"symbol": s, "ex_date": sessions[k], "pay_date": sessions[min(k + 4, n_sessions - 1)],
                  "amount": .3} for i, s in enumerate(symbols) for k in range(3 + i % 5, n_sessions - 1, 9)]
    return {"sessions": sessions, "symbols": symbols[::-1], "decision_dates": sessions[::6],
            "coverage": {"raw_prices": True, "dividends_complete": True, "corporate_actions": "none"},
            "cash": [{"date": d, "free_cash": 40000. + 500 * k} for k, d in enumerate(sessions)],
            "market": market, "dividends": dividends, "settlement_sessions": full,
            "non_settlement_dates": [full[5], full[n_sessions + 1]]}


def test_daily_stock_many_name_replay_is_pinned_bit_for_bit(ctx):
    # A regression pin over a grid where the gross, name and cash caps each bind: the replay's whole
    # output, serialized, must not move by one bit (floats serialize by repr).
    import hashlib
    import json
    out = _daily_stock_run(ctx, _daily_stock_grid(), fee_per_share=.005, half_spread_bps=5.,
                           capital_charge_rate=.05, name_cap_usd=4000., gross_cap_usd=25000.)
    assert len(out["trades"]) > 40 and max(d["inventory_usd"] for d in out["daily"]) > 24000.
    assert any(d["name_cap_breaches"] for d in out["daily"])
    digest = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()
    assert digest == "7fd7a247318824a391ef4fcdf84e489d85a49fe04586c3093b8e59d1b1102159"


def test_daily_stock_a_nonfinite_cost_refuses_even_when_no_buy_is_needed(ctx, monkeypatch):
    # Every candidate's unit cost is read before its room is sized; a name already at target still
    # refuses a nonfinite cost rather than skipping it.
    from dskit.pipeline.option_exposure import StaticDeltaHedge
    monkeypatch.setattr(StaticDeltaHedge, "one_way_trade_cost", lambda self, shares, price: math.inf)
    with pytest.raises(ValueError, match="nonfinite cost"):
        _daily_stock_run(ctx, _daily_stock_inputs(deltas=(0, 0, 0, 0, 0)))
