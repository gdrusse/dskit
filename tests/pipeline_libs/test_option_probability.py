"""Option-probability pack (ADR-0342 amendment 1, item 1): Black-76 on arrays, a per-chain smile slope, and the node.

Everything is a few hundred synthetic option rows in a real onboarding store. The reference for parity is
``reference_smile``: a faithful copy of the one-off's arithmetic (the linear branch of ``smile`` in
``children/index_options/docs/memos/data/2026-12-10-itm-methods-2018-2022/skew.py``), with its constants
taken from ``KNOBS`` instead of literals. Prices are made by the scalar owner ``option_pricing.black76``.
"""

import itertools
import json
import math
import os
import re
import warnings
from datetime import date, datetime, timedelta, timezone
from statistics import NormalDist

import pytest

np = pytest.importorskip("numpy")
pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
special = pytest.importorskip("scipy.special")

import dskit.onboarding.acquire as acquire_module  # noqa: E402
from dskit.onboarding import OnboardingRoot, run_acquisition  # noqa: E402
from dskit.onboarding.artifacts import payload_files  # noqa: E402
from dskit.pipeline import option_pricing  # noqa: E402
from dskit.pipeline.libs import option_probability as op  # noqa: E402
from dskit.pipeline.libs.option_probability import (  # noqa: E402
    Black76Columns, OptionProbabilityColumns, SmileSlope)
from dskit.pipeline.libs.parquet import DateBoundedParquet, ParquetStreamRows  # noqa: E402
from dskit.pipeline.node import NodeContext  # noqa: E402
from dskit.pipeline.workflow import path_hash  # noqa: E402

SOURCE, STREAM = "opt", "files"
SEAL, EXPIRY_SEAL = "2023-03-01", "2023-06-01"         # read bounds: d before SEAL, e before EXPIRY_SEAL
KNOBS = {"year_days": 365, "vol_bounds": [1e-4, 10.0], "steps": 80, "price_margin": 1e-12,
         "min_chain": 3, "min_spread": 1e-12, "clip": 1e-6}   # the one-off's values
FIELDS = {"right": "cp", "strike": "k", "spot": "s", "growth": "g", "price": "mid", "days": "dte",
          "call": "C", "put": "P"}
CHAIN = ["d", "e"]
NAMES = {"implied_vol": "iv", "flat_probability": "p_flat", "smile_probability": "p_smile",
         "fallback": "fb", "flat_logit": "l_flat", "smile_logit": "l_smile"}
SCHEMA = pa.schema([("d", pa.string()), ("e", pa.date32()), ("cp", pa.string()), ("k", pa.float64()),
                    ("s", pa.float64()), ("g", pa.float64()), ("mid", pa.float64()), ("dte", pa.int32()),
                    ("n", pa.int64()), ("note", pa.string())])
COLUMNS = {name: name for name in SCHEMA.names}
UNITS = ("A", "B")
FIRST_DAY, DAYS = date(2023, 2, 22), 10               # days 2023-02-22 .. 2023-03-03 straddle SEAL
TENORS = (7, 30, 60, 100)                              # 100-day expiries of late days pass EXPIRY_SEAL
MONEYNESS = (0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.25)
PHI = NormalDist().cdf


# -- synthetic data ------------------------------------------------------------------------------


def black_price(right, spot, growth, strike, vol, days):
    """A Black-76 price from the scalar owner, the rate chosen so its discount is 1 / growth."""
    years = days / KNOBS["year_days"]
    return option_pricing.black76(right, spot * growth, strike, vol, years, math.log(growth) / years)


def make_rows(seed=0):
    """Plain dict rows per unit. Special rows are named in the returned ``marks`` (unit, row number)."""
    rng = np.random.default_rng(seed)
    rows, marks, number = {unit: [] for unit in UNITS}, {}, itertools.count()

    def add(unit, day, tenor, right, strike, spot, growth, price, mark=None):
        row = {"d": day.isoformat(), "e": day + timedelta(days=tenor), "cp": right, "k": strike, "s": spot,
               "g": growth, "mid": price, "dte": tenor, "n": next(number), "note": f"r{right}"}
        rows[unit].append(row)
        if mark:
            marks.setdefault(mark, []).append((unit, len(rows[unit]) - 1))

    for unit in UNITS:
        for offset in range(DAYS):
            day = FIRST_DAY + timedelta(days=offset)
            for tenor in TENORS:
                spot = 100.0 * (1 + 0.01 * rng.normal())
                growth = math.exp(0.03 * tenor / 365.0)
                for ratio in MONEYNESS:
                    strike = round(spot * ratio, 2)
                    vol = 0.25 - 0.3 * math.log(strike / (spot * growth)) + 0.01 * rng.normal()
                    for right in ("C", "P"):
                        add(unit, day, tenor, right, strike, spot, growth,
                            black_price({"C": "call", "P": "put"}[right], spot, growth, strike, vol, tenor))
    # chain A/day0/tenor7 keeps only two priceable rows: null, NaN, zero and too-large prices elsewhere
    first = [i for i, r in enumerate(rows["A"]) if r["d"] == FIRST_DAY.isoformat() and r["dte"] == 7]
    for j, i in enumerate(first[2:]):
        rows["A"][i]["mid"] = (None, float("nan"), 0.0, 1e6)[j % 4]
        marks.setdefault("unpriceable", []).append(("A", i))
    marks["two_priced"] = [("A", i) for i in first[:2]]
    # chain A/day1/tenor30: every strike the same, so the strikes do not spread
    same = [i for i, r in enumerate(rows["A"]) if r["d"] == (FIRST_DAY + timedelta(days=1)).isoformat()
            and r["dte"] == 30]
    for i in same:
        row = rows["A"][i]
        row["k"] = round(row["s"] * 1.02, 2)
        row["mid"] = black_price({"C": "call", "P": "put"}[row["cp"]], row["s"], row["g"], row["k"], 0.3, 30)
    marks["same_strike"] = [("A", i) for i in same]
    # a null strike, and a lone row with a null right in its own chain (an expiry no other row has)
    rows["B"][3]["k"] = None
    marks["null_strike"] = [("B", 3)]
    day = FIRST_DAY + timedelta(days=2)
    add("B", day, 11, None, 100.0, 100.0, 1.0, 2.0, mark="null_right")
    return rows, marks


def member_table(part):
    return pa.table({name: [row[name] for row in part] for name in SCHEMA.names}, schema=SCHEMA)


