"""A seeded synthetic price path with KNOWN conditional-volatility dynamics.

Distribution forecasts need a test bed whose truth is known: a GJR-GARCH(1,1)
process with standardized Student-t shocks has volatility clustering, a
leverage effect (negative shocks raise variance more) and fat tails — the
features a horizon-return distribution model must capture — and every one is
a declared parameter (ADR-0168). Nothing here names an asset or a market.

The generator is ``random.Random(seed)``: the Mersenne Twister's sequence for
a given seed is stable across platforms and Python versions, so a document's
identity (which hashes these params) pins the exact path. Stdlib only.

ADR-0339 adds a second test bed for policies that act on an option chain:
:class:`SynthGbmPaths` draws several seeded, antithetic geometric paths (an
optional mean-reverting log volatility) and emits each day's ``close`` with an
implied vol ``iv``, and :class:`SynthSmileChain` turns those rows into bid/ask
chain rows through :class:`~dskit.pipeline.option_pricing.VolIndexSmileQuotes`,
in the row shape ``OptionStructureLedger`` reads. Two policies run on the same
rows see the same paths and the same quotes.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from dskit.pipeline.node import Node, check_int_param, reject_unknown_params
from dskit.pipeline.option_exposure import DAYS_PER_YEAR
from dskit.pipeline.option_pricing import RIGHTS, VolIndexSmileQuotes
from dskit.pipeline.records import number_ok, price_ok

__all__ = ["GBM_DEFAULTS", "GJR_DEFAULTS", "SynthGbmPaths", "SynthGjrPaths", "SynthSmileChain"]

_DAY_MS = 24 * 60 * 60 * 1000

#: Every knob's default, named ONCE — read by validation, the run and the
#: fingerprint alike. Daily-scale values loosely resembling a broad equity
#: index: ~1% daily vol, persistence 0.98, a leverage term, t(6) shocks.
GJR_DEFAULTS = {
    "n_days": 1500,
    "seed": 0,
    "mu": 0.0003,
    "omega": 2e-6,
    "alpha": 0.02,
    "gamma": 0.12,
    "beta": 0.9,
    "nu": 6.0,
    "s0": 100.0,
    "instrument": "SYN",
    "start_ms": 1000 * _DAY_MS,
}

_FLOATS = ("mu", "omega", "alpha", "gamma", "beta", "nu", "s0")


class SynthGjrPaths(Node):
    """Daily closes from a GJR-GARCH(1,1) process with Student-t shocks (role ``data``).

    ``r_t = mu + sigma_t * eta_t`` with ``sigma_t^2 = omega + (alpha + gamma *
    1{e_{t-1} < 0}) * e_{t-1}^2 + beta * sigma_{t-1}^2`` and ``eta`` a
    unit-variance Student-t with ``nu`` degrees of freedom. Each record
    carries ``close`` and ``cond_vol`` (``sigma_t``, known at ``t - 1``: the
    oracle scale a test can compare a forecast against). Day 0 is the
    starting level and draws no shock; days 0 and 1 carry the
    unconditional variance, and the recursion starts from day 1's shock.

    Parameters
    ----------
    params : dict
        Any of :data:`GJR_DEFAULTS`' keys. ``omega`` > 0, ``alpha``,
        ``gamma``, ``beta`` >= 0 with ``alpha + gamma / 2 + beta < 1``,
        ``nu`` > 2, ``s0`` > 0, ``n_days`` >= 2.

    Examples
    --------
    Two thousand days with a stronger leverage effect::

        node = SynthGjrPaths("market", {"n_days": 2000, "seed": 7, "gamma": 0.15})
        records = node.run(None, {})["records"]
        # -> [{"instrument": "SYN", "asof_ms": ..., "close": 100.03, ...}, ...]
    """

    role = "data"
    outputs = ("records",)
    _PARAMS = tuple(sorted(GJR_DEFAULTS))

    def knob(self, name):
        """Read one knob, falling back to its single named default.

        Parameters
        ----------
        name : str
            A key of :data:`GJR_DEFAULTS`.

        Returns
        -------
        object
            The declared value, or the default.
        """
        return self.params.get(name, GJR_DEFAULTS[name])

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken knob.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        merged = {**GJR_DEFAULTS, **params}
        check_int_param(problems, "n_days", merged["n_days"], ge=2)
        check_int_param(problems, "seed", merged["seed"], ge=0)
        check_int_param(problems, "start_ms", merged["start_ms"], ge=0)
        if not isinstance(merged["instrument"], str) or not merged["instrument"]:
            problems.append(f"instrument must be a non-empty string, got {merged['instrument']!r}")
        bad = [k for k in _FLOATS if not number_ok(merged[k])]
        if bad:
            return problems + [f"{bad} must be finite numbers"]
        if merged["omega"] <= 0 or merged["s0"] <= 0:
            problems.append("omega and s0 must be > 0")
        if min(merged["alpha"], merged["gamma"], merged["beta"]) < 0:
            problems.append("alpha, gamma and beta must be >= 0")
        if merged["alpha"] + merged["gamma"] / 2 + merged["beta"] >= 1:
            problems.append("alpha + gamma / 2 + beta must be < 1 (covariance stationarity)")
        if merged["nu"] <= 2:
            problems.append("nu must be > 2 (finite variance)")
        return problems

    def fingerprint(self):
        """Identify the path: every knob, defaults included.

        Returns
        -------
        dict
            The generator's full parameterization.
        """
        return {"kind": "synth-gjr-paths", **{k: self.knob(k) for k in self._PARAMS}}

    def data_edge(self):
        """Return the last record's instant.

        Returns
        -------
        int
            Epoch ms of the final day.
        """
        return self.knob("start_ms") + (self.knob("n_days") - 1) * _DAY_MS

    def shock(self, rng):
        """Draw one unit-variance Student-t shock.

        Parameters
        ----------
        rng : random.Random
            The seeded generator.

        Returns
        -------
        float
            A draw with mean 0 and variance 1.
        """
        nu = float(self.knob("nu"))
        chi2 = rng.gammavariate(nu / 2.0, 2.0)
        return rng.gauss(0.0, 1.0) / math.sqrt(chi2 / nu) * math.sqrt((nu - 2.0) / nu)

    def run(self, ctx, inputs):
        """Generate the path.

        Parameters
        ----------
        ctx : NodeContext or None
            Unused.
        inputs : dict
            Unused; a source has no inputs.

        Returns
        -------
        dict
            ``records``: one dict per day, oldest first.
        """
        rng = random.Random(self.knob("seed"))
        omega, alpha, gamma, beta = (self.knob(k) for k in ("omega", "alpha", "gamma", "beta"))
        var = omega / (1.0 - alpha - gamma / 2.0 - beta)
        price, shock_prev, records = float(self.knob("s0")), 0.0, []
        name = self.knob("instrument")
        for day in range(self.knob("n_days")):
            if day >= 2:  # day 1 has no prior shock: it stays at the unconditional variance
                var = omega + (alpha + gamma * (shock_prev < 0)) * shock_prev ** 2 + beta * var
            if day:
                shock_prev = math.sqrt(var) * self.shock(rng)
                price *= math.exp(self.knob("mu") + shock_prev)
            sigma = math.sqrt(var)
            records.append({
                "instrument": name, "contract": f"{name}-{day:06d}", "group": f"{name}:{day}",
                "asof_ms": self.knob("start_ms") + day * _DAY_MS,
                "close": price, "cond_vol": sigma,
            })
        return {"records": records}



#: Every SynthGbmPaths knob's default, named ONCE. Annual units: ``mu`` the
#: drift, ``vol`` the starting and long-run volatility, ``kappa`` the
#: mean-reversion speed of ``ln vol`` and ``vol_of_vol`` its volatility (0, the
#: default, holds ``vol`` constant), ``iv_premium`` the implied vol over the
#: path's own. One step is one calendar day of ``1 / year_days`` years.
GBM_DEFAULTS = {
    "n_days": 252,
    "n_paths": 2,
    "antithetic": True,
    "seed": 0,
    "mu": 0.0,
    "vol": 0.2,
    "kappa": 2.0,
    "vol_of_vol": 0.0,
    "iv_premium": 0.0,
    "year_days": DAYS_PER_YEAR,
    "s0": 100.0,
    "instrument": "SYN",
    "start_ms": 1000 * _DAY_MS,
}

_GBM_FLOATS = ("mu", "vol", "kappa", "vol_of_vol", "iv_premium", "year_days", "s0")


class SynthGbmPaths(Node):
    """Several seeded geometric paths, each day's close with an implied vol (role ``data``).

    Each step is one calendar day of ``dt = 1 / year_days`` years: ``S *=
    exp((mu - sigma^2 / 2) dt + sigma sqrt(dt) z)``, then ``ln sigma`` moves by
    ``kappa (ln vol - ln sigma) dt + vol_of_vol sqrt(dt) w`` with ``z`` and
    ``w`` independent standard normals. With ``antithetic`` the paths come in
    pairs, the second drawing ``-z`` and ``-w``. A record carries the path's
    ``instrument`` (``<instrument>-<path:03d>``), ``path``, ``asof_ms``,
    ``close``, ``vol`` (the ``sigma`` of the step that follows) and ``iv`` =
    ``vol + iv_premium``. Day 0 is ``s0`` at ``vol`` on every path; records
    are day-major, paths in order within a day.

    Parameters
    ----------
    params : dict
        Any of :data:`GBM_DEFAULTS`' keys. ``n_days`` >= 2, ``n_paths`` >= 1
        (even with ``antithetic``), ``vol``, ``kappa``, ``vol_of_vol``,
        ``iv_premium`` >= 0 with ``vol + iv_premium`` > 0 (the implied vol
        prices a chain) and ``vol`` > 0 when ``vol_of_vol`` is, ``s0`` and
        ``year_days`` > 0.

    Examples
    --------
    Four paths, two antithetic pairs, with a moving volatility::

        node = SynthGbmPaths("paths", {"n_days": 60, "n_paths": 4, "seed": 3,
                                       "vol_of_vol": 1.0, "iv_premium": 0.02})
        records = node.run(None, {})["records"]
        # -> [{"instrument": "SYN-000", "path": 0, "asof_ms": ..., "close": 100.0,
        # ->   "vol": 0.2, "iv": 0.22}, ...]
    """

    role = "data"
    outputs = ("records",)
    _PARAMS = tuple(sorted(GBM_DEFAULTS))

    def knob(self, name):
        """Read one knob, falling back to its single named default.

        Parameters
        ----------
        name : str
            A key of :data:`GBM_DEFAULTS`.

        Returns
        -------
        object
            The declared value, or the default.
        """
        return self.params.get(name, GBM_DEFAULTS[name])

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken knob.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        merged = {**GBM_DEFAULTS, **params}
        for name, ge in (("n_days", 2), ("n_paths", 1), ("seed", 0), ("start_ms", 0)):
            check_int_param(problems, name, merged[name], ge=ge)
        if not isinstance(merged["antithetic"], bool):
            problems.append(f"antithetic must be a bool, got {merged['antithetic']!r}")
        elif merged["antithetic"] and number_ok(merged["n_paths"]) and merged["n_paths"] % 2:
            problems.append(f"antithetic paths come in pairs: n_paths must be even, got {merged['n_paths']!r}")
        if not isinstance(merged["instrument"], str) or not merged["instrument"]:
            problems.append(f"instrument must be a non-empty string, got {merged['instrument']!r}")
        bad = [k for k in _GBM_FLOATS if not number_ok(merged[k])]
        if bad:
            return problems + [f"{bad} must be finite numbers"]
        if min(merged[k] for k in ("vol", "kappa", "vol_of_vol", "iv_premium")) < 0:
            problems.append("vol, kappa, vol_of_vol and iv_premium must be >= 0")
        if merged["s0"] <= 0 or merged["year_days"] <= 0:
            problems.append("s0 and year_days must be > 0")
        if merged["vol_of_vol"] > 0 and merged["vol"] <= 0:
            problems.append("a moving log volatility needs vol > 0")
        if merged["vol"] + merged["iv_premium"] <= 0:
            problems.append("vol + iv_premium must be > 0: the implied vol prices a chain")
        return problems

    def fingerprint(self):
        """Identify the paths: every knob, defaults included.

        Returns
        -------
        dict
            The generator's full parameterization.
        """
        return {"kind": "synth-gbm-paths", **{k: self.knob(k) for k in self._PARAMS}}

    def data_edge(self):
        """Return the last record's instant.

        Returns
        -------
        int
            Epoch ms of the final day.
        """
        return self.knob("start_ms") + (self.knob("n_days") - 1) * _DAY_MS

    def shocks(self, rng):
        """Draw the ``(z, w)`` normals of every path, step by step, pairs mirrored.

        Parameters
        ----------
        rng : random.Random
            The seeded generator.

        Returns
        -------
        list of list of tuple
            One list per path of ``n_days - 1`` ``(z, w)`` pairs.
        """
        steps, n_paths = int(self.knob("n_days")) - 1, int(self.knob("n_paths"))
        stride = 2 if self.knob("antithetic") else 1
        out = []
        for _ in range(n_paths // stride):
            drawn = [(rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)) for _ in range(steps)]
            out.append(drawn)
            if stride == 2:
                out.append([(-z, -w) for z, w in drawn])
        return out

    def run(self, ctx, inputs):
        """Generate the paths.

        Parameters
        ----------
        ctx : NodeContext or None
            Unused.
        inputs : dict
            Unused; a source has no inputs.

        Returns
        -------
        dict
            ``records``: one dict per path and day, day-major, oldest first.
        """
        dt = 1.0 / self.knob("year_days")
        root_dt = math.sqrt(dt)
        mu, vol, kappa = self.knob("mu"), float(self.knob("vol")), self.knob("kappa")
        vol_of_vol, premium = self.knob("vol_of_vol"), self.knob("iv_premium")
        anchor = math.log(vol) if vol_of_vol > 0 else None
        name, start = self.knob("instrument"), self.knob("start_ms")
        columns = []
        for p, drawn in enumerate(self.shocks(random.Random(self.knob("seed")))):
            price, sigma, column = float(self.knob("s0")), vol, []
            for day in range(int(self.knob("n_days"))):
                column.append({"instrument": f"{name}-{p:03d}", "path": p,
                               "asof_ms": start + day * _DAY_MS, "close": price,
                               "vol": sigma, "iv": sigma + premium})
                if day < len(drawn):
                    z, w = drawn[day]
                    price *= math.exp((mu - sigma * sigma / 2.0) * dt + sigma * root_dt * z)
                    if anchor is not None:
                        log_sigma = math.log(sigma)
                        sigma = math.exp(log_sigma + kappa * (anchor - log_sigma) * dt
                                         + vol_of_vol * root_dt * w)
            columns.append(column)
        return {"records": [row for day_rows in zip(*columns) for row in day_rows]}


#: The listing grid of :class:`SynthSmileChain`, every knob required.
SMILE_GRID = ("strike_step", "strike_band", "expiry_cycle_days", "max_days_to_expiry")


def _record_day(asof_ms):
    """Return the UTC calendar date of an epoch-ms instant."""
    return datetime.fromtimestamp(asof_ms / 1000.0, tz=timezone.utc).date()


class SynthSmileChain(Node):
    """Bid/ask chain rows from path records with an implied vol (role ``transform``).

    Input ``records`` carry ``instrument``, ``asof_ms``, ``close`` and ``iv``
    (as :class:`SynthGbmPaths` emits them). Expirations are FIXED dates,
    every ``expiry_cycle_days`` after the earliest record's day, so a trade
    opened on one day finds its contract on the next; each day lists those
    ``0 < days <= max_days_to_expiry`` ahead. Strikes are the multiples of
    ``strike_step`` within ``strike_band`` of the close, both rights each.
    A quote is :meth:`VolIndexSmileQuotes.quote` at the level ``100 * iv``,
    forward ``close * exp(rate * T)`` and ``T = days / year_days`` (the
    ledger's own forward and year); the half-spread is its
    ``half_spread_min`` and ``half_spread_frac``. A row has exactly the
    ledger's :data:`~dskit.pipeline.libs.option_ledger.CHAIN_FIELDS` names:
    ``symbol``, ``date`` and ``expiration`` (ISO), ``strike``, ``right``,
    ``bid``, ``ask`` and ``underlying`` (the close).

    Parameters
    ----------
    params : dict
        REQUIRED: every :attr:`VolIndexSmileQuotes.KNOBS` name (its own
        rules) and every :data:`SMILE_GRID` name: ``strike_step`` > 0,
        ``strike_band`` in ``(0, 1)``, ``expiry_cycle_days`` >= 1 and
        ``max_days_to_expiry`` >= ``expiry_cycle_days`` (so every day lists
        an expiration). Optional ``year_days`` (> 0, default
        :data:`~dskit.pipeline.option_exposure.DAYS_PER_YEAR`).

    Examples
    --------
    Weekly expirations two weeks out, a flat smile, a 5-point grid::

        node = SynthSmileChain("chain", {
            "atm_ratio": 1.0, "put_skew_per_z": 0.0, "call_skew_per_z": 0.0,
            "smile_curvature": 0.0, "iv_floor": 0.01, "iv_ceiling": 3.0,
            "half_spread_min": 0.05, "half_spread_frac": 0.01, "rate": 0.0,
            "strike_step": 5.0, "strike_band": 0.1, "expiry_cycle_days": 7,
            "max_days_to_expiry": 14})
        rows = node.run(None, {"records": records})["chain"]
    """

    role = "transform"
    outputs = ("chain",)
    _REQUIRED = (*VolIndexSmileQuotes.KNOBS, *SMILE_GRID)
    _PARAMS = (*_REQUIRED, "year_days")

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken or missing knob.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        missing = [k for k in cls._REQUIRED if k not in params]
        if missing:
            return problems + [f"missing required param(s) {missing}"]
        problems.extend(VolIndexSmileQuotes.problems(*(params[k] for k in VolIndexSmileQuotes.KNOBS)))
        if not price_ok(params["strike_step"]):
            problems.append(f"strike_step must be a positive number, got {params['strike_step']!r}")
        band = params["strike_band"]
        if not number_ok(band) or not 0 < band < 1:
            problems.append(f"strike_band must be in (0, 1), got {band!r}")
        check_int_param(problems, "expiry_cycle_days", params["expiry_cycle_days"], ge=1)
        cycle = params["expiry_cycle_days"]
        floor = int(cycle) if number_ok(cycle) and cycle >= 1 else 1
        check_int_param(problems, "max_days_to_expiry", params["max_days_to_expiry"], ge=floor)
        if "year_days" in params and not price_ok(params["year_days"]):
            problems.append(f"year_days must be a positive number, got {params['year_days']!r}")
        return problems

    def quotes(self):
        """Build the declared quote model.

        Returns
        -------
        VolIndexSmileQuotes
            The smile and half-spread of every row.
        """
        return VolIndexSmileQuotes(*(self.params[k] for k in VolIndexSmileQuotes.KNOBS))

    def strikes(self, close):
        """List the grid strikes within the band of one close.

        Parameters
        ----------
        close : float
            The day's underlying.

        Returns
        -------
        list of float
            Ascending multiples of ``strike_step``.
        """
        step, band = float(self.params["strike_step"]), self.params["strike_band"]
        low = math.ceil(close * (1.0 - band) / step)
        high = math.floor(close * (1.0 + band) / step)
        return [k * step for k in range(low, high + 1)]

    def expirations(self, first, day):
        """List the cycle expirations a day shows.

        Parameters
        ----------
        first : datetime.date
            The earliest record's day: the cycle's anchor.
        day : datetime.date
            The listing day.

        Returns
        -------
        list of datetime.date
            Each expiration ``0 < days <= max_days_to_expiry`` after ``day``.
        """
        cycle, horizon = int(self.params["expiry_cycle_days"]), int(self.params["max_days_to_expiry"])
        elapsed = (day - first).days
        k = elapsed // cycle + 1
        out = []
        while k * cycle - elapsed <= horizon:
            out.append(first + timedelta(days=k * cycle))
            k += 1
        return out

    def run(self, ctx, inputs):
        """Quote every record's listed contracts.

        Parameters
        ----------
        ctx : NodeContext or None
            Unused.
        inputs : dict
            ``records``: path rows with ``instrument``, ``asof_ms``,
            ``close`` and ``iv``.

        Returns
        -------
        dict
            ``chain``: one row per record, expiration, strike and right.

        Raises
        ------
        ValueError
            When a record's ``close`` or ``iv`` is not a positive number.
        """
        records = inputs["records"]
        for r in records:
            if not price_ok(r.get("close")) or not price_ok(r.get("iv")):
                raise ValueError(f"a record needs a positive close and iv, got {r!r}")
        if not records:
            return {"chain": []}
        quotes, rate = self.quotes(), float(self.params["rate"])
        year_days = self.params.get("year_days", DAYS_PER_YEAR)
        days = [_record_day(r["asof_ms"]) for r in records]
        first = min(days)
        rows = []
        for r, day in zip(records, days, strict=True):
            close, level = float(r["close"]), 100.0 * r["iv"]
            listed, strikes = day.isoformat(), None
            for expiry in self.expirations(first, day):
                years = (expiry - day).days / year_days
                forward = close * math.exp(rate * years)
                if strikes is None:     # one grid per close, first built where it always was
                    strikes = self.strikes(close)
                expiration = expiry.isoformat()
                for strike in strikes:
                    for right, (bid, _mid, ask) in zip(
                            RIGHTS, quotes.quote_pair(forward, strike, level, years), strict=True):
                        rows.append({"symbol": r["instrument"], "date": listed, "expiration": expiration,
                                     "strike": strike, "right": right, "bid": bid, "ask": ask,
                                     "underlying": close})
        return {"chain": rows}
