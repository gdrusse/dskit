"""A blocked paired comparison of per-origin terms, its dependence bounds and its certification (ADR-0332).

A comparison of two models scored origin by origin is only as strong as the number
of independent units it rests on. This module carves each period (a calendar quarter,
say) into gapped blocks of sessions, sums one declared column of per-origin
differences within each block, and tests the block sums with the toolkit's cluster
bootstrap-t:

* :class:`QuarterAlignedBlocks` makes the units and their sums. The summed column is
  the required parameter ``term``; no other column is read.
* :class:`DependenceBounds` gives Fisher upper bounds on the two dependences the units
  could carry: lag-one autocorrelation at the gap scale, and the intraclass
  correlation of pairs of units.
* :class:`BlockedComparison` tests one key of a fixed family at ``alpha_family /
  len(keys)``, the p-value and the one-sided bound from one bootstrap call, and refuses
  fewer than :data:`~dskit.pipeline.mean_interval.MIN_INDEPENDENT_UNITS` units.
* :class:`BlockedCertification` measures the type-I rate and one-sided coverage of
  that test on synthetic block sums with first-order dependence and a period shock,
  against a pass limit computed in code.

``python -m dskit.pipeline.blocked_comparison certify CONFIG --out FILE`` runs a
certification grid and writes one JSON.

Import cost: stdlib only.
"""

import argparse
import json
import math
import random
import sys
from fractions import Fraction
from statistics import NormalDist

from dskit.pipeline import stats
from dskit.pipeline.mean_interval import MIN_INDEPENDENT_UNITS

__all__ = [
    "BlockedCertification",
    "BlockedComparison",
    "DependenceBounds",
    "QuarterAlignedBlocks",
]

_NORMAL = NormalDist()


def _checked_params(owner, params, allowed):
    """Refuse a param outside ``allowed`` or a missing one, naming ``owner``."""
    unknown, missing = sorted(set(params) - set(allowed)), sorted(set(allowed) - set(params))
    if unknown or missing:
        raise ValueError(f"{owner}: unknown params {unknown}; missing params {missing}")
    return params


def _int_at_least(owner, name, value, low):
    """Refuse ``value`` unless it is an int (not a bool) of at least ``low``."""
    if type(value) is not int or value < low:
        raise ValueError(f"{owner}: {name} must be an integer >= {low}, got {value!r}")
    return value


def _probability(owner, name, value):
    """Refuse ``value`` unless it is a finite number strictly between 0 and 1."""
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not 0 < value < 1):
        raise ValueError(f"{owner}: {name} must lie in (0, 1), got {value!r}")
    return float(value)


