"""SynthGbmPaths and SynthSmileChain (ADR-0339 item 2): shared synthetic paths with an implied vol.

Expected values are written out by hand from the declared knobs (the zero-volatility path, the
antithetic pairing, the listed strikes and expirations); a quote's price is Black-76 itself at the
smiled vol, the one pricing rule the chain is declared to use.
"""

import math
import statistics
from datetime import date, datetime, timezone

import pytest

from dskit.pipeline.libs.option_ledger import CHAIN_FIELDS, OptionStructureLedger
from dskit.pipeline.node import ConfigError, NodeContext
from dskit.pipeline.option_pricing import black76
from dskit.pipeline.synthetic_paths import GBM_DEFAULTS, SynthGbmPaths, SynthSmileChain

DAY_MS = 24 * 60 * 60 * 1000


def paths(**params):
    return SynthGbmPaths("paths", params).run(None, {})["records"]


def by_path(records, path):
    return [r for r in records if r["path"] == path]


def ms(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)


# -- SynthGbmPaths ---------------------------------------------------------------------------

def test_a_zero_volatility_path_is_the_drift_alone_with_the_declared_implied_vol():
    records = paths(n_days=3, n_paths=2, vol=0.0, iv_premium=0.2, mu=0.1, year_days=365,
                    s0=100.0, instrument="Z", start_ms=0)
    assert [(r["instrument"], r["path"], r["asof_ms"]) for r in records] == [
        ("Z-000", 0, 0), ("Z-001", 1, 0), ("Z-000", 0, DAY_MS), ("Z-001", 1, DAY_MS),
        ("Z-000", 0, 2 * DAY_MS), ("Z-001", 1, 2 * DAY_MS)]
    closes = [100.0, 100.0 * math.exp(0.1 / 365), 100.0 * math.exp(0.2 / 365)]
    for p in (0, 1):
        rows = by_path(records, p)
        assert [r["close"] for r in rows] == pytest.approx(closes, rel=1e-15)
        assert [r["vol"] for r in rows] == [0.0, 0.0, 0.0]
        assert [r["iv"] for r in rows] == [0.2, 0.2, 0.2]


def test_paths_are_deterministic_per_seed_and_move_with_it():
    a, b, c = paths(n_days=50, seed=3), paths(n_days=50, seed=3), paths(n_days=50, seed=4)
    assert a == b and a != c
    assert [r["asof_ms"] for r in a] == sorted(r["asof_ms"] for r in a)


def test_day_zero_is_the_start_level_at_the_declared_vol_on_every_path():
    records = paths(n_days=2, n_paths=4, s0=50.0, vol=0.3, iv_premium=0.05)
    first = [r for r in records if r["asof_ms"] == GBM_DEFAULTS["start_ms"]]
    assert [r["close"] for r in first] == [50.0] * 4
    assert [r["vol"] for r in first] == [0.3] * 4
    assert [r["iv"] for r in first] == pytest.approx([0.35] * 4)


def test_antithetic_pairs_mirror_their_log_returns_about_the_drift():
    mu, vol, year_days = 0.05, 0.25, 365
    records = paths(n_days=30, n_paths=4, seed=9, mu=mu, vol=vol, year_days=year_days)
    centre = 2 * (mu - vol * vol / 2) / year_days
    for base in (0, 2):
        up, down = by_path(records, base), by_path(records, base + 1)
        for i in range(1, 30):
            pair = (math.log(up[i]["close"] / up[i - 1]["close"])
                    + math.log(down[i]["close"] / down[i - 1]["close"]))
            assert pair == pytest.approx(centre, abs=1e-12)
    assert by_path(records, 0) != by_path(records, 2)  # each pair draws its own shocks


def test_without_antithetic_no_path_mirrors_another():
    records = paths(n_days=10, n_paths=3, seed=1, antithetic=False, mu=0.0, vol=0.2)
    rets = [math.log(by_path(records, p)[1]["close"] / 100.0) for p in range(3)]
    centre = -0.02 / 365
    assert all(abs(rets[i] + rets[j] - 2 * centre) > 1e-9 for i in range(3) for j in range(i + 1, 3))


def test_constant_vol_paths_have_the_declared_daily_scale():
    records = paths(n_days=20_001, n_paths=2, seed=5, vol=0.3, year_days=365)
    closes = [r["close"] for r in by_path(records, 0)]
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    assert statistics.pstdev(rets) == pytest.approx(0.3 / math.sqrt(365), rel=0.03)


def test_mean_reverting_log_vol_moves_the_implied_vol_and_mirrors_across_the_pair():
    records = paths(n_days=400, n_paths=2, seed=2, vol=0.2, kappa=4.0, vol_of_vol=1.0,
                    iv_premium=0.01)
    up, down = by_path(records, 0), by_path(records, 1)
    assert len({r["vol"] for r in up}) > 300
    assert all(r["iv"] == pytest.approx(r["vol"] + 0.01) for r in records)
    # ln(vol) is a linear recursion about ln(0.2): antithetic shocks mirror it exactly
    for a, b in zip(up, down):
        assert a["vol"] * b["vol"] == pytest.approx(0.04, rel=1e-9)


