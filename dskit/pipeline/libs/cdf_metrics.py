"""One configurable metric and uncertainty layer for grid CDF forecasts (ADR-0335 Decision 2).

A grid CDF forecast is a row of probabilities at declared knots, closed by a finite tail on each side: zero
at ``knots[0] - tail`` and one at ``knots[-1] + tail``, linear in between. Every curve a caller scores here
(a candidate, its raw pre-publication form, and every reference) is on that ONE grid with that ONE closure,
so a score difference is a difference of forecasts, never of representations (R9).

The module owns ASSEMBLY, not arithmetic that already has an owner. The A0002 threshold-weighted grid score
is :meth:`GridCDFMethod.grid_score_rows`; the left generalized inverse is
:meth:`GridCDFMethod.left_quantile`; moments, CDF values and the exact segment integral are
:class:`GridCurve`'s; listed-threshold Brier and wing scores are :class:`DecisionRegionScores`'; the PIT
histogram and Berkowitz's test are :mod:`dskit.pipeline.distribution_scores`'; the calibration slope and the
cross-sectional rank correlations are :mod:`dskit.pipeline.ordering`'s; the Student-t critical value and the
percentile convention are :mod:`dskit.pipeline.stats`'. What is new is how they are paired, aggregated and
given uncertainty.

Uncertainty comes in two forms beside every value. The cluster interval is two-way (expiry and symbol) with
the intersection subtracted and a finite-cluster factor per term, Student-t on ``min(G) - 1`` degrees of
freedom; a scalar that is a smooth function of row means (a mean, a difference, a ratio, a gain) is
linearized by the delta method, so a gain's numerator and denominator move jointly, while a rank aggregate or
diagnostic statistic takes a delete-one-cluster jackknife per dimension and the intersection, recomputing the
estimator after each deletion. The bootstrap resamples whole quote-calendar months with replacement,
recomputing the estimator in each draw from row-level sums, so unequal months weigh by their rows and every
curve is resampled on the same draws (pairing). Either is ``unavailable`` with its reason, never zero.

Gates, eligibility, rosters, selection and leaderboards are a later layer: :class:`GridCDFMetrics` exposes
its metric families as objects (:meth:`GridCDFMetrics.families`) so that layer composes or subclasses rather
than rewrites.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod

from dskit.pipeline.node import reject_unknown_params
from dskit.pipeline.records import number_ok

__all__ = ["GridCDFMetrics", "GridCDFMetricsResult"]


def _is_name(value):
    """Whether ``value`` is a non-empty string."""
    return isinstance(value, str) and bool(value)


def _label(value):
    """Format a level or threshold the way the column and metric names carry it."""
    return format(float(value), "g")


# ------------------------------------------------------------------------------------------- statistic forms


class _Form(ABC):
    """A scalar that is a smooth function of a vector of row means: its value and its gradient."""

    arity = 1

    @abstractmethod
    def value(self, means):
        """Return the statistic of ``(..., arity)`` means."""

    @abstractmethod
    def gradient(self, means):
        """Return the ``(arity,)`` gradient at the point estimate."""


class _MeanForm(_Form):
    """The mean itself."""

    def value(self, means):
        return means[..., 0]

    def gradient(self, means):
        import numpy as np
        return np.array([1.0])


class _DifferenceForm(_Form):
    """Mean of the first column minus mean of the second (a paired difference)."""

    arity = 2

    def value(self, means):
        return means[..., 0] - means[..., 1]

    def gradient(self, means):
        import numpy as np
        return np.array([1.0, -1.0])


class _RatioForm(_Form):
    """Mean of the first column over mean of the second (equal to the ratio of sums on paired rows)."""

    arity = 2

    def value(self, means):
        import numpy as np
        with np.errstate(divide="ignore", invalid="ignore"):
            return means[..., 0] / means[..., 1]

    def gradient(self, means):
        import numpy as np
        a, b = means
        return np.array([1.0 / b, -a / (b * b)])


class _GainForm(_RatioForm):
    """``100 (1 - sum candidate / sum reference)``, in percent; its standard error is in percentage points."""

    def value(self, means):
        return 100.0 * (1.0 - super().value(means))

    def gradient(self, means):
        return -100.0 * super().gradient(means)


# ------------------------------------------------------------------------------------------- scopes


class _Scope:
    """The rows one block of metrics is computed on (all scored rows, or one declared stratum)."""

    def __init__(self, state, rows, stratum, value):
        import numpy as np

        self.state, self.rows, self.stratum, self.value = state, np.asarray(rows, dtype=int), stratum, value
        self._draws = None

    def codes(self, rows=None):
        """Return the ``(expiry, symbol, intersection, month)`` integer codes of ``rows`` (default: the scope)."""
        import numpy as np

        rows = self.rows if rows is None else rows
        out = []
        for name in ("expiry", "symbol", "pair", "month"):
            _, codes = np.unique(self.state.codes[name][rows], return_inverse=True)
            out.append(codes.reshape(-1))
        return out

    def counts(self, rows=None):
        """Return the scope's row, cluster and month counts as table fields."""
        e, s, p, m = self.codes(rows)
        n = len(self.rows if rows is None else rows)
        size = lambda codes: int(codes.max() + 1) if len(codes) else 0  # noqa: E731
        return {"n_rows": n, "n_clusters_expiry": size(e), "n_clusters_symbol": size(s),
                "n_clusters_intersection": size(p), "n_months": size(m)}

    def draws(self):
        """Return the ``(replicates, months)`` whole-month multiplicities, drawn once per scope (paired)."""
        import numpy as np

        if self._draws is None:
            spec = self.state.config["bootstrap"]
            months = self.codes()[3]
            count = int(months.max() + 1) if len(months) else 0
            rng = np.random.default_rng(spec["seed"])
            pick = rng.integers(0, max(count, 1), size=(spec["replicates"], count))
            weights = np.zeros((spec["replicates"], count))
            np.add.at(weights, (np.repeat(np.arange(spec["replicates"]), count), pick.reshape(-1)), 1.0)
            self._draws = (months, count, weights)
        return self._draws


# ------------------------------------------------------------------------------------------- uncertainty


class _Interval:
    """One interval's fields: method, status, reason, and the numbers when available."""

    @staticmethod
    def unavailable(method, reason, **extra):
        """Return an unavailable interval with its reason."""
        return {"method": method, "status": "unavailable", "reason": reason, "se": None, "low": None,
                "high": None, "df": None, **extra}

    @staticmethod
    def student(method, value, variance, df, level, **extra):
        """Return a Student-t interval of ``value`` with ``variance`` on ``df`` degrees, or why not."""
        from dskit.pipeline.stats import student_t_critical

        if not (math.isfinite(variance) and variance > 0.0):
            return _Interval.unavailable(method, "nonpositive (or non-finite) combined variance", **extra)
        if df < 1:
            return _Interval.unavailable(method, "fewer than two clusters in a dimension", **extra)
        se = math.sqrt(variance)
        crit = student_t_critical(level, df)
        return {"method": method, "status": "ok", "reason": None, "se": se, "low": value - crit * se,
                "high": value + crit * se, "df": df, **extra}