def build_store(tmp_path, tables):
    """Acquire ``{unit: table}`` as members ``u=<unit>/part-0.parquet`` of a real onboarding store."""
    archive = tmp_path / "archive"
    archive.mkdir()
    for unit, table in tables.items():
        os.makedirs(archive / f"u={unit}")
        pq.write_table(table, archive / f"u={unit}" / "part-0.parquet", row_group_size=53)
    ticks = itertools.count()
    start = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    patch = pytest.MonkeyPatch()
    patch.setattr(acquire_module, "utc_now",
                  lambda: (start + timedelta(seconds=next(ticks))).isoformat(timespec="seconds"))
    try:
        root = OnboardingRoot.create(str(tmp_path / "ob"))
        registry = root.registry()
        version = registry.register("source_config", {
            "name": SOURCE, "catalog_source": SOURCE, "connector": "localblobs",
            "config": {"path": str(archive), "as_of": "2026-01-01T00:00:00+00:00"}}, origin="test")
        registry.transition(version, "active", origin="test")
        run_acquisition(root, registry, SOURCE, STREAM, "backfill")
    finally:
        patch.undo()
    return {"root": root.root, "source": SOURCE, "stream": STREAM,
            "snapshot": payload_files(root.root, SOURCE, STREAM)["manifest_sha256"],
            "include": ["u=*/part-0.parquet"], "columns": dict(COLUMNS),
            "read_bounds": {"d": {"end_before": SEAL}, "e": {"end_before": EXPIRY_SEAL}}}


def node_params(source, root, **over):
    params = {"sources": [source], "fields": dict(FIELDS), "chain": list(CHAIN), "names": dict(NAMES),
              "root": str(root), **json.loads(json.dumps(KNOBS))}
    params.update(over)
    return params


def in_bounds(part):
    seal, e_seal = date.fromisoformat(SEAL), date.fromisoformat(EXPIRY_SEAL)
    return [row for row in part if date.fromisoformat(row["d"]) < seal and row["e"] < e_seal]


def ctx(tmp_path):
    return NodeContext(name="t", asof="2026-01-10", run_dir=str(tmp_path / "run"))


def as_float(values):
    return np.array([np.nan if v is None else float(v) for v in values], dtype=np.float64)


# -- the reference: the one-off's arithmetic, linear branch -------------------------------------------


def reference_smile(part, knobs=KNOBS, chain=CHAIN):
    """Return ``(implied vol, flat, smile, fallback)`` by the one-off's ``smile(x)`` (branch "l"), verbatim.

    Only the knobs come from ``knobs`` (default ``KNOBS``); the chain key joins the ``chain`` columns (default ``d|e``, the one-off's ``quote_date|expiry``).
    ``pd.factorize`` is replaced by ``numpy.unique``: ``bincount`` sums in row order whatever the codes are.
    """
    ndtr = special.ndtr
    t = as_float([r["dte"] for r in part]) / float(knobs["year_days"])
    g = as_float([r["g"] for r in part])
    F = as_float([r["s"] for r in part]) * g
    K = as_float([r["k"] for r in part])
    call = np.array([r["cp"] == FIELDS["call"] for r in part])
    P = as_float([r["mid"] for r in part])
    df = 1.0 / g
    with np.errstate(all="ignore"):
        def price(v):
            sd = v * np.sqrt(t); d1 = np.log(F / K) / sd + sd / 2; d2 = d1 - sd  # noqa: E702
            return np.where(call, df * (F * ndtr(d1) - K * ndtr(d2)), df * (K * ndtr(-d2) - F * ndtr(-d1)))
        lo, hi = np.full(len(part), knobs["vol_bounds"][0]), np.full(len(part), knobs["vol_bounds"][1])
        margin = knobs["price_margin"]
        ok = (P > price(lo) + margin) & (P < price(hi) - margin) & np.isfinite(P)
        for _ in range(knobs["steps"]):
            m = 0.5 * (lo + hi); up = price(m) < P; lo = np.where(up, m, lo); hi = np.where(up, hi, m)  # noqa: E702
        v = 0.5 * (lo + hi); d2 = np.log(F / K) / (v * np.sqrt(t)) - v * np.sqrt(t) / 2  # noqa: E702
        pm = np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan)
        k = np.log(K / F)
        gid = np.unique(np.array(["|".join(str(r[c]) for c in chain) for r in part]), return_inverse=True)[1]
        G = gid.max() + 1
        w = ok.astype(float); n = np.bincount(gid, w, G)  # noqa: E702
        kb = np.bincount(gid, np.where(ok, k, 0), G) / np.maximum(n, 1)
        u = np.where(ok, k - kb[gid], 0.0); vv = np.where(ok, v, 0.0)  # noqa: E702
        S = lambda a: np.bincount(gid, a, G)  # noqa: E731
        s2, t1 = S(u * u), S(vv * u)
        bl = t1 / s2
        sl = np.where((n >= knobs["min_chain"])[gid] & (s2[gid] > knobs["min_spread"]), bl[gid], np.nan)
        dens = np.sqrt(t) * np.exp(-d2 * d2 / 2) / np.sqrt(2 * np.pi)
        clip = knobs["clip"]
        p = np.where(call, ndtr(d2) - dens * sl, ndtr(-d2) + dens * sl)
        bad = ~(ok & np.isfinite(p) & (p > clip) & (p < 1 - clip))
    return np.where(ok, v, np.nan), pm, np.where(bad, pm, p), bad


def pack_pieces(part):
    """Run the pack's public array pieces on plain rows (nulls as NaN), the node's own sequence."""
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    smile = SmileSlope(KNOBS["min_chain"], KNOBS["min_spread"], KNOBS["clip"])
    call = np.array([r["cp"] == FIELDS["call"] for r in part])
    spot, growth = as_float([r["s"] for r in part]), as_float([r["g"] for r in part])
    strike, days, price = as_float([r["k"] for r in part]), as_float([r["dte"] for r in part]), as_float(
        [r["mid"] for r in part])
    groups = np.unique(np.array([f"{r['d']}|{r['e']}" for r in part]), return_inverse=True)[1]
    vol = pricer.implied_vol(call, price, spot, growth, strike, days)
    flat = pricer.itm_probability(call, vol, spot, growth, strike, days)
    slope = smile.slopes(groups, pricer.log_moneyness(spot, growth, strike), vol)
    prob, fallback = smile.probability(call, pricer.d2(vol, spot, growth, strike, days), pricer.years(days),
                                       slope, flat)
    return vol, flat, prob, fallback