def test_the_vol_process_does_not_change_the_first_step():
    flat = paths(n_days=3, seed=7, vol=0.2)
    moving = paths(n_days=3, seed=7, vol=0.2, vol_of_vol=0.8)
    assert [r["close"] for r in flat[:4]] == [r["close"] for r in moving[:4]]
    assert flat[4:] != moving[4:]


def test_fingerprint_and_edge_cover_every_knob():
    node = SynthGbmPaths("m", {"n_days": 10})
    assert set(node.fingerprint()) == set(GBM_DEFAULTS) | {"kind"}
    assert set(SynthGbmPaths._PARAMS) == set(GBM_DEFAULTS)
    assert node.data_edge() == node.run(None, {})["records"][-1]["asof_ms"]


@pytest.mark.parametrize("bad", [
    {"n_days": 1}, {"n_paths": 0}, {"n_paths": 3}, {"n_paths": 3.0}, {"antithetic": 1}, {"seed": True},
    {"vol": -0.1}, {"vol": 0.0}, {"vol": 0.0, "iv_premium": 0.1, "vol_of_vol": 0.5},
    {"vol_of_vol": -1.0}, {"kappa": -1.0}, {"iv_premium": -0.01}, {"s0": 0.0},
    {"mu": float("nan")}, {"year_days": 0}, {"instrument": ""}, {"start_ms": -1}, {"typo": 1},
])
def test_invalid_path_params_refuse(bad):
    with pytest.raises(ConfigError):
        SynthGbmPaths("m", bad)


def test_valid_edge_params_are_accepted():
    SynthGbmPaths("m", {"n_paths": 3, "antithetic": False})
    SynthGbmPaths("m", {"vol": 0.0, "iv_premium": 0.1})
    SynthGbmPaths("m", {"vol_of_vol": 0.5, "kappa": 0.0})


def test_an_integral_float_count_runs_like_the_int():
    assert paths(n_days=4.0, n_paths=2.0, seed=1) == paths(n_days=4, n_paths=2, seed=1)


# -- SynthSmileChain -------------------------------------------------------------------------

FLAT = {"atm_ratio": 1.0, "put_skew_per_z": 0.0, "call_skew_per_z": 0.0, "smile_curvature": 0.0,
        "iv_floor": 0.01, "iv_ceiling": 3.0, "half_spread_min": 0.05, "half_spread_frac": 0.01,
        "rate": 0.02}
GRID = {"strike_step": 5.0, "strike_band": 0.06, "expiry_cycle_days": 7, "max_days_to_expiry": 14}


def chain(records, **over):
    return SynthSmileChain("chain", {**FLAT, **GRID, **over}).run(None, {"records": records})["chain"]


def test_one_day_lists_the_banded_strikes_on_the_cycle_expirations_at_black76():
    start = date(2020, 3, 2)
    rows = chain([{"instrument": "X", "asof_ms": ms(start), "close": 100.0, "iv": 0.2}])
    # strikes within 6% of 100 on a 5 grid: 95, 100, 105; expirations day 7 and day 14
    keys = sorted((r["expiration"], r["strike"], r["right"]) for r in rows)
    assert keys == sorted((e, k, right) for e in ("2020-03-09", "2020-03-16")
                          for k in (95.0, 100.0, 105.0) for right in ("put", "call"))
    assert set(rows[0]) == set(CHAIN_FIELDS)
    for r in rows:
        assert (r["symbol"], r["date"], r["underlying"]) == ("X", "2020-03-02", 100.0)
        years = (date.fromisoformat(r["expiration"]) - start).days / 365
        forward = 100.0 * math.exp(0.02 * years)
        mid = black76(r["right"], forward, r["strike"], 0.2, years, 0.02)
        half = max(0.05, 0.01 * mid)
        assert r["ask"] == pytest.approx(mid + half, rel=1e-12)
        assert r["bid"] == pytest.approx(max(0.0, mid - half), rel=1e-12)