class _TwoWayCluster:
    """Cameron-Gelbach-Miller two-way cluster covariance: ``V_expiry + V_symbol - V_intersection``.

    Each term carries the finite-cluster factor ``G/(G-1) (n-1)/(n-k)`` (``k`` regressors; one for a mean,
    where it reduces to ``G/(G-1)``).
    """

    METHOD = "two-way cluster (expiry, symbol) minus intersection; G/(G-1)(n-1)/(n-k); Student-t(min(G)-1)"

    @staticmethod
    def meat(scores, codes, k):
        """Return the cluster-summed outer product of ``scores`` with its finite-cluster factor, and ``G``."""
        import numpy as np

        groups = int(codes.max() + 1) if len(codes) else 0
        if groups < 2:
            return None, groups
        sums = np.stack([np.bincount(codes, weights=scores[:, j], minlength=groups)
                         for j in range(scores.shape[1])], axis=1)
        n = len(codes)
        factor = groups / (groups - 1) * ((n - 1) / (n - k) if n > k else math.inf)
        return factor * sums.T @ sums, groups

    @classmethod
    def covariance(cls, scores, scope, rows, k):
        """Return ``(covariance, df, reason)`` of the summed ``scores`` over the scope's two cluster keys."""
        expiry, symbol, pair, _ = scope.codes(rows)
        va, ga = cls.meat(scores, expiry, k)
        vb, gb = cls.meat(scores, symbol, k)
        if va is None or vb is None:
            which = "expiry" if va is None else "symbol"
            return None, None, f"fewer than two {which} clusters"
        vab, _ = cls.meat(scores, pair, k)
        vab = 0.0 if vab is None else vab
        return va + vb - vab, min(ga, gb) - 1, None

    @classmethod
    def of_means(cls, form, columns, scope, rows, level):
        """Return the delta-method two-way interval of ``form`` over the row means of ``columns``."""
        import numpy as np

        u = np.column_stack(columns)
        means = u.mean(axis=0)
        cov, df, reason = cls.covariance(u - means, scope, rows, 1)
        if cov is None:
            return _Interval.unavailable(cls.METHOD + "; delta method", reason)
        from dskit.pipeline.stats import NO_VARIANCE_RTOL

        grad = form.gradient(means)
        variance = float(grad @ cov @ grad) / len(u) ** 2
        # Identical columns cancel only to float noise; that residue is no variance, not a tiny one.
        if variance <= NO_VARIANCE_RTOL * float(np.abs(grad) @ np.abs(cov) @ np.abs(grad)) / len(u) ** 2:
            variance = 0.0
        return _Interval.student(cls.METHOD + "; delta method", float(form.value(means)), variance, df, level)


class _Jackknife:
    """Delete-one-cluster jackknife per dimension and the intersection, combined ``J_e + J_s - J_es``."""

    METHOD = ("delete-one-cluster jackknife (expiry, symbol, intersection); J=(G-1)/G sum (t_g - mean)^2; "
              "J_e + J_s - J_es; Student-t(min(G)-1)")

    @classmethod
    def interval(cls, estimator, scope, level):
        """Return the jackknife interval of a :class:`_DeletionEstimator` over the scope's clusters."""
        import numpy as np
        from dskit.pipeline.stats import NO_VARIANCE_RTOL

        value = estimator.value()
        if not math.isfinite(value):
            return _Interval.unavailable(cls.METHOD, "estimate undefined")
        parts, groups = [], []
        for name, codes in zip(("expiry", "symbol", "intersection"), scope.codes()[:3]):
            g = int(codes.max() + 1) if len(codes) else 0
            if name != "intersection" and g < 2:
                return _Interval.unavailable(cls.METHOD, f"fewer than two {name} clusters")
            order = np.argsort(codes, kind="stable")
            bounds = np.searchsorted(codes[order], np.arange(g + 1))
            deleted = np.asarray(estimator.deletions(
                [scope.rows[order[bounds[j]:bounds[j + 1]]] for j in range(g)]), dtype=float)
            if not np.isfinite(deleted).all():
                return _Interval.unavailable(cls.METHOD, f"undefined estimate after deleting one {name} cluster")
            parts.append((g - 1) / g * float(((deleted - deleted.mean()) ** 2).sum()) if g > 1 else 0.0)
            groups.append(g)
        variance = parts[0] + parts[1] - parts[2]
        if variance <= NO_VARIANCE_RTOL * sum(parts):
            variance = 0.0
        return _Interval.student(cls.METHOD, value, variance, min(groups[:2]) - 1, level)


class _MonthBootstrap:
    """Whole quote-calendar-month resampling with replacement; the estimator is recomputed in every draw."""

    METHOD = "quote-month block bootstrap, whole months with replacement; percentile endpoints"

    @classmethod
    def interval(cls, values, scope):
        """Return the percentile interval of per-draw ``values`` (a ``(replicates,)`` array), or why not."""
        import numpy as np
        from dskit.pipeline.stats import sample_quantile

        spec = scope.state.config["bootstrap"]
        replicates = spec["replicates"]
        _, months, _ = scope.draws()
        if months < 2:
            return cls.unavailable(f"fewer than two quote months ({months})")
        finite = values[np.isfinite(values)].tolist()
        base = {"method": cls.METHOD, "finite": len(finite), "replicates": replicates}
        if len(finite) < spec["min_finite_share"] * replicates:
            return {**base, "status": "unavailable", "low": None, "high": None,
                    "reason": f"only {len(finite)} of {replicates} draws finite"}
        tail = (1.0 - spec["level"]) / 2.0
        return {**base, "status": "ok", "reason": None, "low": sample_quantile(finite, tail),
                "high": sample_quantile(finite, 1.0 - tail)}

    @classmethod
    def unavailable(cls, reason):
        """Return an unavailable bootstrap interval with its reason."""
        return {"method": cls.METHOD, "status": "unavailable", "reason": reason, "low": None, "high": None,
                "finite": 0, "replicates": None}

    @classmethod
    def of_means(cls, form, columns, scope, rows):
        """Return the bootstrap interval of ``form`` over row means, recomputed from month sums per draw."""
        import numpy as np

        months_all, count, weights = scope.draws()
        position = np.searchsorted(scope.rows, rows)
        months = months_all[position]
        u = np.column_stack(columns)
        sums = np.stack([np.bincount(months, weights=u[:, j], minlength=count) for j in range(u.shape[1])], 1)
        sizes = np.bincount(months, minlength=count).astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            means = (weights @ sums) / (weights @ sizes)[:, None]
        return cls.interval(np.asarray(form.value(means), dtype=float), scope)


# ------------------------------------------------------------------------------------------- entries


class _Entry:
    """Build one table row: value, both intervals, counts, units and method."""

    @staticmethod
    def make(scope, metric, curve, reference, value, units, cluster, boot, counts, details=None,
             component=None, se_units=None, reason=None):
        """Return the table row as a dict."""
        finite = value is not None and math.isfinite(value)
        return {"metric": metric, "curve": curve, "reference": reference, "component": component,
                "stratum": scope.stratum, "stratum_value": scope.value,
                "value": float(value) if finite else None, "units": units,
                "status": "ok" if finite else "unavailable",
                "reason": None if finite else (reason or "estimate undefined"),
                "cluster_method": cluster["method"], "cluster_status": cluster["status"],
                "cluster_reason": cluster["reason"], "cluster_se": cluster["se"],
                "cluster_low": cluster["low"], "cluster_high": cluster["high"], "cluster_df": cluster["df"],
                "se_units": se_units or units,
                "boot_method": boot["method"], "boot_status": boot["status"], "boot_reason": boot["reason"],
                "boot_low": boot["low"], "boot_high": boot["high"], "boot_finite": boot["finite"],
                "boot_replicates": boot["replicates"], **counts, "details": details or {}}

    @classmethod
    def linear(cls, scope, metric, curve, reference, form, columns, units, details=None, component=None,
               se_units=None):
        """Return the row of a smooth function of row means over the scope rows where every column is finite."""
        import numpy as np

        cols = [np.asarray(c, dtype=float)[scope.rows] for c in columns]
        keep = np.logical_and.reduce([np.isfinite(c) for c in cols])
        rows = scope.rows[keep]
        cols = [c[keep] for c in cols]
        counts = scope.counts(rows)
        if not len(rows):
            none = _Interval.unavailable(_TwoWayCluster.METHOD, "no rows")
            return cls.make(scope, metric, curve, reference, None, units, none,
                            _MonthBootstrap.unavailable("no rows"), counts, details, component, se_units,
                            reason="no rows")
        value = float(form.value(np.array([c.mean() for c in cols])))
        cluster = _TwoWayCluster.of_means(form, cols, scope, rows, scope.state.config["level"])
        boot = _MonthBootstrap.of_means(form, cols, scope, rows)
        return cls.make(scope, metric, curve, reference, value, units, cluster, boot, counts, details,
                        component, se_units)