# -- fixtures --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def data():
    return make_rows()


@pytest.fixture(scope="module")
def source(tmp_path_factory, data):
    rows, _marks = data
    return build_store(tmp_path_factory.mktemp("opt"), {unit: member_table(rows[unit]) for unit in UNITS})


@pytest.fixture(scope="module")
def built(source, tmp_path_factory):
    root = tmp_path_factory.mktemp("cols")
    out = OptionProbabilityColumns("cols", node_params(source, root)).run(ctx(tmp_path_factory.mktemp("c")), {})
    return out


def written(built, unit):
    return pq.read_table(os.path.join(built["directory"], f"u={unit}", "part-0.parquet"))


# -- I1, I2, I3: Black76Columns ---------------------------------------------------------------------


def random_options(seed, size):
    rng = np.random.default_rng(seed)
    spot = rng.uniform(50, 150, size)
    growth = rng.uniform(0.98, 1.06, size)
    strike = spot * growth * rng.uniform(0.9, 1.1, size)     # well conditioned: vega far from zero
    vol = rng.uniform(0.15, 1.0, size)
    days = rng.integers(30, 700, size).astype(float)
    call = rng.random(size) < 0.5
    price = np.array([black_price("call" if c else "put", s, g, k, v, d)
                      for c, s, g, k, v, d in zip(call, spot, growth, strike, vol, days)])
    return call, price, spot, growth, strike, days, vol


def test_implied_vol_agrees_with_the_scalar_owner_and_reprices_its_input():
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    call, price, spot, growth, strike, days, true_vol = random_options(1, 300)
    got = pricer.implied_vol(call, price, spot, growth, strike, days)
    assert got.shape == price.shape and np.isfinite(got).all()
    for c, p, s, g, k, d, v in zip(call, price, spot, growth, strike, days, got):
        years = d / KNOBS["year_days"]
        rate = math.log(g) / years
        right = "call" if c else "put"
        scalar = option_pricing.black76_implied_vol(right, p, s * g, k, years, rate)
        assert abs(v - scalar) < 1e-7, (v, scalar)
        assert abs(option_pricing.black76(right, s * g, k, v, years, rate) - p) < 1e-9 * max(1.0, p)
    np.testing.assert_allclose(got, true_vol, rtol=0, atol=1e-7)


def test_implied_vol_is_nan_where_the_price_is_not_strictly_inside_the_bracket_and_never_filled():
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    lo, hi = KNOBS["vol_bounds"]
    base = dict(spot=100.0, growth=1.01, strike=100.0, days=30.0)
    low = black_price("call", base["spot"], base["growth"], base["strike"], lo, base["days"])
    high = black_price("call", base["spot"], base["growth"], base["strike"], hi, base["days"])
    prices = np.array([low, high, low * 0.5, high * 2, np.nan, np.inf, -1.0, 5.0])
    n = len(prices)
    got = pricer.implied_vol(np.ones(n, bool), prices, *(np.full(n, base[k]) for k in ("spot", "growth", "strike",
                                                                                         "days")))
    assert np.isnan(got[:7]).all() and np.isfinite(got[7])
    bad_inputs = pricer.implied_vol(np.ones(4, bool), np.full(4, 5.0), np.array([np.nan, 100, 100, 100.0]),
                                    np.array([1.0, np.nan, 1, 1]), np.array([100.0, 100, np.nan, 100]),
                                    np.array([30.0, 30, 30, np.nan]))
    assert np.isnan(bad_inputs).all()