class QuarterAlignedBlocks:
    """Gapped blocks of sessions inside each period, and the per-unit sums of one term.

    Each period's sessions, in order, give up to ``blocks_per_period`` blocks of
    ``block_sessions`` sessions, consecutive blocks ``gap_sessions`` apart; a block
    that would run past the period's last session is not made. Sessions in a gap or
    past the last block belong to no unit, so their rows are dropped from every sum.

    Parameters
    ----------
    block_sessions : int
        Sessions per block, at least 1.
    gap_sessions : int
        Sessions skipped between consecutive blocks of a period, at least 0.
    blocks_per_period : int
        The most blocks one period gives, at least 1.
    term : str
        The column of the per-origin rows that :meth:`unit_sums` adds up. Required:
        a procedure names its primary term, the code never picks one.

    Examples
    --------
    One 63-session quarter, blocks of 20 sessions 10 apart::

        blocks = QuarterAlignedBlocks(block_sessions=20, gap_sessions=10,
                                      blocks_per_period=2, term="full")
        blocks.plan({"2020Q1": list(range(1, 64))})
        # {"2020Q1/1": (1, ..., 20), "2020Q1/2": (31, ..., 50)}
    """

    _PARAMS = ("block_sessions", "gap_sessions", "blocks_per_period", "term")
    #: The column of a per-origin row that names its origin session; the DskitChain
    #: ``copula_terms`` task writes its terms rows with this column (ADR-0331 amendment 1).
    ORIGIN_FIELD = "origin"

    def __init__(self, **params):
        owner = type(self).__name__
        _checked_params(owner, params, self._PARAMS)
        self.block = _int_at_least(owner, "block_sessions", params["block_sessions"], 1)
        self.gap = _int_at_least(owner, "gap_sessions", params["gap_sessions"], 0)
        self.per_period = _int_at_least(owner, "blocks_per_period", params["blocks_per_period"], 1)
        if not isinstance(params["term"], str) or not params["term"]:
            raise ValueError(f"{owner}: term must be a nonempty column name")
        self.term = params["term"]

    def plan(self, sessions_by_period):
        """Return the units of the periods, in period order.

        Parameters
        ----------
        sessions_by_period : mapping of str to sequence
            Each period's sessions in increasing order. A session in two periods refuses.

        Returns
        -------
        dict of str to tuple
            ``"<period>/<block number>"`` to the block's sessions, periods sorted.
        """
        units, seen = {}, set()
        for period in sorted(sessions_by_period):
            sessions = list(sessions_by_period[period])
            if seen & set(sessions) or len(set(sessions)) != len(sessions):
                raise ValueError(f"period {period!r} holds a session listed twice or in more "
                                 "than one period")
            seen.update(sessions)
            for number in range(self.per_period):
                start = number * (self.block + self.gap)
                block = sessions[start:start + self.block]
                if len(block) < self.block:
                    break
                units[f"{period}/{number + 1}"] = tuple(block)
        return units

    def unit_sums(self, terms, units):
        """Return each unit's sum of the ``term`` column of its origins' rows.

        Parameters
        ----------
        terms : iterable of mapping
            Per-origin rows (one per origin), each with :attr:`ORIGIN_FIELD` and the
            ``term`` column, a finite number; no other column is read.
        units : mapping of str to sequence
            Unit name to its sessions, as :meth:`plan` returns.

        Returns
        -------
        dict of str to float
            Unit name to its sum, added in session order, in ``units`` order. A unit
            with no row refuses.
        """
        values = {}
        for row in terms:
            for column in (self.ORIGIN_FIELD, self.term):
                if column not in row:
                    raise ValueError(f"a per-origin row has no {column!r} column: {sorted(row)}")
            origin, value = row[self.ORIGIN_FIELD], row[self.term]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value)):
                raise ValueError(f"origin {origin!r}: {self.term!r} must be a finite number, "
                                 f"got {value!r}")
            if origin in values:
                raise ValueError(f"origin {origin!r} has a row twice")
            values[origin] = float(value)
        sums = {}
        for name, sessions in units.items():
            present = [values[s] for s in sessions if s in values]
            if not present:
                raise ValueError(f"unit {name!r} has no row of {self.term!r}")
            sums[name] = math.fsum(present)
        return sums


class DependenceBounds:
    """One-sided Fisher upper bounds on the dependence of a comparison's units.

    Both bounds are ``tanh(atanh(r) + z_conf / s)`` with ``z_conf`` the ``conf``
    normal quantile: for a lag-one autocorrelation of ``m`` values ``s = sqrt(m -
    3)``; for the intraclass correlation of ``k`` pairs ``s = sqrt(k - 3/2)``
    (Fisher's variance of the pairwise intraclass z). An estimate of +1 bounds at 1.
    """

    @staticmethod
    def _upper(estimate, scale, conf):
        """Return the Fisher upper bound of ``estimate`` at ``conf`` with z-scale ``scale``."""
        _probability(DependenceBounds.__name__, "conf", conf)
        if estimate >= 1.0:
            return 1.0
        if estimate <= -1.0:
            return -1.0
        return math.tanh(math.atanh(estimate) + _NORMAL.inv_cdf(conf) / scale)

    def lag_gap_upper(self, series, gap, conf):
        """Return the lag-one autocorrelation of ``series`` taken every ``gap`` values, and its bound.

        The kept values are ``series[0], series[gap], ...``: ``floor(n / gap)`` of them,
        so a short tail past the last full gap is not used. At least 4 are needed.

        Returns
        -------
        dict
            ``estimate``, ``values`` (how many were kept) and ``upper``.
        """
        _int_at_least(type(self).__name__, "gap", gap, 1)
        m = len(series) // gap
        if m < 4:
            raise ValueError(f"lag_gap_upper needs at least 4 thinned values, got {m}")
        kept = [float(series[i * gap]) for i in range(m)]
        mean = math.fsum(kept) / m
        centred = [v - mean for v in kept]
        spread = math.fsum(c * c for c in centred)
        if spread == 0.0:
            raise ValueError("lag_gap_upper: the thinned values have no variance")
        estimate = math.fsum(a * b for a, b in zip(centred, centred[1:])) / spread
        return {"estimate": estimate, "values": m,
                "upper": self._upper(estimate, math.sqrt(m - 3), conf)}

    def intraclass_upper(self, pairs, conf):
        """Return the pairwise intraclass correlation of ``pairs`` and its bound.

        The estimate is the double-entry one: with ``m`` the mean of all values,
        ``sum((a - m)(b - m)) / (sum((a - m)^2 + (b - m)^2) / 2)``. At least 2 pairs.

        Returns
        -------
        dict
            ``estimate``, ``pairs`` and ``upper``.
        """
        pairs = [(float(a), float(b)) for a, b in pairs]
        k = len(pairs)
        if k < 2:
            raise ValueError(f"intraclass_upper needs at least 2 pairs, got {k}")
        mean = math.fsum(a + b for a, b in pairs) / (2 * k)
        cross = math.fsum((a - mean) * (b - mean) for a, b in pairs)
        spread = math.fsum((a - mean) ** 2 + (b - mean) ** 2 for a, b in pairs) / 2
        if spread == 0.0:
            raise ValueError("intraclass_upper: the pairs have no variance")
        estimate = cross / spread
        return {"estimate": estimate, "pairs": k,
                "upper": self._upper(estimate, math.sqrt(k - 1.5), conf)}