# ------------------------------------------------------------------------------------------- estimators

#: Most rows handed to one ``cross_section_by_stamp`` call when deletions are batched (bounds list memory).
_CROSS_SECTION_BATCH = 200_000


class _DeletionEstimator(ABC):
    """A nonlinear statistic the jackknife recomputes after deleting rows."""

    @abstractmethod
    def value(self):
        """Return the full-scope estimate (NaN when undefined)."""

    @abstractmethod
    def delete(self, rows):
        """Return the estimate recomputed without ``rows`` (state row indices)."""

    def deletions(self, groups):
        """Return the estimate after each deletion in ``groups``; a member may batch them."""
        return [self.delete(rows) for rows in groups]


class _CrossSectionEstimator(_DeletionEstimator):
    """R1: Spearman of ``v`` with ``y^2`` per (quote date, horizon), averaged within date, then over dates."""

    def __init__(self, state, scope, v, control):
        import numpy as np
        from dskit.pipeline.ordering import USABLE_NAMES

        self.min_names = USABLE_NAMES
        rows = scope.rows
        self.rows = rows
        self.y2, self.v = state.y2[rows], v[rows]
        self.control = None if control is None else control[rows]
        self.names = state.symbol[rows]
        _, self.cell = np.unique(state.codes["cell"][rows], return_inverse=True)
        self.cell = self.cell.reshape(-1)
        cells = int(self.cell.max() + 1) if len(rows) else 0
        self.cell_date = np.zeros(cells, dtype=int)
        self.cell_date[self.cell] = state.codes["date"][rows]
        self.cell_month = np.zeros(cells, dtype=int)
        self.cell_month[self.cell] = state.codes["month"][rows]
        self.members = [np.flatnonzero(self.cell == c) for c in range(cells)]
        self.dates = int(self.cell_date.max() + 1) if cells else 0
        self.rho = self._rhos(self.members)

    def _rhos(self, tasks):
        """Return the owner's rho of each task (row positions of one cross-section), NaN where it skips one.

        Tasks are batched into few owner calls, :data:`_CROSS_SECTION_BATCH` rows at most per call; a task
        below the owner's minimum names is skipped without a call, exactly as the owner would skip it.
        """
        import numpy as np
        from dskit.pipeline.ordering import cross_section_by_stamp

        out = np.full(len(tasks), np.nan)
        live = [i for i, task in enumerate(tasks) if len(task) >= self.min_names]
        start = 0
        while start < len(live):
            chunk, size = [], 0
            while start < len(live) and (not chunk or size + len(tasks[live[start]]) <= _CROSS_SECTION_BATCH):
                chunk.append(live[start])
                size += len(tasks[live[start]])
                start += 1
            index = np.concatenate([tasks[i] for i in chunk])
            stamps = np.repeat(np.arange(len(chunk)), [len(tasks[i]) for i in chunk]).tolist()
            found = cross_section_by_stamp(
                stamps, self.names[index].tolist(), self.y2[index].tolist(), self.v[index].tolist(),
                min_names=self.min_names,
                control=None if self.control is None else self.control[index].tolist())
            out[np.asarray(chunk, dtype=int)[np.asarray(found["stamps"], dtype=int)]] = found["rho"]
        return out

    def _aggregate(self, rho):
        """Average the finite cells within each date, then the dates equally."""
        import numpy as np

        ok = np.isfinite(rho)
        if not ok.any():
            return math.nan
        total = np.bincount(self.cell_date[ok], weights=rho[ok], minlength=self.dates)
        count = np.bincount(self.cell_date[ok], minlength=self.dates)
        seen = count > 0
        return float((total[seen] / count[seen]).mean())

    def value(self):
        """Return the full-scope estimate."""
        return self._aggregate(self.rho)

    def delete(self, rows):
        """Return the estimate recomputed without ``rows`` (state row indices)."""
        return self.deletions([rows])[0]

    def deletions(self, groups):
        """Return the estimate after each deletion, recomputing only the cross-sections a deletion touches."""
        import numpy as np

        mask = np.zeros(len(self.rows), dtype=bool)
        tasks, touched = [], []
        for rows in groups:
            drop = np.searchsorted(self.rows, rows)
            mask[drop] = True
            cells = np.unique(self.cell[drop])
            tasks.extend(self.members[c][~mask[self.members[c]]] for c in cells)
            touched.append(cells)
            mask[drop] = False
        rhos = self._rhos(tasks)
        out, at = [], 0
        for cells in touched:
            rho = self.rho.copy()
            rho[cells] = rhos[at:at + len(cells)]
            at += len(cells)
            out.append(self._aggregate(rho))
        return out

    def draws(self, scope):
        """Return the per-draw estimate: date averages reweighted by their month's multiplicity."""
        import numpy as np

        months_all, count, weights = scope.draws()
        ok = np.isfinite(self.rho)
        if not ok.any():
            return np.full(len(weights), np.nan)
        dates, inverse = np.unique(self.cell_date[ok], return_inverse=True)
        per_date = np.bincount(inverse, weights=self.rho[ok]) / np.bincount(inverse)
        month_of_date = np.zeros(len(dates), dtype=int)
        month_of_date[inverse] = self.cell_month[ok]
        # Scope-local month codes: the cell months are state codes, so map through the scope's own coding.
        local = np.searchsorted(np.unique(scope.state.codes["month"][scope.rows]), month_of_date)
        w = weights[:, local]
        with np.errstate(divide="ignore", invalid="ignore"):
            return (w @ per_date) / w.sum(axis=1)

    def details(self):
        """Return the counts behind the estimate."""
        import numpy as np

        ok = np.isfinite(self.rho)
        sparse = np.array([len(m) < self.min_names for m in self.members], dtype=bool)
        return {"cross_sections": int(ok.sum()), "cross_sections_seen": len(self.rho),
                "excluded_sparse": int(sparse.sum()), "excluded_undefined": int((~ok & ~sparse).sum()),
                "dates": int(len(np.unique(self.cell_date[ok]))),
                "min_names": self.min_names,
                "aggregation": "mean over horizons within each quote date, then dates equally"}


class _BerkowitzEstimator(_DeletionEstimator):
    """Berkowitz LR per chronological (symbol, horizon) sequence; the statistic is their mean over sequences."""

    def __init__(self, state, scope, pit):
        import numpy as np
        from dskit.pipeline.distribution_scores import BerkowitzTest

        self.test = BerkowitzTest()
        rows = scope.rows
        self.rows = rows
        self.pit = pit[rows]
        _, self.sequence = np.unique(state.codes["sequence"][rows], return_inverse=True)
        self.sequence = self.sequence.reshape(-1)
        order = np.lexsort((state.codes["date"][rows], self.sequence))
        self.members = [order[self.sequence[order] == s] for s in range(int(self.sequence.max() + 1))]
        self.results = [self._one(m) for m in self.members]

    def _one(self, members):
        """Return ``(statistic, reason)`` of one chronologically ordered sequence."""
        u = self.pit[members]
        if ((u <= 0.0) | (u >= 1.0)).any():
            return math.nan, "boundary_pit"
        if len(u) < self.test.MIN_PITS:
            return math.nan, "too_few_pits"
        out = self.test.evaluate(u.tolist())
        if out["statistic"] is None:
            return math.nan, "degenerate_fit"
        return out["statistic"], None

    @staticmethod
    def _mean(results):
        """Return the mean statistic over defined sequences."""
        values = [s for s, reason in results if reason is None]
        return sum(values) / len(values) if values else math.nan

    def value(self):
        """Return the full-scope estimate."""
        return self._mean(self.results)

    def delete(self, rows):
        """Return the estimate recomputed without ``rows``, re-testing only the affected sequences."""
        import numpy as np

        drop = np.searchsorted(self.rows, rows)
        results = list(self.results)
        for s in np.unique(self.sequence[drop]):
            members = self.members[s]
            results[s] = self._one(members[~np.isin(members, drop)])
        return self._mean(results)

    def details(self):
        """Return the sequence census and the reference-law caveat."""
        reasons = {}
        for _, reason in self.results:
            if reason is not None:
                reasons[reason] = reasons.get(reason, 0) + 1
        return {"sequences": len(self.results), "defined": sum(r is None for _, r in self.results),
                "undefined": reasons, "boundary_pits": int(((self.pit <= 0.0) | (self.pit >= 1.0)).sum()),
                "grouping": "symbol and exact horizon, ordered by quote date; lag pairs never cross sequences",
                "caveat": "chi-squared(3) reference law assumes iid PITs; overlapping horizons violate it"}