def test_the_bracket_and_the_step_count_are_the_callers():
    call, price, spot, growth, strike, days, true_vol = random_options(2, 50)
    coarse = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], 5, KNOBS["price_margin"])
    assert np.abs(coarse.implied_vol(call, price, spot, growth, strike, days) - true_vol).max() > 1e-3
    narrow = Black76Columns(KNOBS["year_days"], [0.05, 0.3], KNOBS["steps"], KNOBS["price_margin"])
    got = narrow.implied_vol(call, price, spot, growth, strike, days)
    inside = (true_vol > 0.05 + 1e-6) & (true_vol < 0.3 - 1e-6)
    assert inside.any() and (~inside).any()
    assert np.isnan(got[~inside]).all() and np.allclose(got[inside], true_vol[inside], atol=1e-9)
    other_year = Black76Columns(360, KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    assert other_year.years(np.array([180.0]))[0] == 0.5


def test_itm_probability_is_phi_of_d2_for_a_call_and_of_minus_d2_for_a_put():
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    call, _price, spot, growth, strike, days, vol = random_options(3, 200)
    got = pricer.itm_probability(call, vol, spot, growth, strike, days)
    for c, s, g, k, d, v, p in zip(call, spot, growth, strike, days, vol, got):
        root = v * math.sqrt(d / KNOBS["year_days"])
        d2 = math.log(s * g / k) / root - root / 2
        assert abs(p - (PHI(d2) if c else PHI(-d2))) < 1e-12
    assert np.isnan(pricer.itm_probability(np.array([True]), np.array([np.nan]), np.array([100.0]),
                                           np.array([1.0]), np.array([100.0]), np.array([30.0]))).all()


def test_price_agrees_with_the_scalar_owner():
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    call, price, spot, growth, strike, days, vol = random_options(4, 50)
    assert np.abs(growth - 1).max() > 0.01                      # the discount matters on these rows
    np.testing.assert_allclose(pricer.price(call, vol, spot, growth, strike, days), price, rtol=1e-12, atol=1e-12)


def test_a_zero_or_negative_growth_gives_nan_and_no_warning():
    pricer = Black76Columns(KNOBS["year_days"], KNOBS["vol_bounds"], KNOBS["steps"], KNOBS["price_margin"])
    call, growth = np.array([True, False, True, False]), np.array([0.0, 0.0, -1.0, -1.0])
    spot, strike, days = np.full(4, 100.0), np.full(4, 100.0), np.full(4, 30.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        vol = pricer.implied_vol(call, np.full(4, 5.0), spot, growth, strike, days)
        pricer.price(call, np.full(4, 0.2), spot, growth, strike, days)
        flat = pricer.itm_probability(call, np.full(4, 0.2), spot, growth, strike, days)
        moneyness = pricer.log_moneyness(spot, growth, strike)
    assert np.isnan(vol).all() and np.isnan(flat[2:]).all() and np.isnan(moneyness[2:]).all()


@pytest.mark.parametrize("args, message", [
    ((0, [1e-4, 10.0], 80, 0.0), "year_days"),
    ((365, [0.5, 0.5], 80, 0.0), "vol_bounds"),
    ((365, [0.0, 1.0], 80, 0.0), "vol_bounds"),
    ((365, [1e-4, 10.0], 0, 0.0), "steps"),
    ((365, [1e-4, 10.0], 80, -1.0), "price_margin"),
])
def test_black76_columns_refuses_a_bad_knob(args, message):
    assert any(message in p for p in Black76Columns.problems(*args))
    with pytest.raises(ValueError, match=message):
        Black76Columns(*args)


# -- I4: SmileSlope --------------------------------------------------------------------------------


def test_the_slope_is_least_squares_over_the_rows_with_a_vol_and_unusable_groups_get_none():
    smile = SmileSlope(3, KNOBS["min_spread"], KNOBS["clip"])
    groups = np.array([0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 2])
    k = np.array([-0.2, -0.1, 0.1, 0.3, -0.1, 0.0, 0.1, 0.05, 0.05, 0.05, 0.05])
    vol = np.array([0.30, 0.27, np.nan, 0.2, 0.25, np.nan, 0.21, 0.2, 0.21, 0.22, 0.2])
    got = smile.slopes(groups, k, vol)
    xs, ys = [-0.2, -0.1, 0.3], [0.30, 0.27, 0.2]                 # group 0: three rows with a vol
    mean = sum(xs) / 3
    want = sum(y * (x - mean) for x, y in zip(xs, ys)) / sum((x - mean) ** 2 for x in xs)
    assert np.allclose(got[:4], want, rtol=0, atol=1e-14)
    assert np.isnan(got[4:7]).all()                               # group 1: two rows with a vol < min_chain
    assert np.isnan(got[7:]).all()                                # group 2: strikes do not spread
    two = SmileSlope(2, KNOBS["min_spread"], KNOBS["clip"]).slopes(groups, k, vol)
    assert np.allclose(two[4:7], (0.21 - 0.25) / 0.2, atol=1e-14)
    spread = SmileSlope(3, 0.5, KNOBS["clip"]).slopes(groups, k, vol)
    assert np.isnan(spread[:4]).all()                             # sum(u*u) = 0.14 is not above 0.5


def test_calls_and_puts_of_a_chain_are_pooled_in_one_fit():
    smile = SmileSlope(3, KNOBS["min_spread"], KNOBS["clip"])
    k = np.array([-0.2, -0.1, 0.0, 0.1, 0.2])
    vol = np.array([0.3, 0.28, 0.25, 0.24, 0.2])
    pooled = smile.slopes(np.zeros(5, int), k, vol)
    assert np.allclose(pooled, np.polyfit(k, vol, 1)[0], atol=1e-14)
    # the probability step uses the right only for the sign, never to split the fit
    call = np.array([True, False, True, False, True])
    d2 = np.full(5, 0.1)
    prob, _ = smile.probability(call, d2, np.full(5, 0.25), pooled, np.where(call, PHI(0.1), PHI(-0.1)))
    assert np.allclose(prob[call], PHI(0.1) - 0.5 * math.exp(-0.005) / math.sqrt(2 * math.pi) * pooled[0])


def test_the_smile_probability_and_each_fallback_reason():
    clip = 1e-3
    smile = SmileSlope(3, KNOBS["min_spread"], clip)
    call = np.array([True, False, True, True, False, True])
    d2 = np.array([0.3, 0.3, 0.3, 0.3, -4.0, 0.3])
    years = np.array([0.25, 0.25, 0.25, 0.25, 0.25, 0.25])
    slope = np.array([-0.4, -0.4, np.nan, 50.0, 0.0, -0.4])
    flat = np.array([PHI(0.3), PHI(-0.3), PHI(0.3), PHI(0.3), PHI(4.0), np.nan])
    prob, fallback = smile.probability(call, d2, years, slope, flat)
    dens = 0.5 * math.exp(-0.045) / math.sqrt(2 * math.pi)
    assert abs(prob[0] - (PHI(0.3) + dens * 0.4)) < 1e-14 and not fallback[0]
    assert abs(prob[1] - (PHI(-0.3) - dens * 0.4)) < 1e-14 and not fallback[1]
    assert prob[2] == flat[2] and fallback[2]                     # no usable slope
    assert prob[3] == flat[3] and fallback[3]                     # smile probability below clip
    assert prob[4] == flat[4] and fallback[4]                     # 1 - Phi(-4) is above 1 - clip
    assert np.isnan(prob[5]) and fallback[5]                      # no flat value: nothing to keep


def test_the_logit_is_of_the_clipped_probability():
    smile = SmileSlope(3, KNOBS["min_spread"], 1e-3)
    got = smile.logit(np.array([0.5, 0.2, 1e-9, 1 - 1e-9, np.nan]))
    assert got[0] == 0.0 and abs(got[1] - math.log(0.2 / 0.8)) < 1e-15
    assert abs(got[2] - math.log(1e-3 / (1 - 1e-3))) < 1e-12 and abs(got[3] + got[2]) < 1e-12
    assert np.isnan(got[4])


@pytest.mark.parametrize("args, message", [
    ((1, 1e-12, 1e-6), "min_chain"),
    ((3, -1.0, 1e-6), "min_spread"),
    ((3, 1e-12, 0.0), "clip"),
    ((3, 1e-12, 0.5), "clip"),
])
def test_smile_slope_refuses_a_bad_knob(args, message):
    assert any(message in p for p in SmileSlope.problems(*args))
    with pytest.raises(ValueError, match=message):
        SmileSlope(*args)


# -- I5: bit-level parity with the one-off ---------------------------------------------------------


def test_the_array_pieces_match_the_one_off_bit_for_bit(data):
    rows, marks = data
    part = in_bounds(rows["A"])
    ref = reference_smile(part)
    got = pack_pieces(part)
    for name, want, have in zip(("vol", "flat", "smile"), ref[:3], got[:3]):
        np.testing.assert_array_equal(have, want, err_msg=name)          # bit for bit (NaN where NaN)
    defined = np.isfinite(ref[1])
    np.testing.assert_array_equal(got[3][defined], ref[3][defined])
    assert defined.sum() > 100 and (~defined).sum() >= 5
    assert ref[3][defined].any() and not ref[3][defined].all()


def assert_node_matches_reference(out, rows, knobs=KNOBS, names=NAMES, right_column="cp"):
    """Every written row of ``out`` equals ``reference_smile`` run with ``knobs``, read through ``names``."""
    for unit in UNITS:
        part = [r for r in in_bounds(rows[unit]) if r["cp"] is not None]
        table = written(out, unit)
        right = table.column(right_column).to_pylist()
        keep = np.array([r is not None for r in right])
        vol, flat, smile, bad = reference_smile(part, knobs)
        out_columns = {key: table.column(names[key]).to_pylist() for key in names}
        have = {key: np.array([np.nan if v is None else v for v in values], dtype=float)[keep]
                for key, values in out_columns.items() if key != "fallback"}
        flags = [f for f, k in zip(out_columns["fallback"], keep) if k]
        np.testing.assert_allclose(have["implied_vol"], vol, rtol=0, atol=1e-12, equal_nan=True)
        np.testing.assert_allclose(have["flat_probability"], flat, rtol=0, atol=1e-12, equal_nan=True)
        np.testing.assert_allclose(have["smile_probability"], smile, rtol=0, atol=1e-12, equal_nan=True)
        defined = np.isfinite(flat)
        assert [f for f, d in zip(flags, defined) if d] == bad[defined].tolist()
        assert all(f is None for f, d in zip(flags, defined) if not d)
        lg = lambda p: special.logit(np.clip(p, knobs["clip"], 1 - knobs["clip"]))  # noqa: E731
        np.testing.assert_allclose(have["flat_logit"], lg(flat), rtol=0, atol=1e-9, equal_nan=True)
        np.testing.assert_allclose(have["smile_logit"], lg(smile), rtol=0, atol=1e-9, equal_nan=True)


def test_the_node_matches_the_one_off_on_every_written_row(built, data):
    rows, _marks = data
    assert_node_matches_reference(built, rows)


#: A projection that renames every column, so no default name can reach the computation by accident.
RENAMED = {"d": "day", "e": "expiry", "cp": "kind", "k": "strike_px", "s": "spot_px", "g": "carry", "mid": "quote",
           "dte": "tenor", "n": "row", "note": "memo"}
RENAMED_FIELDS = {"right": "kind", "strike": "strike_px", "spot": "spot_px", "growth": "carry", "price": "quote",
                  "days": "tenor", "call": "C", "put": "P"}
RENAMED_CHAIN = ["day", "expiry"]
RENAMED_NAMES = {"implied_vol": "sigma", "flat_probability": "q_flat", "smile_probability": "q_smile",
                 "fallback": "kept_flat", "flat_logit": "z_flat", "smile_logit": "z_smile"}
#: One non-default value per knob, each chosen so it moves at least one output on the fixture rows.
KNOB_MOVES = [("year_days", 360), ("vol_bounds", [0.2, 0.3]), ("steps", 20), ("price_margin", 0.05),
              ("min_chain", 13), ("min_spread", 0.2), ("clip", 0.05)]


@pytest.mark.parametrize("knob, value", KNOB_MOVES)
def test_the_node_passes_each_knob_and_every_name_to_the_computation(source, tmp_path, data, knob, value):
    rows, _marks = data
    knobs = dict(KNOBS, **{knob: value})
    moved = False                                   # the knob must change some output, or the test is vacuous
    for unit in UNITS:
        part = [r for r in in_bounds(rows[unit]) if r["cp"] is not None]
        for before, after in zip(reference_smile(part), reference_smile(part, knobs)):
            before, after = np.asarray(before, dtype=float), np.asarray(after, dtype=float)
            same = np.isclose(before, after, rtol=0, atol=1e-9) | (np.isnan(before) & np.isnan(after))
            moved = moved or not same.all()
    assert moved, knob
    renamed = dict(source, columns=dict(RENAMED))
    out = OptionProbabilityColumns("cols", node_params(
        renamed, tmp_path / "cols", fields=dict(RENAMED_FIELDS), chain=list(RENAMED_CHAIN),
        names=dict(RENAMED_NAMES), **{knob: value})).run(ctx(tmp_path), {})
    for unit in UNITS:
        assert written(out, unit).column_names == list(RENAMED.values()) + list(RENAMED_NAMES.values())
    assert_node_matches_reference(out, rows, knobs, RENAMED_NAMES, "kind")


def test_the_special_chains_fall_back_as_the_one_off_does(built, data):
    rows, marks = data
    table = written(built, "A")
    by_n = dict(zip(table.column("n").to_pylist(), table.column("fb").to_pylist()))
    for mark in ("two_priced", "same_strike"):
        flags = [by_n[rows[unit][i]["n"]] for unit, i in marks[mark]]
        assert flags and all(flag is True for flag in flags), mark


def shared_expiry_rows(seed=3):
    """Plain rows of one unit: three quote dates whose chains share two expiries, each chain with its own smile."""
    rng = np.random.default_rng(seed)
    rows, number = [], itertools.count()
    expiries = (FIRST_DAY + timedelta(days=40), FIRST_DAY + timedelta(days=70))
    for offset, slope in enumerate((-0.1, -0.3, -0.5)):
        day = FIRST_DAY + timedelta(days=offset)
        for expiry, steepness in zip(expiries, (1.0, 0.4)):
            tenor = (expiry - day).days
            spot, growth = 100.0 * (1 + 0.01 * rng.normal()), math.exp(0.03 * tenor / 365.0)
            for ratio in MONEYNESS:
                strike = round(spot * ratio, 2)
                vol = 0.25 + steepness * slope * math.log(strike / (spot * growth))
                for right in ("C", "P"):
                    rows.append({"d": day.isoformat(), "e": expiry, "cp": right, "k": strike, "s": spot, "g": growth,
                                 "mid": black_price({"C": "call", "P": "put"}[right], spot, growth, strike, vol, tenor),
                                 "dte": tenor, "n": next(number), "note": f"r{right}"})
    return rows


def test_quote_dates_that_share_an_expiry_are_separate_chains(tmp_path):
    part = shared_expiry_rows()
    quote_dates = {}
    for row in part:
        quote_dates.setdefault(row["e"], set()).add(row["d"])
    assert sorted(len(days) for days in quote_dates.values()) == [3, 3]      # several quote dates per expiry
    assert in_bounds(part) == part
    source = build_store(tmp_path, {"A": member_table(part)})
    out = OptionProbabilityColumns("cols", node_params(source, tmp_path / "cols")).run(ctx(tmp_path), {})
    got = np.array(written(out, "A").column(NAMES["smile_probability"]).to_pylist(), dtype=float)
    want = reference_smile(part)[2]
    np.testing.assert_allclose(got, want, rtol=0, atol=1e-12)
    for one_column in (["e"], ["d"]):                  # a node that ignored either chain column pools other chains
        assert np.nanmax(np.abs(reference_smile(part, chain=one_column)[2] - got)) > 1e-6, one_column


# -- I6: the node's knobs ---------------------------------------------------------------------------


def test_the_params_tuple_is_the_parents_plus_the_knobs():
    assert OptionProbabilityColumns._PARAMS == ParquetStreamRows._PARAMS + (
        "fields", "chain", "year_days", "vol_bounds", "steps", "price_margin", "min_chain", "min_spread",
        "clip", "names", "root")
    assert OptionProbabilityColumns.role == "data"
    assert OptionProbabilityColumns.outputs == ("directory", "manifest")
    assert op.NODE_KINDS == ()


def test_a_well_formed_declaration_has_no_problem(source):
    assert OptionProbabilityColumns.validate_params(node_params(source, "/nowhere")) == []


@pytest.mark.parametrize("over, message", [
    ({"fields": {k: v for k, v in FIELDS.items() if k != "days"}}, "fields"),
    ({"fields": dict(FIELDS, put="C")}, "fields"),
    ({"fields": dict(FIELDS, strike="")}, "fields"),
    ({"fields": dict(FIELDS, strike="absent")}, "does not project"),
    ({"fields": dict(FIELDS, spot="k")}, "distinct non-empty column names"),
    ({"chain": []}, "chain"),
    ({"chain": ["d", "d"]}, "chain"),
    ({"chain": ["d", "absent"]}, "does not project"),
    ({"year_days": 0}, "year_days"),
    ({"year_days": True}, "year_days"),
    ({"vol_bounds": [1.0, 0.5]}, "vol_bounds"),
    ({"vol_bounds": [0.1]}, "vol_bounds"),
    ({"steps": 0}, "steps"),
    ({"steps": 1.5}, "steps"),
    ({"price_margin": -1.0}, "price_margin"),
    ({"min_chain": 1}, "min_chain"),
    ({"min_spread": -1.0}, "min_spread"),
    ({"clip": 0.5}, "clip"),
    ({"clip": "x"}, "clip"),
    ({"names": {k: v for k, v in NAMES.items() if k != "fallback"}}, "names"),
    ({"names": dict(NAMES, fallback="iv")}, "names"),
    ({"names": dict(NAMES, fallback="k")}, "already"),
    ({"root": ""}, "root"),
    ({"surprise": 1}, "surprise"),
])
def test_default_deny_and_each_broken_knob(source, over, message):
    problems = OptionProbabilityColumns.validate_params(dict(node_params(source, "/nowhere"), **over))
    assert any(message in problem for problem in problems), problems


@pytest.mark.parametrize("knob", ["fields", "chain", "year_days", "vol_bounds", "steps", "price_margin",
                                  "min_chain", "min_spread", "clip", "names", "root"])
def test_every_knob_is_required(source, knob):
    params = node_params(source, "/nowhere")
    del params[knob]
    problems = OptionProbabilityColumns.validate_params(params)
    assert len(problems) == 1 and knob in problems[0], problems


def test_one_problem_per_broken_knob(source):
    problems = OptionProbabilityColumns.validate_params(
        node_params(source, "/nowhere", year_days=-1, steps=0, clip=2.0, min_chain="3"))
    assert len(problems) == 4, problems


@pytest.mark.parametrize("key", ["where", "iso_fields"])
def test_the_record_grammar_of_a_source_is_refused(source, key):
    bad = dict(source, **{key: [{"field": "d", "op": "!=", "value": None}] if key == "where" else ["d"]})
    problems = OptionProbabilityColumns.validate_params(node_params(bad, "/nowhere"))
    assert any(f"unknown key {key!r}" in problem for problem in problems), problems


def test_a_right_value_that_is_neither_call_nor_put_refuses_and_leaves_no_directory(tmp_path, data):
    rows, _ = data
    part = [dict(r) for r in rows["B"]]
    part[5]["cp"] = "X"
    source = build_store(tmp_path, {"B": member_table(part)})
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match="right"):
        OptionProbabilityColumns("cols", node_params(source, root)).run(ctx(tmp_path), {})
    assert not [name for name in os.listdir(root) if not name.endswith(".lock")]


def no_output_left(root):
    return not [name for name in os.listdir(root) if not name.endswith(".lock")]


def with_bucket(part, values):
    """``member_table(part)`` plus a float64 column ``bucket``."""
    return member_table(part).append_column("bucket", pa.array(values, type=pa.float64()))


def test_a_member_altered_after_the_pin_refuses_and_leaves_no_directory(tmp_path, data):
    rows, _ = data
    source = build_store(tmp_path, {"A": member_table(rows["A"])})
    root = tmp_path / "cols"
    node = OptionProbabilityColumns("cols", node_params(source, root))
    path = node._snapshots()[0]["files"][0][1]          # the pin is verified once per process
    os.chmod(path, 0o644)
    pq.write_table(member_table(rows["A"][:20]), path)
    with pytest.raises(ValueError, match="no longer matches manifest sha256"):
        node.run(ctx(tmp_path), {})
    assert no_output_left(root)


def test_one_member_path_in_two_sources_refuses_and_leaves_no_directory(source, tmp_path):
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match="occur in more than one source"):
        OptionProbabilityColumns("cols", node_params(source, root, sources=[source, dict(source)])).run(
            ctx(tmp_path), {})
    assert no_output_left(root)