class BlockedComparison:
    """One key of a fixed family, tested on unit sums by the cluster bootstrap-t.

    Each key is tested at ``level = alpha_family / len(keys)``. One call of
    :func:`~dskit.pipeline.stats.cluster_bootstrap_t`, with each unit a cluster of
    its one sum and ``alpha = 2 level``, gives both the p-value and the lower end of
    its two-sided ``1 - 2 level`` interval, which is the one-sided ``1 - level``
    bound. The bootstrap must resolve the level: ``n_boot + 1 >=
    resolution_factor x len(keys) / alpha_family``.

    Parameters
    ----------
    n_boot, seed : int
        Bootstrap replicates and base seed; the key is the bootstrap label.
    alpha_family : float
        The family's error level, in (0, 1).
    keys : list of str
        The family's keys, unique and nonempty.
    resolution_factor : int
        How many bootstrap steps the per-key level must span, at least 1.
    """

    _PARAMS = ("n_boot", "seed", "alpha_family", "keys", "resolution_factor")

    def __init__(self, **params):
        owner = type(self).__name__
        _checked_params(owner, params, self._PARAMS)
        self.n_boot = _int_at_least(owner, "n_boot", params["n_boot"], 1)
        if type(params["seed"]) is not int:
            raise ValueError(f"{owner}: seed must be an integer")
        self.seed = params["seed"]
        self.alpha_family = _probability(owner, "alpha_family", params["alpha_family"])
        keys = params["keys"]
        if (not isinstance(keys, (list, tuple)) or not keys or len(set(keys)) != len(keys)
                or any(not isinstance(k, str) or not k for k in keys)):
            raise ValueError(f"{owner}: keys must be a nonempty list of unique strings")
        self.keys = tuple(keys)
        self.resolution_factor = _int_at_least(owner, "resolution_factor",
                                               params["resolution_factor"], 1)
        self.level = self.alpha_family / len(self.keys)
        problems = self.resolution_problems()
        if problems:
            raise ValueError(f"{owner}: " + "; ".join(problems))

    def resolution_problems(self):
        """Return why ``n_boot`` cannot resolve the per-key level (empty when it can)."""
        required = math.ceil(Fraction(self.resolution_factor) * len(self.keys)
                             / Fraction(repr(self.alpha_family)))
        if self.n_boot + 1 < required:
            return [f"n_boot + 1 must be at least {required} for {len(self.keys)} keys at "
                    f"alpha_family {self.alpha_family}, got n_boot {self.n_boot}"]
        return []

    def test(self, unit_sums, key):
        """Return the test of one key on ``unit_sums`` (unit name to its sum).

        Returns
        -------
        dict
            ``key``, ``level``, ``n_units``, ``mean``, ``p_value``, ``bound`` (the
            one-sided lower bound, or None when the bootstrap cannot claim it) and
            ``rejects`` (``p_value <= level``).
        """
        if key not in self.keys:
            raise ValueError(f"{key!r} is not a declared key of {self.keys}")
        if len(unit_sums) < MIN_INDEPENDENT_UNITS:
            raise ValueError(f"{len(unit_sums)} units: fewer than {MIN_INDEPENDENT_UNITS} "
                             "independent units cannot carry a test")
        clusters = {}
        for name, value in unit_sums.items():
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value)):
                raise ValueError(f"unit {name!r}: the sum must be a finite number, got {value!r}")
            clusters[name] = [float(value)]
        result = stats.cluster_bootstrap_t(clusters, n_boot=self.n_boot, seed=self.seed,
                                           label=key, alpha=2 * self.level)
        return {"key": key, "level": self.level, "n_units": result["n_clusters"],
                "mean": result["mean"], "p_value": result["p_value"],
                "bound": result["ci_low"], "rejects": result["p_value"] <= self.level}