def test_every_row_is_the_single_leg_quote_in_listing_order():
    # Restated independently: record, expiration, strike, then put before call, each row one
    # VolIndexSmileQuotes.quote at that day's forward; skewed, curved and rated so nothing is flat.
    from dskit.pipeline.option_pricing import VolIndexSmileQuotes
    knobs = {**FLAT, "put_skew_per_z": 0.15, "call_skew_per_z": -0.04, "smile_curvature": 0.03,
             "iv_ceiling": 0.9}
    records = paths(n_days=12, n_paths=4, seed=4, start_ms=ms(date(2020, 3, 2)))
    rows = chain(records, **knobs)
    quotes = VolIndexSmileQuotes(*(knobs[k] for k in VolIndexSmileQuotes.KNOBS))
    node = SynthSmileChain("chain", {**knobs, **GRID})
    first = min(datetime.fromtimestamp(r["asof_ms"] / 1000, timezone.utc).date() for r in records)
    want = []
    for r in records:
        day = datetime.fromtimestamp(r["asof_ms"] / 1000, timezone.utc).date()
        for expiry in node.expirations(first, day):
            years = (expiry - day).days / 365
            forward = r["close"] * math.exp(0.02 * years)
            for strike in node.strikes(r["close"]):
                for right in ("put", "call"):
                    bid, _mid, ask = quotes.quote(right, forward, strike, 100.0 * r["iv"], years)
                    want.append({"symbol": r["instrument"], "date": day.isoformat(),
                                 "expiration": expiry.isoformat(), "strike": strike, "right": right,
                                 "bid": bid, "ask": ask, "underlying": r["close"]})
    assert len(rows) > 400 and rows == want


def test_the_smile_knobs_reach_the_quotes():
    record = [{"instrument": "X", "asof_ms": ms(date(2020, 3, 2)), "close": 100.0, "iv": 0.2}]
    flat = {(r["expiration"], r["strike"], r["right"]): r["ask"] for r in chain(record)}
    skewed = {(r["expiration"], r["strike"], r["right"]): r["ask"]
              for r in chain(record, put_skew_per_z=0.2)}
    otm_put = ("2020-03-16", 95.0, "put")
    assert skewed[otm_put] > flat[otm_put]
    assert skewed[("2020-03-16", 105.0, "call")] == flat[("2020-03-16", 105.0, "call")]


def test_expirations_are_fixed_dates_shared_by_every_day_and_path():
    rows = chain(paths(n_days=20, n_paths=2, seed=1, start_ms=ms(date(2020, 3, 2))))
    days = sorted({r["date"] for r in rows})
    assert len(days) == 20
    expirations = {r["expiration"] for r in rows}
    assert expirations == {"2020-03-09", "2020-03-16", "2020-03-23", "2020-03-30"}
    for d in days:
        listed = {r["expiration"] for r in rows if r["date"] == d}
        gaps = [(date.fromisoformat(e) - date.fromisoformat(d)).days for e in listed]
        assert listed and all(0 < g <= 14 for g in gaps)
    assert {r["symbol"] for r in rows} == {"SYN-000", "SYN-001"}


def test_the_chain_feeds_the_option_structure_ledger_to_settlement(tmp_path):
    start = date(2020, 3, 2)
    records = paths(n_days=10, n_paths=2, seed=4, vol=0.2, start_ms=ms(start))
    rows = chain(records)
    opening = [r for r in rows if r["symbol"] == "SYN-000" and r["date"] == "2020-03-02"
               and r["expiration"] == "2020-03-09"]
    strikes = sorted({r["strike"] for r in opening})[:2]
    ledger = OptionStructureLedger("ledger", {
        "chain_fields": {f: f for f in CHAIN_FIELDS},
        "order_fields": {"date": "date", "symbol": "symbol", "expiration": "expiration",
                         "strikes": "strikes", "structure": "structure"},
        "structures": {"put_spread": [["put", 1], ["put", -1]]}, "multiplier": 100})
    out = ledger.run(NodeContext(name="ledger", asof="2025-12-31", run_dir=str(tmp_path)),
                     {"chain": rows, "orders": [{"date": "2020-03-02", "symbol": "SYN-000",
                                                 "expiration": "2020-03-09", "strikes": strikes,
                                                 "structure": "put_spread"}]})
    (trade,) = out["trades"]
    assert trade["reason_closed"] == "expiry"
    settle = by_path(records, 0)[7]["close"]
    intrinsic = max(0.0, strikes[0] - settle) - max(0.0, strikes[1] - settle)
    assert trade["close_cash_usd"] == pytest.approx(100 * intrinsic)


def test_a_record_without_a_positive_implied_vol_is_refused():
    with pytest.raises(ValueError, match="iv"):
        chain([{"instrument": "X", "asof_ms": 0, "close": 100.0, "iv": 0.0}])


@pytest.mark.parametrize("bad", [
    {"strike_step": 0.0}, {"strike_band": 0.0}, {"strike_band": 1.0}, {"expiry_cycle_days": 0},
    {"max_days_to_expiry": 6}, {"iv_ceiling": 0.001}, {"half_spread_frac": 1.0},
    {"year_days": 0}, {"typo": 1},
])
def test_invalid_chain_params_refuse(bad):
    with pytest.raises(ConfigError):
        SynthSmileChain("chain", {**FLAT, **GRID, **bad})


@pytest.mark.parametrize("missing", [*FLAT, *GRID])
def test_every_chain_knob_but_year_days_is_required(missing):
    params = {**FLAT, **GRID}
    del params[missing]
    with pytest.raises(ConfigError):
        SynthSmileChain("chain", params)