def test_a_null_chain_value_refuses_and_leaves_no_directory(tmp_path, data):
    rows, _ = data
    part = [dict(r) for r in rows["A"]]
    part[4]["note"] = None
    source = build_store(tmp_path, {"A": member_table(part)})
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match="chain column 'note' holds 1 null"):
        OptionProbabilityColumns("cols", node_params(source, root, chain=["d", "e", "note"])).run(ctx(tmp_path), {})
    assert no_output_left(root)


def test_a_nan_chain_value_refuses_like_a_null(tmp_path, data):
    rows, _ = data
    values = [0.5] * len(rows["A"])
    values[4] = float("nan")
    source = dict(build_store(tmp_path, {"A": with_bucket(rows["A"], values)}), columns=dict(COLUMNS, bucket="bucket"))
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match="chain column 'bucket' holds 1 NaN"):
        OptionProbabilityColumns("cols", node_params(source, root, chain=["d", "e", "bucket"])).run(ctx(tmp_path), {})
    assert no_output_left(root)


def test_float_chain_values_group_exactly_never_truncated(tmp_path, data):
    rows, _ = data
    part = rows["A"]                                    # no null right in this unit
    bucket = [0.25 if r["cp"] == "C" else 0.75 for r in part]
    source = dict(build_store(tmp_path, {"A": with_bucket(part, bucket)}), columns=dict(COLUMNS, bucket="bucket"))

    def smile(chain, where):
        out = OptionProbabilityColumns("cols", node_params(source, tmp_path / where, chain=chain)).run(
            ctx(tmp_path), {})
        return written(out, "A").column(NAMES["smile_probability"]).to_pylist()

    by_bucket, by_right = smile(["d", "e", "bucket"], "bucket"), smile(["d", "e", "cp"], "right")
    assert by_bucket == by_right
    assert by_bucket != smile(["d", "e"], "pooled")     # splitting the chain moves the smile here