class BlockedCertification:
    """The type-I rate and one-sided coverage of the blocked test on synthetic unit sums.

    A scenario is ``(phi, rho, units)``. Its unit sums are ``effect + sqrt(rho) q +
    sqrt(1 - rho) e``: ``q`` one standard normal shock per period of
    ``blocks_per_period`` consecutive units, ``e`` a stationary AR(1) of unit
    variance with lag-one correlation ``phi`` between consecutive units. Taking
    ``phi`` as the correlation of consecutive unit SUMS is conservative for a
    per-origin series with that lag-one correlation at the gap scale, whose block
    sums correlate less. Other dependence shapes are not certified.

    Each replicate is tested as :class:`BlockedComparison` tests one key: one
    bootstrap-t call at ``alpha = 2 level``. A replicate rejects when ``p <= level``
    and misses when its lower bound is above the true effect. A scenario passes when
    both counts are within :meth:`rejection_limit`.

    Parameters
    ----------
    replicates, n_boot, seed : int
        Synthetic replicates per scenario, bootstrap replicates, base seed.
    level : float
        The per-key level tested, in (0, 1).
    conf : float
        The confidence of the pass limit, in (0, 1).
    blocks_per_period : int
        Units per period (the shock's reach), at least 1.
    """

    _PARAMS = ("replicates", "n_boot", "seed", "level", "conf", "blocks_per_period")
    #: The keys of a certification grid; each holds a nonempty list.
    GRID_KEYS = ("phi", "rho", "units")

    def __init__(self, **params):
        owner = type(self).__name__
        _checked_params(owner, params, self._PARAMS)
        self.replicates = _int_at_least(owner, "replicates", params["replicates"], 1)
        self.n_boot = _int_at_least(owner, "n_boot", params["n_boot"], 1)
        if type(params["seed"]) is not int:
            raise ValueError(f"{owner}: seed must be an integer")
        self.seed = params["seed"]
        self.level = _probability(owner, "level", params["level"])
        self.conf = _probability(owner, "conf", params["conf"])
        self.per_period = _int_at_least(owner, "blocks_per_period", params["blocks_per_period"], 1)

    @staticmethod
    def rejection_limit(replicates, level, conf):
        """Return ``floor(n p + z sqrt(n p (1 - p)))``, ``z`` the ``conf`` normal quantile."""
        mean = replicates * level
        return math.floor(mean + _NORMAL.inv_cdf(conf) * math.sqrt(mean * (1 - level)))

    @classmethod
    def within_limit(cls, count, replicates, level, conf):
        """Say whether ``count`` failures of ``replicates`` pass at ``level`` and ``conf``."""
        return count <= cls.rejection_limit(replicates, level, conf)

    def _sums(self, rng, phi, rho, units, effect):
        """Return one replicate's synthetic unit sums."""
        if units % self.per_period:
            raise ValueError(f"{units} units do not fill whole periods of {self.per_period}")
        shocks = [rng.gauss(0.0, 1.0) for _ in range(units // self.per_period)]
        noise, previous = [], rng.gauss(0.0, 1.0)
        for _ in range(units):
            noise.append(previous)
            previous = phi * previous + math.sqrt(1 - phi * phi) * rng.gauss(0.0, 1.0)
        return [effect + math.sqrt(rho) * shocks[i // self.per_period]
                + math.sqrt(1 - rho) * noise[i] for i in range(units)]

    def _counts(self, phi, rho, units, effect):
        """Return the (rejections, misses) of one scenario over every replicate."""
        if not -1 < phi < 1 or not 0 <= rho < 1:
            raise ValueError(f"phi must lie in (-1, 1) and rho in [0, 1), got {phi}, {rho}")
        tag = f"{phi}/{rho}/{units}/{effect}"
        rng, rejections, misses = random.Random(f"{self.seed}:{tag}"), 0, 0
        for replicate in range(self.replicates):
            sums = self._sums(rng, phi, rho, units, effect)
            result = stats.cluster_bootstrap_t(
                {f"{i:06d}": [value] for i, value in enumerate(sums)}, n_boot=self.n_boot,
                seed=self.seed, label=f"{tag}/{replicate}", alpha=2 * self.level)
            rejections += result["p_value"] <= self.level
            misses += result["ci_low"] is not None and result["ci_low"] > effect
        return rejections, misses

    def type_one(self, phi, rho, units):
        """Return how many null replicates (effect 0) of a scenario reject."""
        return self._counts(phi, rho, units, 0.0)[0]

    def coverage(self, phi, rho, units):
        """Return the share of null replicates whose one-sided bound covers 0."""
        return 1 - self._counts(phi, rho, units, 0.0)[1] / self.replicates

    def power(self, effect, phi, rho, units):
        """Return the share of replicates with true mean ``effect`` that reject."""
        return self._counts(phi, rho, units, float(effect))[0] / self.replicates

    def scenario(self, phi, rho, units):
        """Return one certification row of a null scenario."""
        rejections, misses = self._counts(phi, rho, units, 0.0)
        passes = all(self.within_limit(count, self.replicates, self.level, self.conf)
                     for count in (rejections, misses))
        return {"phi": phi, "rho": rho, "units": units, "replicates": self.replicates,
                "rejections": rejections, "misses": misses,
                "coverage": 1 - misses / self.replicates, "passes": passes}

    @staticmethod
    def certified(rows):
        """Return the largest ``phi_cert`` and ``rho_cert`` whose whole rectangle passes.

        ``phi_cert`` is the largest phi with every row at or below it and at the
        smallest rho passing; ``rho_cert`` is then the largest rho with every row at
        or below both passing. A row passes for every units value or the cell fails.
        None when the smallest cell fails.
        """
        phis, rhos = sorted({r["phi"] for r in rows}), sorted({r["rho"] for r in rows})

        def cell(phi, rho):
            return all(r["passes"] for r in rows if r["phi"] == phi and r["rho"] == rho)

        phi_cert = None
        for phi in phis:
            if not cell(phi, rhos[0]):
                break
            phi_cert = phi
        if phi_cert is None:
            return {"phi_cert": None, "rho_cert": None}
        rho_cert = None
        for rho in rhos:
            if not all(cell(phi, rho) for phi in phis if phi <= phi_cert):
                break
            rho_cert = rho
        return {"phi_cert": phi_cert, "rho_cert": rho_cert}

    def certify(self, grid):
        """Return ``limit``, ``rows`` (one per phi x rho x units, in grid order) and the certified values."""
        if not isinstance(grid, dict) or set(grid) != set(self.GRID_KEYS) or any(
                not isinstance(grid[k], list) or not grid[k] for k in self.GRID_KEYS):
            raise ValueError(f"grid needs exactly {self.GRID_KEYS}, each a nonempty list")
        rows = [self.scenario(phi, rho, units)
                for phi in grid["phi"] for rho in grid["rho"] for units in grid["units"]]
        return {"limit": self.rejection_limit(self.replicates, self.level, self.conf),
                "rows": rows, **self.certified(rows)}


def _main(argv=None):
    """Run a certification grid from a JSON config and write one JSON."""
    parser = argparse.ArgumentParser(description="Certify the blocked comparison on synthetic sums.")
    parser.add_argument("verb", choices=("certify",))
    parser.add_argument("config", metavar="CONFIG")
    parser.add_argument("--out", required=True, metavar="FILE")
    args = parser.parse_args(argv)
    try:
        with open(args.config) as handle:
            config = json.load(handle)
        config.pop("notes", None)
        grid = config.pop("grid", None)
        result = BlockedCertification(**config).certify(grid)
        with open(args.out, "w") as handle:
            json.dump(result, handle, indent=1, sort_keys=True, allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"Could not {args.verb} {args.config}\n{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