class _LeastSquares:
    """OLS of a target on columns, with two-way and month-clustered sandwiches and a month bootstrap."""

    def __init__(self, target, design, max_condition):
        import numpy as np

        self.y, self.x = np.asarray(target, float), np.asarray(design, float)
        self.reason = None
        scale = np.linalg.norm(self.x, axis=0)
        if (scale <= 0).any() or np.linalg.matrix_rank(self.x / scale) < self.x.shape[1]:
            self.reason = "rank-deficient design"
        elif np.linalg.cond(self.x / scale) > max_condition:
            self.reason = "ill-conditioned design"
        if self.reason is None:
            self.xtx = self.x.T @ self.x
            self.bread = np.linalg.inv(self.xtx)
            self.beta = self.bread @ (self.x.T @ self.y)
            self.scores = self.x * (self.y - self.x @ self.beta)[:, None]

    def two_way(self, scope, rows):
        """Return ``(covariance, df, reason)`` of the coefficients, two-way clustered."""
        cov, df, reason = _TwoWayCluster.covariance(self.scores, scope, rows, self.x.shape[1])
        return (None, None, reason) if cov is None else (self.bread @ cov @ self.bread, df, None)

    def by_month(self, scope, rows):
        """Return ``(covariance, df, reason)`` of the coefficients, one-way clustered by quote month."""
        meat, groups = _TwoWayCluster.meat(self.scores, scope.codes(rows)[3], self.x.shape[1])
        if meat is None:
            return None, None, "fewer than two quote months"
        return self.bread @ meat @ self.bread, groups - 1, None

    def draws(self, scope, rows):
        """Return the ``(replicates, k)`` coefficients refitted on each month draw from month moment sums."""
        import numpy as np

        months_all, count, weights = scope.draws()
        months = months_all[np.searchsorted(scope.rows, rows)]
        k = self.x.shape[1]
        cross = np.einsum("ni,nj->nij", self.x, self.x).reshape(len(self.x), k * k)
        xtx = np.stack([np.bincount(months, weights=cross[:, j], minlength=count) for j in range(k * k)], 1)
        xty = np.stack([np.bincount(months, weights=self.x[:, j] * self.y, minlength=count)
                        for j in range(k)], 1)
        a = (weights @ xtx).reshape(-1, k, k)
        b = weights @ xty
        out = np.full((len(weights), k), np.nan)
        good = np.abs(np.linalg.det(a)) > 0
        if good.any():
            out[good] = np.linalg.solve(a[good], b[good][..., None])[..., 0]
        return out


# ------------------------------------------------------------------------------------------- metric families


class _MetricFamily(ABC):
    """One metric family: the per-row columns it adds and the table rows it reports on a scope.

    A later layer (gates, eligibility) composes families or subclasses one; it never branches on a name.
    """

    @abstractmethod
    def row_columns(self, state):
        """Return ``{column name: (scored rows,) array}`` for the per-row frame."""

    @abstractmethod
    def entries(self, scope):
        """Return the family's table rows on ``scope``."""


class _ScoreFamily(_MetricFamily):
    """P (grid twCRPS), W (P split at the centre) and D (full CRPS of the closed curve), with paired gains."""

    METRICS = (("P", "P"), ("W_lower", "W_lower"), ("W_upper", "W_upper"), ("D_crps", "D_crps"))

    def row_columns(self, state):
        return {f"{c}.{m}": state.per_curve[c][m] for c in state.curves for m, _ in self.METRICS}

    def entries(self, scope):
        state, out = scope.state, []
        for curve in state.curves:
            for name, column in self.METRICS:
                out.append(_Entry.linear(scope, f"{name}_mean", curve, None, _MeanForm(),
                                         [state.per_curve[curve][column]], "score (outcome units)"))
        for curve in state.compared:
            for reference in state.references:
                for name, column in self.METRICS:
                    out.append(_Entry.linear(
                        scope, f"{name}_gain", curve, reference, _GainForm(),
                        [state.per_curve[curve][column], state.per_curve[reference][column]], "percent",
                        se_units="percentage points"))
        return out


class _DecisionFamily(_MetricFamily):
    """B: listed-threshold Brier, wing twCRPS and bias by DecisionRegionScores; reliability at the knots."""

    def row_columns(self, state):
        out = {}
        for c in state.curves:
            for m in ("B_brier", "B_bias", "B_wing"):
                if m in state.per_curve[c]:
                    out[f"{c}.{m}"] = state.per_curve[c][m]
        if state.decision is not None:
            out["context.B_thresholds"] = state.decision["counts"]
        return out

    def entries(self, scope):
        import numpy as np

        state, out = scope.state, []
        if state.decision is not None:
            counts = state.decision["counts"][scope.rows]
            details = {"thresholds": int(counts.sum()), "rows_with_context": int((counts > 0).sum()),
                       "rows_without_context": int((counts == 0).sum())}
            for curve in state.curves:
                for m in ("B_brier", "B_bias", "B_wing"):
                    if m in state.per_curve[curve]:
                        out.append(_Entry.linear(scope, f"{m}_mean", curve, None, _MeanForm(),
                                                 [state.per_curve[curve][m]], "score", details))
            for curve in state.compared:
                for reference in state.references:
                    for m in ("B_brier", "B_wing"):
                        if m in state.per_curve[curve]:
                            pair = [state.per_curve[curve][m], state.per_curve[reference][m]]
                            out.append(_Entry.linear(scope, f"{m}_diff", curve, reference, _DifferenceForm(),
                                                     pair, "score", details))
                            out.append(_Entry.linear(scope, f"{m}_gain", curve, reference, _GainForm(), pair,
                                                     "percent", details, se_units="percentage points"))
        hits = state.indicator
        for curve in state.curves:
            cdf = state.cdf[curve]
            for k, knot in enumerate(state.knots):
                out.append(_Entry.linear(
                    scope, "B_reliability", curve, None, _DifferenceForm(), [cdf[:, k], hits[:, k]],
                    "probability", {"threshold": float(knot), "forecast_mean": float(np.mean(cdf[scope.rows, k])),
                                    "realized_share": float(np.mean(hits[scope.rows, k]))},
                    component=_label(knot)))
        return out


class _TailFamily(_MetricFamily):
    """T: strict below/above rates at the forecast's left quantiles; forecast mass beyond ``+-k`` vs realized."""

    def row_columns(self, state):
        out = {}
        for c in state.curves:
            out.update({f"{c}.{m}": v for m, v in state.per_curve[c].items() if m.startswith("T_")})
        out.update({f"realized.{m}": v for m, v in state.realized.items()})
        return out

    def entries(self, scope):
        state, out = scope.state, []
        for curve in state.curves:
            for m, v in state.per_curve[curve].items():
                if m.startswith("T_"):
                    out.append(_Entry.linear(scope, m, curve, None, _MeanForm(), [v], "share"))
            for side in ("below", "above"):
                mass = state.per_curve[curve][f"T_mass_{side}_{state.beyond_label[side]}"]
                realized = state.realized[f"T_{side}_{state.beyond_label[side]}"]
                out.append(_Entry.linear(scope, f"T_mass_{side}_{state.beyond_label[side]}_gap", curve, None,
                                         _DifferenceForm(), [realized, mass], "share",
                                         {"definition": "realized share minus forecast mass"}))
        for m, v in state.realized.items():
            out.append(_Entry.linear(scope, f"T_realized_{m[2:]}", None, None, _MeanForm(), [v], "share"))
        return out