def test_a_build_with_no_row_inside_the_bounds_refuses_and_leaves_no_directory(source, tmp_path):
    early = dict(source, read_bounds={"d": {"end_before": "2020-01-01"}, "e": {"end_before": EXPIRY_SEAL}})
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match="no row survives the bounds"):
        OptionProbabilityColumns("cols", node_params(early, root)).run(ctx(tmp_path), {})
    assert no_output_left(root)


def test_a_zero_or_negative_growth_row_has_null_outputs_and_raises_no_warning(tmp_path, data):
    rows, _ = data
    part = [dict(r) for r in rows["A"]]
    part[30]["g"], part[31]["g"] = 0.0, -1.0
    source = build_store(tmp_path, {"A": member_table(part)})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = OptionProbabilityColumns("cols", node_params(source, tmp_path / "cols")).run(ctx(tmp_path), {})
    table = written(out, "A")
    for i in (30, 31):
        at = table.column("n").to_pylist().index(part[i]["n"])
        assert all(table.column(name)[at].as_py() is None for name in NAMES.values()), i


def test_the_call_and_put_values_are_the_declarations(tmp_path, data, built):
    rows, _ = data
    swap = {"C": "call", "P": "put", None: None}
    part = [dict(r, cp=swap[r["cp"]]) for r in rows["A"]]
    source = build_store(tmp_path, {"A": member_table(part)})
    out = OptionProbabilityColumns("cols", node_params(
        source, tmp_path / "cols", fields=dict(FIELDS, call="call", put="put"))).run(ctx(tmp_path), {})
    mine, theirs = written(out, "A"), written(built, "A")
    for name in NAMES.values():
        assert mine.column(name).to_pylist() == theirs.column(name).to_pylist(), name