class _CalibrationFamily(_MetricFamily):
    """C: central coverage, the PIT histogram (PitCalibration) and Berkowitz by (symbol, horizon) sequence."""

    def row_columns(self, state):
        out = {}
        for c in state.curves:
            out.update({f"{c}.{m}": v for m, v in state.per_curve[c].items() if m.startswith("C_")})
        return out

    def entries(self, scope):
        import numpy as np
        from dskit.pipeline.distribution_scores import PitCalibration

        state, out = scope.state, []
        bins = state.config["pit_bins"]
        for curve in state.curves:
            for m, v in state.per_curve[curve].items():
                if m.startswith("C_cover_"):
                    out.append(_Entry.linear(scope, m.replace("C_cover_", "C_coverage_"), curve, None,
                                             _MeanForm(), [v], "share"))
            pit = state.per_curve[curve]["C_pit"]
            owner = PitCalibration(bins).evaluate(pit[scope.rows].tolist())
            index = np.minimum((pit * bins).astype(int), bins - 1)
            if np.bincount(index[scope.rows], minlength=bins).tolist() != owner["histogram"]:
                raise ValueError("PIT binning disagrees with PitCalibration's histogram")
            boundary = int(((pit[scope.rows] <= 0.0) | (pit[scope.rows] >= 1.0)).sum())
            for b in range(bins):
                out.append(_Entry.linear(
                    scope, "C_pit_histogram", curve, None, _MeanForm(), [(index == b).astype(float)], "share",
                    {"bin": [b / bins, (b + 1) / bins], "boundary_pits": boundary,
                     "ks_statistic": owner["statistic"], "ks_pvalue_iid_nominal": owner["pvalue"]},
                    component=str(b)))
            estimator = _BerkowitzEstimator(state, scope, pit)
            cluster = _Jackknife.interval(estimator, scope, state.config["level"])
            boot = _MonthBootstrap.unavailable("month resampling would break the chronological lag pairs")
            out.append(_Entry.make(scope, "C_berkowitz_mean_lr", curve, None, estimator.value(),
                                   "chi-squared(3) statistic", cluster, boot, scope.counts(),
                                   estimator.details(), reason="no defined sequence"))
        return out


class _VarianceFamily(_MetricFamily):
    """V1 (mean y^2 over mean v), V2 (QLIKE and paired differences), V3 (clustered calibration slope)."""

    def row_columns(self, state):
        out = {"realized.y2": state.y2}
        for c in state.curves:
            out[f"{c}.V_v"] = state.per_curve[c]["V_v"]
            out[f"{c}.V2_qlike"] = state.per_curve[c]["V2_qlike"]
        return out

    def entries(self, scope):
        state, out = scope.state, []
        for curve in state.curves:
            v = state.per_curve[curve]["V_v"]
            out.append(_Entry.linear(scope, "V1", curve, None, _RatioForm(), [state.y2, v], "ratio"))
            out.append(_Entry.linear(scope, "V2_qlike_mean", curve, None, _MeanForm(),
                                     [state.per_curve[curve]["V2_qlike"]], "QLIKE"))
            out.append(self._slope(scope, curve, v))
        for curve in state.compared:
            for reference in state.references:
                out.append(_Entry.linear(
                    scope, "V2_qlike_diff", curve, reference, _DifferenceForm(),
                    [state.per_curve[curve]["V2_qlike"], state.per_curve[reference]["V2_qlike"]], "QLIKE"))
        return out

    @staticmethod
    def _slope(scope, curve, v):
        """V3 through ``clustered_calibration_slope``; its bootstrap refits on month moment sums."""
        import numpy as np
        from dskit.pipeline.ordering import clustered_calibration_slope

        state, rows = scope.state, scope.rows
        level = state.config["level"]
        method = "clustered_calibration_slope (owner; two-way expiry, symbol; max_one_way fallback flagged)"
        try:
            fit = clustered_calibration_slope(
                state.y2[rows].tolist(), v[rows].tolist(),
                [state.expiry[rows].tolist(), state.symbol[rows].tolist()], level=level)
        except ValueError as exc:
            none = _Interval.unavailable(method, str(exc))
            return _Entry.make(scope, "V3_slope", curve, None, None, "slope", none,
                               _MonthBootstrap.unavailable(str(exc)), scope.counts(), reason=str(exc))
        status = {"two_way": "ok", "one_way": "ok", "max_one_way": "fallback_max_one_way"}[fit["variance_rule"]]
        if fit["ci_low"] is None:
            cluster = _Interval.unavailable(method, "standard error zero to float noise")
        else:
            cluster = {"method": method, "status": status, "reason": None if status == "ok" else
                       "two-way variance not positive; wider one-way variance used", "se": fit["slope_se"],
                       "low": fit["ci_low"], "high": fit["ci_high"], "df": fit["df"]}
        x = np.column_stack([np.ones(len(rows)), v[rows]])
        ls = _LeastSquares(state.y2[rows], x, state.config["max_condition_number"])
        boot = (_MonthBootstrap.unavailable(ls.reason) if ls.reason
                else _MonthBootstrap.interval(ls.draws(scope, rows)[:, 1], scope))
        details = {"intercept": fit["intercept"], "variance_rule": fit["variance_rule"],
                   "se_by_dimension": fit["se_by_dimension"], "p_vs_0": fit["p_vs_0"], "t_vs_1": fit["t_vs_1"]}
        return _Entry.make(scope, "V3_slope", curve, None, fit["slope"], "slope", cluster, boot,
                           scope.counts(), details)


class _RankFamily(_MetricFamily):
    """R1: cross-sectional Spearman of v with y^2, plain and partial on the market reference's v."""

    def row_columns(self, state):
        return {}

    def entries(self, scope):
        state, out = scope.state, []
        market = state.per_curve[state.config["market_reference"]]["V_v"]
        for curve in state.curves:
            v = state.per_curve[curve]["V_v"]
            for name, control in (("R1_spearman", None), ("R1_partial", market)):
                estimator = _CrossSectionEstimator(state, scope, v, control)
                cluster = _Jackknife.interval(estimator, scope, state.config["level"])
                boot = _MonthBootstrap.interval(estimator.draws(scope), scope)
                details = estimator.details()
                if control is not None:
                    details["control"] = state.config["market_reference"]
                out.append(_Entry.make(scope, name, curve, None, estimator.value(), "rank correlation",
                                       cluster, boot, scope.counts(), details,
                                       reason="no eligible cross-section"))
        return out


class _RegressionFamily(_MetricFamily):
    """R2: OLS of y^2 on an intercept, the curve's v and the market reference's v."""

    def row_columns(self, state):
        return {}

    def entries(self, scope):
        import numpy as np

        state, out, rows = scope.state, [], scope.rows
        market_name = state.config["market_reference"]
        market = state.per_curve[market_name]["V_v"][rows]
        level = state.config["level"]
        for curve in state.curves:
            x = np.column_stack([np.ones(len(rows)), state.per_curve[curve]["V_v"][rows], market])
            ls = _LeastSquares(state.y2[rows], x, state.config["max_condition_number"])
            method = _TwoWayCluster.METHOD + "; OLS sandwich"
            if ls.reason:
                out.append(_Entry.make(scope, "R2_weight", curve, None, None, "coefficient",
                                       _Interval.unavailable(method, ls.reason),
                                       _MonthBootstrap.unavailable(ls.reason), scope.counts(),
                                       {"control": market_name}, reason=ls.reason))
                continue
            weight = float(ls.beta[1])
            cov, df, reason = ls.two_way(scope, rows)
            cluster = (_Interval.unavailable(method, reason) if cov is None
                       else _Interval.student(method, weight, float(cov[1, 1]), df, level))
            mcov, mdf, mreason = ls.by_month(scope, rows)
            month = (_Interval.unavailable("month-clustered OLS sandwich; Student-t(G-1)", mreason)
                     if mcov is None else _Interval.student("month-clustered OLS sandwich; Student-t(G-1)",
                                                            weight, float(mcov[1, 1]), mdf, level))
            boot = _MonthBootstrap.interval(ls.draws(scope, rows)[:, 1], scope)
            details = {"control": market_name, "intercept": float(ls.beta[0]), "market_weight": float(ls.beta[2]),
                       "covariance": None if cov is None else cov[1:, 1:].tolist(),
                       "month_covariance": None if mcov is None else mcov[1:, 1:].tolist(),
                       "month_interval": month}
            out.append(_Entry.make(scope, "R2_weight", curve, None, weight, "coefficient", cluster, boot,
                                   scope.counts(), details))
        return out