# -- I7: what is written ----------------------------------------------------------------------------


def test_every_bounded_row_and_every_projected_column_is_written_in_member_order(built, data):
    rows, _ = data
    for unit in UNITS:
        table = written(built, unit)
        want = in_bounds(rows[unit])
        assert table.column_names == SCHEMA.names + list(NAMES.values())
        for name in SCHEMA.names:
            got, exp = table.column(name).to_pylist(), [r[name] for r in want]
            assert len(got) == len(exp) and all(
                a == b or (isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b))
                for a, b in zip(got, exp)), name
            assert table.schema.field(name).type == SCHEMA.field(name).type, name
        assert table.schema.field("fb").type == pa.bool_()
        assert all(table.schema.field(NAMES[key]).type == pa.float64() for key in NAMES if key != "fallback")


def test_the_manifest_counts_and_hashes_every_written_file(built, data, source):
    rows, _ = data
    manifest = built["manifest"]
    with open(os.path.join(built["directory"], "manifest.json"), encoding="utf-8") as handle:
        assert json.load(handle) == manifest
    assert manifest["identity"] == os.path.basename(built["directory"])
    assert manifest["params"]["fields"] == FIELDS and manifest["sources"]
    total = {"rows": 0, "without_vol": 0, "fallback": 0}
    for unit in UNITS:
        rel = f"u={unit}/part-0.parquet"
        entry = manifest["members"][rel]
        table = written(built, unit)
        assert entry["sha256"] == path_hash(os.path.join(built["directory"], rel))
        assert entry["rows"] == table.num_rows == len(in_bounds(rows[unit]))
        assert entry["without_vol"] == table.column("iv").null_count > 0
        assert entry["fallback"] == sum(1 for f in table.column("fb").to_pylist() if f) > 0
        for key in total:
            total[key] += entry[key]
    assert manifest["totals"] == total


def test_a_second_run_reuses_the_build_without_rewriting(source, tmp_path, monkeypatch):
    params = node_params(source, tmp_path / "cols")
    first = OptionProbabilityColumns("cols", params).run(ctx(tmp_path), {})
    stamp = os.stat(os.path.join(first["directory"], "u=A", "part-0.parquet")).st_mtime_ns
    monkeypatch.setattr(OptionProbabilityColumns, "_build", lambda *a, **k: pytest.fail("rebuilt"))
    again = OptionProbabilityColumns("cols", params).run(ctx(tmp_path), {})
    assert again == first
    assert os.stat(os.path.join(first["directory"], "u=A", "part-0.parquet")).st_mtime_ns == stamp
    assert not os.path.exists(first["directory"] + ".pending")
    with pytest.raises(pytest.fail.Exception, match="rebuilt"):
        OptionProbabilityColumns("cols", dict(params, clip=1e-5)).run(ctx(tmp_path), {})