# ------------------------------------------------------------------------------------------- state


class _State:
    """The validated, scored rows of one call: outcomes, cluster codes and every curve's per-row metrics."""

    def __init__(self, config, frame, curves, contexts):
        import numpy as np
        import pandas as pd

        self.config = config
        roles = config["columns"]
        grid = config["grid"]
        self.knots = np.asarray(grid["knots"], dtype=float)
        self.weights = np.asarray(grid["score_weights"], dtype=float)
        self.tail = float(grid["tail"])
        self.candidates, self.references = list(config["candidates"]), list(config["references"])
        self.curves = self.candidates + self.references
        self.compared = self.candidates
        frame = self._checked_frame(frame, roles, config.get("strata", []))
        n = len(frame)
        raw = self._checked_curves(curves, n)
        present = np.logical_and.reduce([np.isfinite(raw[c]).all(axis=1) for c in self.candidates]) \
            if self.candidates else np.ones(n, dtype=bool)
        self.population = {"input": n, "scored": int(present.sum()),
                           "missing": {c: int((~np.isfinite(raw[c]).all(axis=1)).sum()) for c in self.candidates}}
        if not present.any():
            raise ValueError("no row is forecast by every candidate: nothing to score")
        self.scored = present
        self.identity = frame[list(roles["identity"])]
        kept = frame[present].reset_index(drop=True)
        self.frame = kept
        self.y = kept[roles["outcome"]].to_numpy(float)
        self.y2 = self.y * self.y
        self.expiry = kept[roles["expiry"]].astype(str).to_numpy()
        self.symbol = kept[roles["symbol"]].astype(str).to_numpy()
        date = kept[roles["quote_date"]].astype(str)
        horizon = kept[roles["horizon"]].astype(int).astype(str)
        factor = lambda series: pd.factorize(series, sort=True)[0]  # noqa: E731
        self.codes = {"expiry": factor(kept[roles["expiry"]].astype(str)),
                      "symbol": factor(kept[roles["symbol"]].astype(str)),
                      "pair": factor(kept[roles["expiry"]].astype(str) + "\x1f" + kept[roles["symbol"]].astype(str)),
                      "month": factor(kept[roles["quote_month"]].astype(str)),
                      "date": factor(date), "cell": factor(date + "\x1f" + horizon),
                      "sequence": factor(kept[roles["symbol"]].astype(str) + "\x1f" + horizon)}
        self.cdf = {c: raw[c][present] for c in self.curves}
        self.indicator = (self.y[:, None] <= self.knots[None, :]).astype(float)
        self.beyond_label = {"below": _label(-config["mass_beyond"]), "above": _label(config["mass_beyond"])}
        k = float(config["mass_beyond"])
        self.realized = {f"T_below_{self.beyond_label['below']}": (self.y < -k).astype(float),
                         f"T_above_{self.beyond_label['above']}": (self.y > k).astype(float)}
        self.decision = self._decision(contexts, present, frame, roles)
        self.per_curve = {c: self._score_curve(c) for c in self.curves}

    def _checked_frame(self, frame, roles, strata):
        """Return ``frame`` after the input contract's refusals."""
        import numpy as np
        import pandas as pd

        if not isinstance(frame, pd.DataFrame):
            raise ValueError("frame must be a pandas DataFrame")
        needed = list(roles["identity"]) + [roles[r] for r in GridCDFMetrics._COLUMN_ROLES if r != "identity"]
        needed += list(strata)
        absent = sorted(set(needed) - set(frame.columns))
        if absent:
            raise ValueError(f"missing required column(s) {absent}")
        nulls = sorted(c for c in set(needed) if frame[c].isna().any() and c != roles["outcome"])
        if nulls:
            raise ValueError(f"missing values in required column(s) {nulls}")
        if frame.duplicated(subset=list(roles["identity"])).any():
            raise ValueError("duplicate identity keys")
        y = pd.to_numeric(frame[roles["outcome"]], errors="coerce").to_numpy(float)
        if not np.isfinite(y).all():
            raise ValueError("non-finite outcome")
        h = pd.to_numeric(frame[roles["horizon"]], errors="coerce").to_numpy(float)
        if not np.isfinite(h).all() or (h != np.round(h)).any():
            raise ValueError("horizon must be an integer number of sessions")
        if frame.duplicated(subset=[roles["quote_date"], roles["horizon"], roles["symbol"]]).any():
            raise ValueError("duplicate (quote date, horizon, symbol): a cross-section needs one row per symbol")
        return frame.reset_index(drop=True)

    def _checked_curves(self, curves, n):
        """Return every declared curve as an ``(n, K)`` float array, refusing malformed input."""
        import numpy as np

        if not isinstance(curves, dict):
            raise ValueError("curves must be a mapping of curve name to (rows, knots) array")
        absent, extra = sorted(set(self.curves) - set(curves)), sorted(set(curves) - set(self.curves))
        if absent or extra:
            raise ValueError(f"missing curve(s) {absent}; undeclared curve(s) {extra}")
        out = {}
        for name in self.curves:
            cdf = np.asarray(curves[name], dtype=float)
            if cdf.shape != (n, len(self.knots)):
                raise ValueError(f"curve {name!r} has shape {cdf.shape}, expected {(n, len(self.knots))}")
            finite = np.isfinite(cdf)
            whole, none = finite.all(axis=1), ~finite.any(axis=1)
            if name in self.references and not whole.all():
                raise ValueError(f"reference curve {name!r} has non-finite rows; references are never missing")
            if not (whole | none).all():
                raise ValueError(f"curve {name!r} has partly missing rows")
            out[name] = cdf
        return out

    def _closed(self, name):
        """Return the curve's GridCurve with the declared tail closure (the GridCurve owner validates it)."""
        import numpy as np
        from dskit.pipeline.libs.predictive_cdf import GridCurve

        cdf = self.cdf[name]
        n = len(cdf)
        x = np.broadcast_to(np.r_[self.knots[0] - self.tail, self.knots, self.knots[-1] + self.tail],
                            (n, len(self.knots) + 2))
        try:
            return GridCurve(x, np.column_stack([np.zeros(n), cdf, np.ones(n)]))
        except ValueError:
            raise ValueError(f"curve {name!r} is not a monotone CDF in [0, 1] on the grid") from None

    def _score_curve(self, name):
        """Return the curve's per-row metric arrays."""
        import numpy as np
        from dskit.pipeline.libs.cdf_grid_methods import GridCDFMethod

        cfg = self.config
        cdf, y = self.cdf[name], self.y
        curve = self._closed(name)
        share = self._lower_share()
        out = {"P": GridCDFMethod.grid_score_rows(cdf, y, self.knots, self.weights, self.tail),
               "W_lower": GridCDFMethod.grid_score_rows(cdf, y, self.knots, self.weights * share, self.tail),
               "W_upper": GridCDFMethod.grid_score_rows(cdf, y, self.knots, self.weights * (1 - share), self.tail)}
        low = np.minimum(curve.values[:, :1], y[:, None])
        high = np.maximum(curve.values[:, -1:], y[:, None])
        out["D_crps"] = curve._segment_integrals(np.ascontiguousarray(low), np.ascontiguousarray(high), y)[:, 0]
        mean, sd = curve.moments()
        v = sd * sd + mean * mean
        if not (np.isfinite(v).all() and (v > 0).all()):
            raise ValueError(f"curve {name!r} has a nonpositive second moment")
        out["V_v"] = v
        out["V2_qlike"] = np.log(v) + y * y / v
        lower, upper = cfg["tail_levels"]["lower"], cfg["tail_levels"]["upper"]
        coverage = cfg["coverage_levels"]
        ends = [p for c in coverage for p in ((1 - c) / 2, (1 + c) / 2)]
        levels = list(lower) + list(upper) + ends
        if len(y):
            q = GridCDFMethod.left_quantile(self.knots, cdf, levels, self.tail)
        else:
            q = np.zeros((0, len(levels)))
        for j, p in enumerate(lower):
            out[f"T_below_{_label(p)}"] = (y < q[:, j]).astype(float)
        for j, p in enumerate(upper):
            out[f"T_above_{_label(p)}"] = (y > q[:, len(lower) + j]).astype(float)
        k = float(cfg["mass_beyond"])
        at = curve.cdf(np.array([-k, k]))
        out[f"T_mass_below_{self.beyond_label['below']}"] = at[:, 0]
        out[f"T_mass_above_{self.beyond_label['above']}"] = 1.0 - at[:, 1]
        base = len(lower) + len(upper)
        for j, c in enumerate(coverage):
            lo, hi = q[:, base + 2 * j], q[:, base + 2 * j + 1]
            out[f"C_cover_{_label(c)}"] = ((lo <= y) & (y <= hi)).astype(float)
        out["C_pit"] = curve.cdf(y[:, None])[:, 0] if len(y) else np.zeros(0)
        if self.decision is not None:
            out.update(self._decision_scores(curve))
        return out

    def _lower_share(self):
        """Return each knot's share of its trapezoid weight that falls below the centre (the centre splits)."""
        import numpy as np

        c = int(np.flatnonzero(self.knots == float(self.config["centre"]))[0])
        share = np.zeros(len(self.knots))
        share[:c] = 1.0
        left = self.knots[c] - self.knots[c - 1] if c > 0 else 0.0
        right = self.knots[c + 1] - self.knots[c] if c + 1 < len(self.knots) else 0.0
        share[c] = left / (left + right)
        return share

    def _decision(self, contexts, present, frame, roles):
        """Return the listed-threshold contexts of the scored rows, bound to their identities, or None."""
        import numpy as np
        from dskit.pipeline.libs.predictive_cdf import DecisionRegionScores

        if contexts is None:
            return None
        if not isinstance(contexts, (list, tuple)) or len(contexts) != len(present):
            raise ValueError("contexts must be one record per frame row")
        keys = frame[list(roles["identity"])].astype(str).to_numpy().tolist()
        for record, key in zip(contexts, keys):
            if not isinstance(record, dict) or list(record.get("identity", ())) != key:
                raise ValueError("context identity does not match its frame row")
        kept = [c for c, keep in zip(contexts, present) if keep]
        scorer = DecisionRegionScores(kept)
        wings = all("intervals" in c for c in kept)
        return {"scorer": scorer, "wings": wings, "counts": np.asarray(scorer.arrays()[2], dtype=float)}

    def _decision_scores(self, curve):
        """Return the curve's listed-threshold Brier and bias and, when every record has wings, wing twCRPS."""
        scorer = self.decision["scorer"]
        scores = scorer.score(curve, self.y)
        out = {"B_brier": scores["decision_strike_brier"], "B_bias": scores["decision_bias"]}
        if self.decision["wings"]:
            out["B_wing"] = scorer.wing_score(curve, self.y)["decision_wing_twcrps"]
        return out