def test_every_knob_the_projection_and_the_bounds_move_the_identity(source):
    base = node_params(source, "/nowhere")
    variants = [
        base,
        dict(base, sources=[dict(source, read_bounds={"d": {"end_before": "2023-02-27"},
                                                      "e": {"end_before": EXPIRY_SEAL}})]),
        dict(base, sources=[dict(source, columns={k: v for k, v in COLUMNS.items() if k != "note"})]),
        dict(base, fields=dict(FIELDS, call="P", put="C")),
        dict(base, chain=["e", "d"]),
        dict(base, year_days=360),
        dict(base, vol_bounds=[1e-3, 10.0]),
        dict(base, steps=60),
        dict(base, price_margin=0.0),
        dict(base, min_chain=4),
        dict(base, min_spread=1e-9),
        dict(base, clip=1e-5),
        dict(base, names=dict(NAMES, fallback="flag")),
    ]
    assert {k for v in variants[3:] for k in v if v[k] != base[k]} == set(OptionProbabilityColumns._PARAMS) - {
        "sources", "root"}
    identities = []
    for params in variants:
        node = OptionProbabilityColumns("cols", params)
        identities.append(node._output_identity(node._snapshots()))
    assert len(set(identities)) == len(variants)
    elsewhere = OptionProbabilityColumns("cols", dict(base, root="/elsewhere"))
    assert elsewhere._output_identity(elsewhere._snapshots()) == identities[0]


def test_another_pin_and_the_output_format_move_the_identity(source, built, tmp_path, data, monkeypatch):
    rows, _ = data
    part = [dict(r) for r in rows["A"]]
    part[0]["note"] = "other bytes"
    other = build_store(tmp_path, {"A": member_table(part), "B": member_table(rows["B"])})
    assert other["snapshot"] != source["snapshot"]
    out = OptionProbabilityColumns("cols", node_params(other, tmp_path / "cols")).run(ctx(tmp_path), {})
    assert os.path.basename(out["directory"]) != os.path.basename(built["directory"])
    assert built["manifest"]["format"] == 1
    node = OptionProbabilityColumns("cols", node_params(source, "/nowhere"))
    before = node._output_identity(node._snapshots())
    monkeypatch.setattr(op, "OUTPUT_FORMAT", 2)
    assert node._output_identity(node._snapshots()) != before


def test_the_second_sources_pin_alone_moves_the_output_directory(tmp_path, data):
    rows, _ = data
    for name in ("first", "second", "altered"):
        (tmp_path / name).mkdir()
    part = [dict(r) for r in rows["B"]]
    part[0]["note"] = "other bytes"
    stores = {"first": build_store(tmp_path / "first", {"A": member_table(rows["A"])}),
              "second": build_store(tmp_path / "second", {"B": member_table(rows["B"])}),
              "altered": build_store(tmp_path / "altered", {"B": member_table(part)})}
    assert stores["altered"]["snapshot"] != stores["second"]["snapshot"]

    def directory(second, where):
        params = node_params(stores["first"], tmp_path / "cols", sources=[stores["first"], second])
        return OptionProbabilityColumns("cols", params).run(ctx(tmp_path / where), {})["directory"]

    base = directory(stores["second"], "base")
    assert directory(dict(stores["second"]), "again") == base
    assert directory(stores["altered"], "altered_run") != base


# -- I8: the date bound -----------------------------------------------------------------------------


def test_no_row_past_a_bound_is_read_or_written(source, tmp_path, monkeypatch, data):
    rows, _ = data
    assert any(date.fromisoformat(r["d"]) >= date.fromisoformat(SEAL) for r in rows["A"])
    assert any(r["e"] >= date.fromisoformat(EXPIRY_SEAL) for r in rows["A"])
    seen, bounds = [], []
    original = DateBoundedParquet.read

    def spy(self):
        table = original(self)
        bounds.append(self.bounds)
        seen.extend(zip(table.column("d").to_pylist(), table.column("e").to_pylist()))
        return table

    monkeypatch.setattr(DateBoundedParquet, "read", spy)
    monkeypatch.setattr(pq, "read_table", lambda *a, **k: pytest.fail("an unbounded read"))
    out = OptionProbabilityColumns("cols", node_params(source, tmp_path / "cols")).run(ctx(tmp_path), {})
    assert bounds == [source["read_bounds"]] * len(UNITS)
    assert seen and max(d for d, _ in seen) < SEAL and max(e for _, e in seen) < date.fromisoformat(EXPIRY_SEAL)
    monkeypatch.undo()
    for unit in UNITS:
        table = written(out, unit)
        assert max(table.column("d").to_pylist()) < SEAL
        assert max(table.column("e").to_pylist()) < date.fromisoformat(EXPIRY_SEAL)


@pytest.mark.parametrize("bounded, open_column", [("d", "e"), ("e", "d")])
def test_a_projected_date_column_without_a_bound_refuses_before_any_read(source, tmp_path, monkeypatch,
                                                                       bounded, open_column):
    half = dict(source, read_bounds={bounded: source["read_bounds"][bounded]})
    monkeypatch.setattr(DateBoundedParquet, "read", lambda self: pytest.fail("a member was read"))
    root = tmp_path / "cols"
    with pytest.raises(ValueError, match=rf"date column\(s\) \['{open_column}'\] .*no read_bounds"):
        OptionProbabilityColumns("cols", node_params(half, root)).run(ctx(tmp_path), {})
    assert no_output_left(root)


def test_a_source_without_read_bounds_is_refused_as_the_parent_refuses_it(source):
    bare = {k: v for k, v in source.items() if k != "read_bounds"}
    mine = OptionProbabilityColumns.validate_params(node_params(bare, "/nowhere"))
    parent = ParquetStreamRows.validate_params({"sources": [bare]})
    assert parent and set(parent) <= set(mine)
    assert any("read_bounds must be a non-empty mapping" in p for p in mine)


# -- I9: no imputation ------------------------------------------------------------------------------


def test_a_row_without_a_usable_price_or_input_has_null_in_all_six_columns(built, data):
    rows, marks = data
    for mark in ("unpriceable", "null_strike", "null_right"):
        for unit, i in marks[mark]:
            table = written(built, unit)
            at = table.column("n").to_pylist().index(rows[unit][i]["n"])
            assert all(table.column(name)[at].as_py() is None for name in NAMES.values()), (mark, unit, i)


# -- I10: purity -------------------------------------------------------------------------------------


def test_the_pack_imports_no_library_at_module_load_and_names_no_domain():
    with open(op.__file__, encoding="utf-8") as handle:
        text = handle.read()
    top = [line for line in text.splitlines() if line.startswith(("import ", "from "))]
    assert not [line for line in top if any(lib in line for lib in ("numpy", "pyarrow", "scipy"))]
    for word in (r"\bitm\b", r"symbol", r"quote_date", r"index_options", r"\bspx\b"):
        assert not re.search(word, text, flags=re.IGNORECASE), word