# ------------------------------------------------------------------------------------------- public API


class GridCDFMetricsResult:
    """The per-row metric frame, the metric table and the population census of one scoring call.

    Parameters
    ----------
    rows : pandas.DataFrame
        One row per input forecast row: identity columns, ``scored``, and ``<curve>.<metric>`` columns
        (NaN where the row was not scored).
    table : pandas.DataFrame
        One row per (metric, curve, reference, component, stratum, stratum value).
    population : dict
        ``input``, ``scored`` and ``missing`` (rows each candidate does not forecast).

    Examples
    --------
    Read the gain over a reference::

        result = GridCDFMetricsResult(rows, table, {"input": 10, "scored": 10, "missing": {}})
        result.table.query("metric == 'P_gain'")
    """

    def __init__(self, rows, table, population):
        self.rows, self.table, self.population = rows, table, population


class GridCDFMetrics:
    """The single configurable scorer for grid CDF forecasts: per-row metrics and a table with uncertainty.

    Parameters
    ----------
    config : dict
        ``grid`` ({``knots``, ``score_weights``, ``tail``}: the one published grid and closure);
        ``columns`` (roles ``identity`` (list), ``expiry``, ``symbol``, ``quote_date``, ``quote_month``,
        ``horizon``, ``outcome``); ``candidates`` and ``references`` (curve names; a raw candidate is one more
        candidate); ``market_reference`` (a reference: the control of R1's partial and R2); ``centre`` (a
        knot: where W splits); ``tail_levels`` ({``lower``, ``upper``}: levels in (0, 1));
        ``mass_beyond`` (k > 0); ``coverage_levels``; ``pit_bins`` (int >= 2); ``level`` (cluster interval
        level); ``max_condition_number`` (regressions above it are unavailable); ``bootstrap``
        ({``replicates``, ``level``, ``seed``, ``min_finite_share``}); optional ``strata`` (outcome-blind
        column names) and ``notes``. Every key except ``strata`` and ``notes`` is required: no default is
        buried here. Unknown keys refuse.

    Examples
    --------
    Score a candidate and its raw form against two references::

        metrics = GridCDFMetrics({
            "grid": {"knots": [-1.0, 0.0, 1.0], "score_weights": [1.0, 1.0, 1.0], "tail": 1.0},
            "columns": {"identity": ["key"], "expiry": "expiry", "symbol": "symbol",
                        "quote_date": "quote_date", "quote_month": "month", "horizon": "h", "outcome": "y"},
            "candidates": ["published", "raw"], "references": ["market_neutral", "market"],
            "market_reference": "market", "centre": 0.0,
            "tail_levels": {"lower": [0.05], "upper": [0.95]}, "mass_beyond": 1.0,
            "coverage_levels": [0.5, 0.8], "pit_bins": 10, "level": 0.95, "max_condition_number": 1e8,
            "bootstrap": {"replicates": 2000, "level": 0.95, "seed": 11, "min_finite_share": 0.95},
        })
        result = metrics.score(frame, {"published": f, "raw": r, "market_neutral": m0, "market": m})
    """

    _PARAMS = ("bootstrap", "candidates", "centre", "columns", "coverage_levels", "grid", "level",
               "market_reference", "mass_beyond", "max_condition_number", "notes", "pit_bins", "references",
               "strata", "tail_levels")
    _OPTIONAL = ("notes", "strata")
    _COLUMN_ROLES = ("identity", "expiry", "symbol", "quote_date", "quote_month", "horizon", "outcome")
    _GRID_KEYS = ("knots", "score_weights", "tail")
    _BOOTSTRAP_KEYS = ("level", "min_finite_share", "replicates", "seed")
    _TAIL_KEYS = ("lower", "upper")

    def __init__(self, config):
        problems = self.validate_params(config)
        if problems:
            raise ValueError("; ".join(problems))
        self.config = config

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The scorer's configuration.

        Returns
        -------
        list of str
            One message per problem.
        """
        if not isinstance(params, dict):
            return ["config must be a mapping"]
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        missing = sorted(set(cls._PARAMS) - set(cls._OPTIONAL) - set(params))
        if missing:
            return problems + [f"missing parameters: {missing}"]
        cls._grid_problems(problems, params)
        cls._column_problems(problems, params["columns"], params.get("strata", []))
        cls._curve_problems(problems, params)
        cls._level_problems(problems, params)
        cls._bootstrap_problems(problems, params["bootstrap"])
        return problems

    @classmethod
    def _grid_problems(cls, problems, params):
        """Check the grid, the closure and the centre knot."""
        grid = params["grid"]
        if not isinstance(grid, dict) or set(grid) != set(cls._GRID_KEYS):
            problems.append(f"grid must have exactly the keys {list(cls._GRID_KEYS)}")
            return
        knots, weights, tail = grid["knots"], grid["score_weights"], grid["tail"]
        if (not isinstance(knots, list) or len(knots) < 2 or not all(number_ok(k) for k in knots)
                or any(a >= b for a, b in zip(knots, knots[1:]))):
            problems.append("grid knots must be at least two finite, strictly increasing numbers")
            return
        if (not isinstance(weights, list) or len(weights) != len(knots)
                or not all(number_ok(w) and w >= 0 for w in weights)):
            problems.append("grid score_weights must be one finite nonnegative weight per knot")
        if not (number_ok(tail) and tail > 0):
            problems.append("grid tail must be above zero: the closure gives every curve a positive variance")
        if not number_ok(params["centre"]) or float(params["centre"]) not in [float(k) for k in knots]:
            problems.append(f"centre {params['centre']!r} must be one of the grid knots")

    @classmethod
    def _column_problems(cls, problems, columns, strata):
        """Check the column roles and the strata names."""
        if not isinstance(columns, dict) or set(columns) != set(cls._COLUMN_ROLES):
            problems.append(f"columns must name exactly the roles {list(cls._COLUMN_ROLES)}")
            return
        identity = columns["identity"]
        if not isinstance(identity, list) or not identity or not all(_is_name(c) for c in identity):
            problems.append("columns.identity must be a non-empty list of column names")
        if not all(_is_name(columns[r]) for r in cls._COLUMN_ROLES if r != "identity"):
            problems.append("every column role must name a column")
        if not isinstance(strata, list) or not all(_is_name(s) for s in strata):
            problems.append("strata must be a list of column names")

    @staticmethod
    def _curve_problems(problems, params):
        """Check the candidate, reference and market-reference names."""
        candidates, references = params["candidates"], params["references"]
        if (not isinstance(candidates, list) or not isinstance(references, list) or not references
                or not all(_is_name(c) for c in candidates + references)
                or len(set(candidates + references)) != len(candidates + references)):
            problems.append("candidates and references must be distinct curve names, at least one reference")
            return
        if any(name == "realized" or name == "context" for name in candidates + references):
            problems.append("curve names 'realized' and 'context' are reserved for curve-free columns")
        if params["market_reference"] not in references:
            problems.append("market_reference must be one of the references")

    @classmethod
    def _level_problems(cls, problems, params):
        """Check the tail levels, mass threshold, coverage levels, bins, level and condition bound."""
        tails = params["tail_levels"]
        unit = lambda v: number_ok(v) and 0.0 < v < 1.0  # noqa: E731
        if not isinstance(tails, dict) or set(tails) != set(cls._TAIL_KEYS):
            problems.append(f"tail_levels must have exactly the keys {list(cls._TAIL_KEYS)}")
        elif not all(isinstance(tails[k], list) and all(unit(v) for v in tails[k]) for k in cls._TAIL_KEYS):
            problems.append("tail_levels must be lists of levels strictly inside (0, 1)")
        if not (number_ok(params["mass_beyond"]) and params["mass_beyond"] > 0):
            problems.append("mass_beyond must be a number above zero")
        coverage = params["coverage_levels"]
        if not isinstance(coverage, list) or not all(unit(c) for c in coverage):
            problems.append("coverage_levels must be a list of levels strictly inside (0, 1)")
        bins = params["pit_bins"]
        if isinstance(bins, bool) or not isinstance(bins, int) or bins < 2:
            problems.append("pit_bins must be an integer of at least two")
        if not unit(params["level"]):
            problems.append("level must be strictly inside (0, 1)")
        if not (number_ok(params["max_condition_number"]) and params["max_condition_number"] > 1):
            problems.append("max_condition_number must be a number above one")

    @classmethod
    def _bootstrap_problems(cls, problems, spec):
        """Check the month bootstrap block."""
        if not isinstance(spec, dict) or set(spec) != set(cls._BOOTSTRAP_KEYS):
            problems.append(f"bootstrap must have exactly the keys {list(cls._BOOTSTRAP_KEYS)}")
            return
        count = lambda v: not isinstance(v, bool) and isinstance(v, int)  # noqa: E731
        if not (count(spec["replicates"]) and spec["replicates"] >= 1):
            problems.append("bootstrap replicates must be a positive integer")
        if not (count(spec["seed"]) and spec["seed"] >= 0):
            problems.append("bootstrap seed must be a nonnegative integer")
        if not (number_ok(spec["level"]) and 0.0 < spec["level"] < 1.0):
            problems.append("bootstrap level must be strictly inside (0, 1)")
        if not (number_ok(spec["min_finite_share"]) and 0.0 < spec["min_finite_share"] <= 1.0):
            problems.append("bootstrap min_finite_share must be in (0, 1]")

    def families(self):
        """Return the metric families, in table order; a later layer extends this list, never branches on names.

        Returns
        -------
        list of _MetricFamily
            P/W/D, B, T, C, V, R1 and R2.
        """
        return [_ScoreFamily(), _DecisionFamily(), _TailFamily(), _CalibrationFamily(), _VarianceFamily(),
                _RankFamily(), _RegressionFamily()]

    def score(self, frame, curves, contexts=None):
        """Score every declared curve on the rows every candidate forecasts, and tabulate with uncertainty.

        Parameters
        ----------
        frame : pandas.DataFrame
            One row per forecast with every role column (and every stratum column), no nulls in them.
        curves : dict
            Curve name to a ``(rows, len(knots))`` array of probabilities at the knots, aligned with
            ``frame``. A candidate row that is wholly NaN is not forecast (counted, never imputed); a
            reference row must be complete.
        contexts : list of dict or None
            One :class:`DecisionRegionScores` record per frame row (``identity`` equal to the row's
            identity values as strings, ``thresholds``, ``weights``, optional ``intervals``), the same for
            every curve. ``None`` reports no B listed-threshold metrics.

        Returns
        -------
        GridCDFMetricsResult
            The per-row frame, the metric table and the population census.

        Raises
        ------
        ValueError
            On missing columns or values, duplicate identities or cross-section rows, a non-finite
            outcome, a non-integer horizon, missing/undeclared/misshapen curves, a partly missing or
            incomplete reference row, a curve that is not a monotone CDF in [0, 1], or misbound contexts.
        """
        import numpy as np
        import pandas as pd

        state = _State(self.config, frame, curves, contexts)
        families = self.families()
        where = np.flatnonzero(state.scored)
        columns = {"scored": state.scored}
        for family in families:
            for name, values in family.row_columns(state).items():
                if name in columns:
                    raise ValueError(f"two metric families emit the per-row column {name!r}")
                columns[name] = np.full(len(state.scored), np.nan)
                columns[name][where] = values
        rows = pd.concat([state.identity.reset_index(drop=True), pd.DataFrame(columns)], axis=1)
        entries = []
        for scope in self._scopes(state):
            for family in families:
                entries.extend(family.entries(scope))
        table = pd.DataFrame(entries)
        return GridCDFMetricsResult(rows, table, state.population)

    def _scopes(self, state):
        """Yield the all-rows scope, then one scope per declared stratum value."""
        import numpy as np

        yield _Scope(state, np.arange(len(state.y)), "all", "all")
        for column in self.config.get("strata", []):
            values = state.frame[column].astype(str).to_numpy()
            for value in sorted(set(values.tolist())):
                yield _Scope(state, np.flatnonzero(values == value), column, value)
