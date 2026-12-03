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
given uncertainty. Two deliberate exceptions: the jackknife re-tests thousands of Berkowitz sequences and
re-ranks thousands of cross-sections, so ``_BerkowitzEstimator`` and ``_CrossSectionEstimator`` evaluate their
owners' formulas in batch (the latter hands a partial near the owner's floor to the owner), and tests pin each
to its owner per sequence or cross-section.

Uncertainty comes in two forms beside every value. The cluster interval is two-way (expiry and symbol) with
the intersection subtracted and a finite-cluster factor per term, Student-t on ``min(G) - 1`` degrees of
freedom; a scalar that is a smooth function of row means (a mean, a difference, a ratio, a gain) is
linearized by the delta method, so a gain's numerator and denominator move jointly, while a rank aggregate or
diagnostic statistic takes a delete-one-cluster jackknife per dimension and the intersection, recomputing the
estimator after each deletion. The bootstrap resamples whole quote-calendar months with replacement,
recomputing the estimator in each draw from row-level sums, so unequal months weigh by their rows and every
curve is resampled on the same draws (pairing). Either is ``unavailable`` with its reason, never zero.

Gates, eligibility, rosters, selection and leaderboards are the second layer, composed over the scorer
rather than written into it. A :class:`ComparisonRoster` decides from row identities alone, before any score
exists, which candidates cover enough of the base rows and which rows they all forecast; it freezes that
roster with a :class:`ReferenceInventory` (which reference exists in which scored unit) into one hashed
:class:`FrozenRoster`. :class:`StageEvaluation` scores only on a frozen roster whose hash the caller recorded,
evaluates the declarative point-estimate :class:`GateSet` and the two sign gates (pooled-and-per-unit skill,
and the unit/regime count read jointly or per reference), selects through the existing
:class:`~dskit.pipeline.kinds_search.OneStandardErrorSelector`, reports a month sign-flip null count beside
the observed pass count, and tabulates one leaderboard. It takes per-row forecasts only, never a rank or a
standard error computed elsewhere, so candidates from different rosters meet by being rescored together.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod

from dskit.pipeline.node import reject_unknown_params
from dskit.pipeline.records import number_ok

__all__ = ["ComparisonRoster", "FrozenRoster", "GateSet", "GridCDFMetrics", "GridCDFMetricsResult",
           "ReferenceInventory", "StageEvaluation", "StageResult"]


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

#: Most cross-section slots laid out in one batched pass of :meth:`_CrossSectionEstimator._rhos`, and most rows
#: handed to one ``cross_section_by_stamp`` call (bounds memory).
_CROSS_SECTION_BATCH = 200_000

#: A partial whose residual spread ``(1 - r_vc^2)(1 - r_yc^2)`` is positive but at most this sits near the
#: owner's floor; ``partial_spearman`` itself decides it. At or below zero it is undefined for any floor.
_CROSS_SECTION_OWNER_SPREAD = 1e-6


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
    """R1: Spearman of ``v`` with ``y^2`` per (quote date, horizon), averaged within date, then over dates.

    :func:`~dskit.pipeline.ordering.cross_section_by_stamp` owns the statistic: a row whose ``y^2``, ``v`` or
    control is not finite is left out, a cross-section below ``USABLE_NAMES`` rows is skipped, and the rest take
    ``spearman`` or, with a control, ``partial_spearman``. Here every cross-section, and every one a deletion
    leaves, is ranked in batched passes: each cross-section's slots are sorted once per column, a deletion only
    empties slots, and each average rank follows from counts of the filled slots around its tie run. Average
    ranks are half-integers, so below about 3x10^5 rows in one cross-section the owner's Pearson sums are exact
    in any order and rho is the owner's to the bit; above it the sums round (rho then agrees to about 1e-11). A
    constant column is decided exactly at any size (a sum of squares is zero only when every term is), and a
    partial whose residual spread is near the owner's floor (:data:`_CROSS_SECTION_OWNER_SPREAD`) goes to the
    owner itself. Tests pin the agreement on randomized cross-sections.
    """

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
        self.dates = int(self.cell_date.max() + 1) if cells else 0
        # Slots: the rows by cross-section, in row order within one (the order the owner is handed them).
        self.order = np.argsort(self.cell, kind="stable")
        self.slot = np.empty(len(rows), dtype=int)
        self.slot[self.order] = np.arange(len(rows))
        self.start = np.searchsorted(self.cell[self.order], np.arange(cells + 1))
        columns = [self.v, self.y2] + ([] if self.control is None else [self.control])
        self.finite = np.logical_and.reduce([np.isfinite(c) for c in columns])[self.order]
        self.usable = np.bincount(self.cell[self.order][self.finite], minlength=cells)
        self.sorted = [self._ties(c[self.order]) for c in columns]
        self.date_cells = np.argsort(self.cell_date, kind="stable")
        self.date_start = np.searchsorted(self.cell_date[self.date_cells], np.arange(self.dates + 1))
        # The rho of each slot's cross-section without that slot, once asked for (``known``).
        self.single = np.full(len(rows), np.nan)
        self.known = np.zeros(len(rows), dtype=bool)
        self.rho = self._rhos(np.arange(cells), np.zeros(0, dtype=int), np.zeros(0, dtype=int))
        self.means, self.seen = self._dated(self.rho)

    def _ties(self, values):
        """Return the slots sorted by cross-section then ``values``, and each sorted place's tie run bounds.

        The bounds (first, end exclusive) are relative to the cross-section's first slot; unequal values never
        share a run, so a NaN is a run of its own.
        """
        import numpy as np

        cell = self.cell[self.order]
        ordered = np.lexsort((values, cell))
        ranked = values[ordered]
        new = np.ones(len(ranked), dtype=bool)
        new[1:] = (ranked[1:] != ranked[:-1]) | (cell[1:] != cell[:-1])
        bounds = np.append(np.flatnonzero(new), len(ranked))
        run = np.cumsum(new) - 1
        first = self.start[cell]
        return ordered, bounds[run] - first, bounds[run + 1] - first

    def _rhos(self, cell, hole_task, hole_slot):
        """Return the owner's rho of each task, NaN where the owner skips it.

        Task ``t`` is cross-section ``cell[t]`` with the slots ``hole_slot[hole_task == t]`` emptied. Tasks are
        laid end to end, at most :data:`_CROSS_SECTION_BATCH` slots per pass of :meth:`_batch`.
        """
        import numpy as np

        size = self.start[cell + 1] - self.start[cell]
        offset = np.concatenate([[0], np.cumsum(size)]).astype(int)
        holes = np.sort(offset[hole_task] + hole_slot - self.start[cell[hole_task]])
        out = np.full(len(cell), np.nan)
        lo = 0
        while lo < len(cell):
            hi = max(lo + 1, int(np.searchsorted(offset, offset[lo] + _CROSS_SECTION_BATCH, side="right")) - 1)
            a, b = np.searchsorted(holes, [offset[lo], offset[hi]])
            out[lo:hi] = self._batch(cell[lo:hi], holes[a:b] - offset[lo])
            lo = hi
        return out

    def _batch(self, cell, holes):
        """Return the rho of each cross-section in ``cell``, laid end to end, less the layout places ``holes``."""
        import numpy as np

        size = self.start[cell + 1] - self.start[cell]
        first = np.concatenate([[0], np.cumsum(size)]).astype(int)
        task = np.repeat(np.arange(len(cell)), size)
        base = np.repeat(first[:-1], size)
        shift = np.repeat(self.start[cell], size) - base
        slot = np.arange(first[-1]) + shift
        kept = self.finite[slot]
        kept[holes] = False
        names = np.bincount(task, weights=kept, minlength=len(cell))
        total = lambda a, b: np.bincount(task, weights=a * b, minlength=len(cell))  # noqa: E731
        centred = []
        for ordered, run_first, run_end in self.sorted:
            place = ordered[slot] - shift  # the layout place of each cross-section's k-th smallest value
            filled = np.concatenate([[0], np.cumsum(kept[place])])
            a, b = base + run_first[slot], base + run_end[slot]
            rank = np.empty(len(slot))
            rank[place] = (filled[a] - filled[base]) + (filled[b] - filled[a] + 1) / 2.0
            with np.errstate(divide="ignore", invalid="ignore"):
                mean = np.bincount(task, weights=np.where(kept, rank, 0.0), minlength=len(cell)) / names
            centred.append(np.where(kept, rank - mean[task], 0.0))
        # Centred average ranks are multiples of 1/2: every sum below is exact below about 3x10^5 rows in a
        # cross-section (rounds above), and is zero only for a constant column at any size.
        squares = [total(c, c) for c in centred]

        def corr(i, j):
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.where((squares[i] > 0.0) & (squares[j] > 0.0),
                                total(centred[i], centred[j]) / np.sqrt(squares[i] * squares[j]), np.nan)

        rho = corr(0, 1)
        thin = names < self.min_names
        if self.control is not None:
            xz, yz = corr(0, 2), corr(1, 2)
            with np.errstate(invalid="ignore"):
                residual = (1.0 - xz * xz) * (1.0 - yz * yz)
                clear = residual > _CROSS_SECTION_OWNER_SPREAD
                partial = np.clip((rho - xz * yz) / np.sqrt(np.where(clear, residual, 1.0)), -1.0, 1.0)
                near = np.flatnonzero((residual > 0.0) & ~clear & np.isfinite(rho) & ~thin)
            rho = np.where(clear, partial, np.nan)
            if len(near):
                hole = np.zeros(len(slot), dtype=bool)
                hole[holes] = True
                rows = [self.order[slot[first[t]:first[t + 1]][~hole[first[t]:first[t + 1]]]] for t in near.tolist()]
                rho[near] = self._owner(rows)
        rho[thin] = np.nan
        return rho

    def _owner(self, tasks):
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

    def _dated(self, rho):
        """Return each date's mean over its finite cross-sections, summed in cell order, and whether it has one."""
        import numpy as np

        ok = np.isfinite(rho)
        total = np.bincount(self.cell_date[ok], weights=rho[ok], minlength=self.dates)
        count = np.bincount(self.cell_date[ok], minlength=self.dates)
        with np.errstate(divide="ignore", invalid="ignore"):
            return total / count, count > 0

    @staticmethod
    def _mean(means, seen):
        """Average the dates that have a finite cross-section equally (NaN when none has)."""
        return float(means[seen].mean()) if seen.any() else math.nan

    def value(self):
        """Return the full-scope estimate."""
        return self._mean(self.means, self.seen)

    def delete(self, rows):
        """Return the estimate recomputed without ``rows`` (state row indices)."""
        return self.deletions([rows])[0]

    def deletions(self, groups):
        """Return the estimate after each deletion, re-ranking only the cross-sections a deletion touches.

        Each (deletion, touched cross-section) pair is that cross-section less the deleted rows. A pair left
        below the minimum names is skipped unranked, as the owner skips it. A pair removing one row repeats
        across dimensions (a symbol's deletion and each (expiry, symbol)'s remove the same row from a cell),
        so its rho is kept per slot for the estimator's lifetime.
        """
        import numpy as np

        if not len(groups):
            return []
        n, cells = len(self.rows), len(self.rho)
        asked = np.concatenate([np.asarray(rows, dtype=int).reshape(-1) for rows in groups])
        drop = np.searchsorted(self.rows, asked)
        inside = drop < n
        if not inside.all() or (self.rows[drop[inside]] != asked[inside]).any():
            raise ValueError("a deletion names a row outside the estimator's scope")
        if not n:
            return [math.nan] * len(groups)
        unique =np.unique(np.repeat(np.arange(len(groups)), [len(rows) for rows in groups]) * n + drop)
        group, position = unique // n, unique % n
        slot = self.slot[position]
        pairs, pair = np.unique(group * cells + self.cell[position], return_inverse=True)
        pair = pair.reshape(-1)
        removed = np.bincount(pair, minlength=len(pairs))
        left = self.usable[pairs % cells] - np.bincount(pair, weights=self.finite[slot], minlength=len(pairs))
        new = np.full(len(pairs), np.nan)
        lone = np.zeros(len(pairs), dtype=int)
        lone[pair] = slot
        single = (removed == 1) & (left >= self.min_names)
        fresh = np.unique(lone[single & ~self.known[lone]])
        if len(fresh):
            self.single[fresh] = self._rhos(self.cell[self.order[fresh]], np.arange(len(fresh)), fresh)
            self.known[fresh] = True
        new[single] = self.single[lone[single]]
        multi = np.flatnonzero((removed > 1) & (left >= self.min_names))
        if len(multi):
            task = np.full(len(pairs), -1)
            task[multi] = np.arange(len(multi))
            hit = task[pair] >= 0
            new[multi] = self._rhos(pairs[multi] % cells, task[pair][hit], slot[hit])
        return self._aggregates(pairs, new, len(groups))

    def _aggregates(self, pairs, new, count):
        """Return the estimate of each of ``count`` deletions, given each touched (deletion, cell) pair's rho.

        ``pairs`` are sorted keys ``deletion * cells + cell``. Each (deletion, date) touched is re-summed over all
        the date's cells in cell order, the order :meth:`_dated` sums in, so the estimate is the one a fresh
        estimator over the remaining rows gives; at most :data:`_CROSS_SECTION_BATCH` cells per pass.
        """
        import numpy as np

        cells, dates = len(self.rho), self.dates
        touched = np.unique(pairs // cells * dates + self.cell_date[pairs % cells])
        day = touched % dates
        size = self.date_start[day + 1] - self.date_start[day]
        offset = np.concatenate([[0], np.cumsum(size)]).astype(int)
        bounds = np.searchsorted(touched // dates, np.arange(count + 1))
        out = []
        lo = 0
        while lo < count:
            hi = lo + 1
            while hi < count and offset[bounds[hi + 1]] - offset[bounds[lo]] <= _CROSS_SECTION_BATCH:
                hi += 1
            a, b = bounds[lo], bounds[hi]
            which = np.repeat(np.arange(b - a), size[a:b])
            place = np.arange(offset[b] - offset[a]) + np.repeat(self.date_start[day[a:b]] - offset[a:b] + offset[a],
                                                                 size[a:b])
            member = self.date_cells[place]
            value = self.rho[member]
            key = np.repeat(touched[a:b] // dates, size[a:b]) * cells + member
            at = np.minimum(np.searchsorted(pairs, key), max(len(pairs) - 1, 0))
            hit = pairs[at] == key if len(pairs) else np.zeros(len(key), dtype=bool)
            value[hit] = new[at[hit]]
            ok = np.isfinite(value)
            total = np.bincount(which[ok], weights=value[ok], minlength=b - a)
            tally = np.bincount(which[ok], minlength=b - a)
            with np.errstate(divide="ignore", invalid="ignore"):
                mean = total / tally
            for g in range(lo, hi):
                means, seen = self.means.copy(), self.seen.copy()
                part = slice(bounds[g] - a, bounds[g + 1] - a)
                means[day[bounds[g]:bounds[g + 1]]] = mean[part]
                seen[day[bounds[g]:bounds[g + 1]]] = tally[part] > 0
                out.append(self._mean(means, seen))
            lo = hi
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
        sparse = np.diff(self.start) < self.min_names
        return {"cross_sections": int(ok.sum()), "cross_sections_seen": len(self.rho),
                "excluded_sparse": int(sparse.sum()), "excluded_undefined": int((~ok & ~sparse).sum()),
                "dates": int(len(np.unique(self.cell_date[ok]))),
                "min_names": self.min_names,
                "aggregation": "mean over horizons within each quote date, then dates equally"}


#: Most PITs handed to one batched pass of :meth:`_BerkowitzEstimator._tests` (bounds deletion memory).
_BERKOWITZ_BATCH = 1_000_000

#: A sequence whose centred lag sum of squares, or residual sum of squares, is at most this share of its raw
#: sum of squares sits near one of BerkowitzTest's degeneracy checks; the owner itself decides it.
_BERKOWITZ_OWNER_RTOL = 1e-6



class _BerkowitzEstimator(_DeletionEstimator):
    """Berkowitz LR per chronological (symbol, horizon) sequence; the statistic is their mean over sequences.

    :class:`~dskit.pipeline.distribution_scores.BerkowitzTest` owns the statistic. Here it is computed for
    many sequences at once: the owner's normal transform once per row, then its AR(1) fit and likelihood
    ratio with the same formulas as per-sequence sums. Deletions downdate high/low raw lag moments,
    subtract touched pairs and add bridges over deleted runs. Uncertain individual sequences go to the
    literal owner. Tests pin agreement and refusal reasons, including cancellation after a large deletion.
    """

    #: Reason per code; code 0 is a defined statistic.
    _REASONS = (None, "boundary_pit", "too_few_pits", "degenerate_fit")

    def __init__(self, state, scope, pit):
        import numpy as np
        from statistics import NormalDist

        from dskit.pipeline.distribution_scores import BerkowitzTest

        self.test = BerkowitzTest()
        rows = scope.rows
        self.rows = rows
        _, self.sequence = np.unique(state.codes["sequence"][rows], return_inverse=True)
        self.sequence = self.sequence.reshape(-1)
        order = np.lexsort((state.codes["date"][rows], self.sequence))
        self.rank = np.empty(len(rows), dtype=int)
        self.rank[order] = np.arange(len(rows))
        # Every per-row array below is in rank order: by sequence, then chronologically within it.
        self.pit = pit[rows][order]
        self.boundary = (self.pit <= 0.0) | (self.pit >= 1.0)
        self.z = np.full(len(rows), np.nan)
        inverse = NormalDist().inv_cdf
        self.z[~self.boundary] = [inverse(u) for u in self.pit[~self.boundary].tolist()]
        segment = self.sequence[order]
        count = int(segment[-1] + 1) if len(rows) else 0
        self.start = np.searchsorted(segment, np.arange(count + 1))
        self.stat, self.reason = self._tests(np.arange(len(rows)), segment, count)
        self._z_finite = np.nan_to_num(self.z)
        self._boundary_count = np.bincount(segment[self.boundary], minlength=count)
        edges = np.flatnonzero(segment[1:] == segment[:-1])
        self._lag_sums = self._pair_sums(edges, edges + 1, segment[edges], count)

    @staticmethod
    def _group_sum(values, task, count):
        """Accurately sum contiguous task groups."""
        import numpy as np

        out = np.zeros(count)
        if not len(task):
            return out
        starts = np.r_[0, np.flatnonzero(task[1:] != task[:-1]) + 1]
        ends = np.r_[starts[1:], len(task)]
        for start, end in zip(starts, ends):
            out[task[start]] = math.fsum(values[start:end])
        return out

    @staticmethod
    def _two_sum(a, b):
        """Return a binary64 sum and its error under round-to-nearest."""
        total = a + b
        delta = total - a
        return total, (a - (total - delta)) + (b - delta)

    def _pair_sums(self, left, right, task, count):
        """Return high and low parts of six raw moments per contiguous task."""
        import itertools
        import numpy as np

        x, y = self._z_finite[left], self._z_finite[right]
        terms = np.asarray((x, y, x*x, y*y, x*y, -.5*(y*y + math.log(2*math.pi))))
        out = np.zeros((2, 6, count))
        if not len(task):
            return out
        starts = np.r_[0, np.flatnonzero(task[1:] != task[:-1]) + 1]
        ends = np.r_[starts[1:], len(task)]
        short = ends - starts <= 4
        selected = starts[short]
        sizes = (ends - starts)[short]
        high = np.zeros((6, len(selected)))
        low = np.zeros_like(high)
        for i in range(4):
            present = sizes > i
            values = np.zeros_like(high)
            values[:, present] = terms[:, selected[present] + i]
            high, error = self._two_sum(high, values)
            low += error
        high, error = self._two_sum(high, low)
        out[0, :, task[selected]] = high.T
        out[1, :, task[selected]] = error.T
        for start, end in zip(starts[~short], ends[~short]):
            for j in range(6):
                values = terms[j, start:end]
                high = math.fsum(values)
                out[0, j, task[start]] = high
                out[1, j, task[start]] = math.fsum(itertools.chain(values, [-high]))
        return out

    def _tests(self, index, segment, count):
        """Return ``(statistic, reason code)`` per sequence; ``index`` holds ranks in order, ``segment`` each's."""
        import numpy as np

        pits = np.bincount(segment, minlength=count)
        boundary = np.bincount(segment[self.boundary[index]], minlength=count) > 0
        reason = np.where(boundary, 1, np.where(pits < self.test.MIN_PITS, 2, 0))
        stat = np.full(count, math.nan)
        live = np.flatnonzero(reason == 0)
        if not len(live):
            return stat, reason
        z = self.z[index]
        lag = (segment[1:] == segment[:-1]) & (reason[segment[1:]] == 0)
        stat[live], clear = self._fits(z[:-1][lag], z[1:][lag], pits[live] - 1)
        bounds = np.searchsorted(segment, np.arange(count + 1))
        for p in live[~clear].tolist():
            owner = self.test.evaluate(self.pit[index[bounds[p]:bounds[p + 1]]].tolist())["statistic"]
            stat[p] = math.nan if owner is None else owner
            reason[p] = 3 if owner is None else 0
        return stat, reason

    @staticmethod
    def _fits(x, y, n):
        """Return the owner's statistic per run of ``n`` lag pairs ``(x, y)``, and whether each fit is clear."""
        import numpy as np

        task = np.repeat(np.arange(len(n)), n)
        total = lambda w: _BerkowitzEstimator._group_sum(w, task, len(n))  # noqa: E731
        each = lambda v: np.repeat(v, n)  # noqa: E731
        pairs = n.astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            mx, my = total(x) / pairs, total(y) / pairs
            dx = x - each(mx)
            sxx = total(dx * dx)
            rho = total(dx * (y - each(my))) / sxx
            c = my - rho * mx
            rss = total((y - each(c) - each(rho) * x) ** 2)
            loglik = np.asarray([-0.5 * float(k) * (math.log(2 * math.pi * float(v/k)) + 1.0)
                                 if v > 0 else math.nan for k, v in zip(pairs, rss)])
            restricted = total(-0.5*(y*y + math.log(2*math.pi)))
            stat = np.maximum(0.0, -2.0 * (restricted - loglik))
            yy = total(y*y)
            clear = ((sxx > _BERKOWITZ_OWNER_RTOL * (sxx + pairs * mx * mx)) &
                     (rss > _BERKOWITZ_OWNER_RTOL * yy) &
                     _BerkowitzEstimator._likelihood_clear(pairs, stat, restricted, loglik, yy, sxx, rss))
        return stat, clear

    @staticmethod
    def _likelihood_clear(n, statistic, restricted, loglik, scale, sxx, rss):
        """Screen cancellation with a conservative floating-point error estimate."""
        import numpy as np

        eps = np.finfo(float).eps
        budget = 8*eps*(np.abs(restricted) + np.abs(loglik))
        return budget < 1e-9*np.maximum(1, np.abs(statistic))

    @staticmethod
    def _mean(stat):
        """Return the mean statistic over defined sequences (NaN marks an undefined one)."""
        import numpy as np

        values = stat[~np.isnan(stat)]
        return float(values.mean()) if len(values) else math.nan

    def value(self):
        """Return the full-scope estimate."""
        return self._mean(self.stat)

    def delete(self, rows):
        """Return the estimate recomputed without ``rows`` (state row indices)."""
        return self.deletions([rows])[0]

    def deletions(self, groups):
        """Downdate touched lag moments; reconstruct numerically uncertain deletions."""
        import numpy as np

        if not len(groups):
            return []
        nrows, count = len(self.rows), len(self.stat)
        flat = np.concatenate([np.asarray(rows, dtype=int) for rows in groups])
        if not len(flat):
            return [self.value()]*len(groups)
        drop = np.searchsorted(self.rows, flat)
        if (drop >= nrows).any() or not np.array_equal(self.rows[drop], flat):
            raise ValueError("deleted row outside the estimator's scope")
        group = np.repeat(np.arange(len(groups)), [len(rows) for rows in groups])
        # Deleting the same row twice still deletes it only once.
        holes = np.unique(group*nrows + self.rank[drop])
        rank = holes % nrows
        sequence = np.searchsorted(self.start[1:], rank, side="right")
        pairs, task = np.unique((holes // nrows)*count + sequence, return_inverse=True)
        seq = pairs % count
        tasks = len(pairs)
        # Every original edge touching a hole is subtracted exactly once.
        edges = np.unique(np.r_[task[rank > self.start[sequence]]*nrows +
                                rank[rank > self.start[sequence]] - 1,
                                task[rank + 1 < self.start[sequence + 1]]*nrows +
                                rank[rank + 1 < self.start[sequence + 1]]])
        etask, left = edges // nrows, edges % nrows
        removed = self._pair_sums(left, left + 1, etask, tasks)
        # Reconnect the surviving neighbours of each maximal run of holes.
        first = np.r_[True, (task[1:] != task[:-1]) | (rank[1:] != rank[:-1] + 1)]
        last = np.r_[(task[1:] != task[:-1]) | (rank[1:] != rank[:-1] + 1), True]
        bridge_task, left, right = task[first], rank[first] - 1, rank[last] + 1
        live_bridge = ((left >= self.start[seq[bridge_task]]) &
                       (right < self.start[seq[bridge_task] + 1]))
        bridge_task, left, right = bridge_task[live_bridge], left[live_bridge], right[live_bridge]
        added = self._pair_sums(left, right, bridge_task, tasks)
        base = self._lag_sums[:, :, seq]
        # Six-part sums use error-free transforms across all tasks; the trail
        # tracks low-part rounding for the restricted likelihood interval.
        high = np.zeros((6, tasks))
        trail = np.zeros_like(high)
        for part in (base[0], base[1], -removed[0], -removed[1], added[0], added[1]):
            high, error = self._two_sum(high, part)
            trail += error
        totals, remainder = self._two_sum(high, trail)
        pits = np.diff(self.start)[seq] - np.bincount(task, minlength=tasks)
        boundary = self._boundary_count[seq] - np.bincount(
            task, weights=self.boundary[rank], minlength=tasks)
        live = (pits >= self.test.MIN_PITS) & (boundary == 0)
        n = pits - 1
        x, y, xx, yy, xy, restricted = totals
        unit = 2.0**-53
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            mx, my = x/n, y/n
            v, w, cov = xx-x*mx, yy-y*my, xy-mx*y
            rho = cov/v
            c = my-rho*mx
            rss = w-rho*cov
            xscale = base[0, 2] + removed[0, 2] + added[0, 2]
            yscale = base[0, 3] + removed[0, 3] + added[0, 3]
            # Empirical binary64 allowance split by raw moment rounding,
            # centering/slope, literal residual rounding and coefficient error.
            # It is not a formal bound; unclear cases go to the owner.
            a, d, r = np.abs(mx), np.abs(my), np.abs(rho)
            magnitude = np.sqrt(yscale) + np.sqrt(n)*np.abs(c) + r*np.sqrt(xscale)
            centre = (n*d*d + 2*r*(np.sqrt(xscale*yscale) + n*a*d) +
                      r*r*(xscale + n*a*a))
            bound = (unit*(3*yscale + rss + 8*centre) +
                     2*unit*np.sqrt(rss)*(magnitude + np.sqrt(rss)) +
                     2*unit*rss + (16*unit)**2*xscale*yscale/v)
            below = np.nextafter(restricted, -np.inf)
            above = np.nextafter(restricted, np.inf)
            err = (16*unit*(np.abs(base[1, 5]) + np.abs(removed[1, 5]) +
                            np.abs(added[1, 5]) + np.abs(trail[5]) + np.abs(remainder[5])) +
                   8*np.nextafter(0., 1.))
            rlo = np.where(remainder[5]-err > -.5*(restricted-below), restricted, below)
            rhi = np.where(remainder[5]+err < .5*(above-restricted), restricted, above)
            def likelihood(q, r):
                arg = 2*math.pi*(q/n)
                logs = np.fromiter((math.log(float(v)) if v > 0 and math.isfinite(v) else math.nan
                                    for v in arg), dtype=float, count=tasks)
                return np.maximum(0., -2*(r-(-.5*n*(logs+1.))))
            statistic = likelihood(rss, restricted)
            low, upper = likelihood(rss+bound, rhi), likelihood(rss-bound, rlo)
            valid = (np.isfinite(statistic) & np.isfinite(low) & np.isfinite(upper) &
                     (low <= upper) & (v > 16*unit*xscale) & (w > 0) & (rss > bound))
            tolerance = 1e-9*np.maximum(1., low)
            clear = valid & (np.maximum(np.abs(statistic-low), np.abs(upper-statistic)) < tolerance)
            # Keep the original result when clear. Otherwise a midpoint may
            # represent the whole interval within the same strict tolerance.
            middle = low + (upper-low)/2
            radius = np.nextafter(np.maximum(middle-low, upper-middle), np.inf)
            safe_tolerance = np.nextafter(tolerance, -np.inf)
            midpoint_clear = (valid & ~clear & np.isfinite(middle) &
                              (middle >= low) & (middle <= upper) & (radius < safe_tolerance))
            statistic = np.where(midpoint_clear, middle, statistic)
            clear |= midpoint_clear
        new = np.where(live, statistic, np.nan)
        # Visit only each uncertain task's chronological sequence. A refusal by
        # the numerical owner removes that sequence from the group mean.
        for t in np.flatnonzero(live & ~clear):
            mask = (task == t)
            start, end = self.start[seq[t]:seq[t]+2]
            keep = np.ones(end-start, dtype=bool)
            keep[rank[mask]-start] = False
            owner = self.test.evaluate(self.pit[start:end][keep].tolist())["statistic"]
            new[t] = math.nan if owner is None else owner
        bounds = np.searchsorted(pairs // count, np.arange(len(groups) + 1))
        out = []
        for g in range(len(groups)):
            values = self.stat.copy()
            values[seq[bounds[g]:bounds[g + 1]]] = new[bounds[g]:bounds[g + 1]]
            out.append(self._mean(values))
        return out

    def _rebuilt_deletions(self, groups):
        """Return the estimate after each deletion, re-testing every touched sequence in batched passes.

        Each (deletion, touched sequence) pair is that sequence's chronological rows less the deleted ones;
        the pairs are laid end to end (``offset``), at most :data:`_BERKOWITZ_BATCH` rows per pass of
        :meth:`_tests`, and ``holes`` are the deleted rows' places in that layout.
        """
        import numpy as np

        if not len(groups):
            return []
        count = len(self.stat)
        drop = np.searchsorted(self.rows, np.concatenate([np.asarray(rows, dtype=int) for rows in groups]))
        key = np.repeat(np.arange(len(groups)), [len(rows) for rows in groups]) * count + self.sequence[drop]
        pairs = np.unique(key)
        seq = pairs % count
        length = self.start[seq + 1] - self.start[seq]
        offset = np.concatenate([[0], np.cumsum(length)])
        holes = np.sort(offset[np.searchsorted(pairs, key)] + self.rank[drop] - self.start[self.sequence[drop]])
        new = np.empty(len(pairs))
        lo = 0
        while lo < len(pairs):
            hi = max(lo + 1, int(np.searchsorted(offset, offset[lo] + _BERKOWITZ_BATCH, side="right")) - 1)
            size = length[lo:hi]
            segment = np.repeat(np.arange(hi - lo), size)
            rank = np.arange(offset[lo], offset[hi]) + np.repeat(self.start[seq[lo:hi]] - offset[lo:hi], size)
            keep = np.ones(len(rank), dtype=bool)
            a, b = np.searchsorted(holes, [offset[lo], offset[hi]])
            keep[holes[a:b] - offset[lo]] = False
            new[lo:hi] = self._tests(rank[keep], segment[keep], hi - lo)[0]
            lo = hi
        first = np.searchsorted(pairs // count, np.arange(len(groups) + 1))
        out = []
        for g in range(len(groups)):
            stat = self.stat.copy()
            stat[seq[first[g]:first[g + 1]]] = new[first[g]:first[g + 1]]
            out.append(self._mean(stat))
        return out

    def details(self):
        """Return the sequence census and the reference-law caveat."""
        reasons = {}
        for code in self.reason.tolist():
            if code:
                reasons[self._REASONS[code]] = reasons.get(self._REASONS[code], 0) + 1
        return {"sequences": len(self.reason), "defined": int((self.reason == 0).sum()),
                "undefined": reasons, "boundary_pits": int(self.boundary.sum()),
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
            boot = _MonthBootstrap.unavailable("unavailable by construction: whole-month resampling would "
                                               "break the chronological lag pairs the statistic is built on")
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


# =========================================================================================== eligibility layer

#: Result status of a stage, a roster or a selection that a person must look at before anything proceeds.
STOPPED = "stopped_for_owner"


def _identity_key(value):
    """Return one identity key as a tuple of strings (a non-empty list or tuple of values)."""
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("an identity key must be a non-empty list or tuple of values")
    return tuple(str(v) for v in value)


def _identity_keys(values, label):
    """Return the set of identity keys in ``values``, refusing a repeated key."""
    keys = [_identity_key(v) for v in values]
    found = set(keys)
    if len(found) != len(keys):
        raise ValueError(f"{label} repeat an identity key")
    return found


def _names(value, label, allow_empty=False):
    """Return ``value`` as a list of distinct non-empty strings, or raise naming ``label``."""
    if (not isinstance(value, (list, tuple)) or (not value and not allow_empty)
            or not all(_is_name(v) for v in value) or len(set(value)) != len(value)):
        raise ValueError(f"{label} must be a {'' if allow_empty else 'non-empty '}list of distinct names")
    return list(value)


def _count(value):
    """Whether ``value`` is an exact builtin integer of at least one."""
    return type(value) is int and value >= 1


def _exact_keys(problems, spec, label, params, optional=()):
    """Append the problems of a mapping whose keys must be ``params`` (``optional`` may be absent)."""
    if not isinstance(spec, dict):
        problems.append(f"{label} must be a mapping")
        return False
    unknown = sorted(set(spec) - set(params))
    missing = sorted(set(params) - set(optional) - set(spec))
    if unknown:
        problems.append(f"{label}: unknown parameter(s) {unknown}")
    if missing:
        problems.append(f"{label}: missing parameter(s) {missing}")
    return not unknown and not missing


class ReferenceInventory:
    """Which declared references exist in which scored units of one window, frozen and hashed.

    A required reference is never indeterminate: missing in any scored unit, it makes the sign gates
    ``unavailable``. An optional reference gates only if it exists in EVERY scored unit; otherwise it is
    ``indeterminate`` for the whole window, with the units it lacks as the reason, and does not gate.

    Parameters
    ----------
    units : list of str
        The window's scored units (each a value of the stage's unit column: years, quarters).
    regimes : list of str
        The declared regimes (each a value of the stage's regime column).
    required, optional : list of str
        The declared reference curve names; disjoint.
    available : dict
        Every declared reference to the list of scored units in which its pinned, causal artifact exists.

    Examples
    --------
    An optional reference built in three of four years is indeterminate::

        inventory = ReferenceInventory(units=["2020", "2021", "2022", "2023"], regimes=["s0", "s1"],
                                       required=["market"], optional=["recalibrated"],
                                       available={"market": ["2020", "2021", "2022", "2023"],
                                                  "recalibrated": ["2021", "2022", "2023"]})
        inventory.complete
        # -> ('market',)
    """

    __slots__ = ("_obj", "_digest", "_sealed")

    def __setattr__(self, name, value):
        """Set construction state once and refuse later mutation."""
        if getattr(self, "_sealed", False):
            raise AttributeError("ReferenceInventory is immutable")
        object.__setattr__(self, name, value)

    def __init__(self, *, units, regimes, required, optional, available):
        from dskit.pipeline.base import value_hash

        strings = lambda v: [str(x) for x in v] if isinstance(v, (list, tuple)) else v  # noqa: E731
        units = sorted(_names(strings(units), "units"))
        regimes = sorted(_names(strings(regimes), "regimes"))
        required = _names(required, "required references")
        optional = _names(optional, "optional references", allow_empty=True)
        if set(required) & set(optional):
            raise ValueError("required and optional references must be disjoint")
        if not isinstance(available, dict) or set(available) != set(required + optional):
            raise ValueError("available must list every declared reference (and nothing else) with its units")
        present = {}
        for name in required + optional:
            where = [str(u) for u in available[name]] if isinstance(available[name], (list, tuple)) else None
            if where is None or len(set(where)) != len(where) or not set(where) <= set(units):
                raise ValueError(f"available[{name!r}] must be distinct scored units")
            present[name] = sorted(where)
        self._obj = {"units": units, "regimes": regimes, "required": required, "optional": optional,
                     "available": present}
        self._digest = value_hash(self._obj)
        self._sealed = True

    @property
    def units(self):
        """Return the scored units, sorted."""
        return tuple(self._obj["units"])

    @property
    def regimes(self):
        """Return the declared regimes, sorted."""
        return tuple(self._obj["regimes"])

    @property
    def required(self):
        """Return the required references, in declared order."""
        return tuple(self._obj["required"])

    @property
    def optional(self):
        """Return the optional references, in declared order."""
        return tuple(self._obj["optional"])

    def _absent(self, name):
        """Return the scored units in which ``name`` does not exist."""
        return sorted(set(self._obj["units"]) - set(self._obj["available"][name]))

    @property
    def complete(self):
        """Return the references that exist in every scored unit: required first, declared order."""
        return tuple(n for n in self.required + self.optional if not self._absent(n))

    @property
    def missing_required(self):
        """Return ``{required reference: units it lacks}`` for every required reference with a gap."""
        return {n: self._absent(n) for n in self.required if self._absent(n)}

    @property
    def indeterminate(self):
        """Return ``{optional reference: reason}`` for every optional reference absent in some unit."""
        return {n: f"absent in scored unit(s) {self._absent(n)}: indeterminate for the window, does not gate"
                for n in self.optional if self._absent(n)}

    @property
    def digest(self):
        """Return the canonical value hash of the inventory."""
        return self._digest

    def to_obj(self):
        """Return the inventory as plain JSON data."""
        import copy

        return copy.deepcopy(self._obj)


class FrozenRoster:
    """The comparison roster of one stage, frozen with its reference inventory before any score is read.

    Built by :meth:`ComparisonRoster.freeze`; immutable. ``digest`` binds the roster's identity keys, the
    coverage decision and the reference inventory; :meth:`StageEvaluation.evaluate` refuses a roster whose
    digest is not the one the caller recorded, or whose contents no longer hash to it.

    Parameters
    ----------
    keys : iterable of tuple
        The roster's identity keys (tuples of strings).
    base_rows : int
        How many base rows the coverage shares are taken of.
    coverage : list of dict
        Per candidate: ``candidate``, ``base_rows_forecast``, ``share``, ``eligible``.
    floors : dict
        The roster configuration that decided coverage and the stop.
    inventory : ReferenceInventory
        The window's reference inventory.
    status, reason : str, str or None
        ``"ok"``, or ``"stopped_for_owner"`` with the reason.

    Examples
    --------
    A roster always comes from a freeze::

        roster = ComparisonRoster({"min_share_of_base_rows": 0.5, "min_roster_share": 0.5}).freeze(
            [("k1",), ("k2",)], {"cand": [("k1",), ("k2",)]}, inventory)
        roster.share
        # -> 1.0
    """

    __slots__ = ("_keys", "_key_set", "_base_rows", "_coverage", "_floors", "_inventory", "_status",
                 "_reason", "_roster_hash", "_digest", "_sealed")

    def __setattr__(self, name, value):
        """Set construction state once and refuse later mutation."""
        if getattr(self, "_sealed", False):
            raise AttributeError("FrozenRoster is immutable")
        object.__setattr__(self, name, value)

    def __init__(self, *, keys, base_rows, coverage, floors, inventory, status, reason):
        import copy

        if type(inventory) is not ReferenceInventory:
            raise TypeError("inventory must be an exact ReferenceInventory")
        self._keys = tuple(sorted(_identity_key(k) for k in keys))
        self._key_set = frozenset(self._keys)
        self._base_rows = int(base_rows)
        self._coverage = tuple(dict(c) for c in coverage)
        self._floors = copy.deepcopy(floors)
        self._inventory = inventory
        self._status, self._reason = status, reason
        self._roster_hash = self._hash_keys()
        self._digest = self._hash_all()
        self._sealed = True

    def _hash_keys(self):
        """Return the canonical hash of the sorted identity keys."""
        from dskit.pipeline.base import value_hash

        return value_hash({"identity_keys": [list(k) for k in self._keys]})

    def _hash_all(self):
        """Return the canonical hash binding keys, coverage, floors, status and inventory."""
        from dskit.pipeline.base import value_hash

        return value_hash({"roster_hash": self._roster_hash, "inventory_hash": self._inventory.digest,
                           "coverage": [dict(c) for c in self._coverage], "floors": self._floors,
                           "base_rows": self._base_rows, "status": self._status, "reason": self._reason})

    def verify(self, digest):
        """Refuse unless the roster still hashes to itself and to the ``digest`` the caller recorded.

        Parameters
        ----------
        digest : str
            The roster digest recorded when the roster was frozen.

        Raises
        ------
        ValueError
            When the contents no longer hash to the stored digests, or ``digest`` differs.
        """
        if self._hash_keys() != self._roster_hash or self._hash_all() != self._digest:
            raise ValueError("frozen roster contents no longer match their digest")
        if digest != self._digest:
            raise ValueError("roster digest does not match the recorded digest: re-freeze, never re-use")

    keys = property(lambda self: self._keys, doc="The sorted identity keys.")
    key_set = property(lambda self: self._key_set, doc="The identity keys as a frozenset.")
    base_rows = property(lambda self: self._base_rows, doc="How many base rows the shares are of.")
    coverage = property(lambda self: tuple(dict(c) for c in self._coverage), doc="Per-candidate coverage.")
    inventory = property(lambda self: self._inventory, doc="The frozen ReferenceInventory.")
    status = property(lambda self: self._status, doc="'ok' or 'stopped_for_owner'.")
    reason = property(lambda self: self._reason, doc="Why the roster stopped, or None.")
    roster_hash = property(lambda self: self._roster_hash, doc="Hash of the sorted identity keys.")
    inventory_hash = property(lambda self: self._inventory.digest, doc="Hash of the reference inventory.")
    digest = property(lambda self: self._digest, doc="Hash binding roster, coverage and inventory.")

    @property
    def eligible(self):
        """Return the coverage-eligible candidates, sorted."""
        return tuple(c["candidate"] for c in self._coverage if c["eligible"])

    @property
    def share(self):
        """Return the roster's share of the base rows."""
        return len(self._keys) / self._base_rows

    def to_obj(self):
        """Return the roster's identity as plain data (hashes, counts, coverage; not the keys)."""
        return {"roster_hash": self._roster_hash, "inventory_hash": self.inventory_hash, "digest": self._digest,
                "rows": len(self._keys), "base_rows": self._base_rows, "share": self.share,
                "coverage": [dict(c) for c in self._coverage], "floors": dict(self._floors),
                "status": self._status, "reason": self._reason}


class ComparisonRoster:
    """Coverage eligibility and the comparison roster of one stage, decided from row identities alone.

    A candidate is coverage-eligible when it forecasts at least ``min_share_of_base_rows`` of the base rows
    (inclusive); an ineligible one is listed with its share and leaves the intersection, never shrinking it.
    The roster is the intersection of the eligible candidates' base rows. Its share of the base rows below
    ``min_roster_share`` stops the stage for the owner. When candidates from different rosters meet, freeze
    again on the union of their candidates: everything downstream is recomputed from per-row forecasts.

    Parameters
    ----------
    config : dict
        ``min_share_of_base_rows`` and ``min_roster_share`` (numbers in (0, 1]); optional ``notes``.
        Unknown keys refuse.

    Examples
    --------
    Freeze the roster of two candidates over four base rows::

        roster = ComparisonRoster({"min_share_of_base_rows": 0.5, "min_roster_share": 0.5}).freeze(
            [("k1",), ("k2",), ("k3",), ("k4",)],
            {"a": [("k1",), ("k2",), ("k3",)], "b": [("k2",), ("k3",), ("k4",)]}, inventory)
        roster.keys
        # -> (('k2',), ('k3',))
    """

    _PARAMS = ("min_roster_share", "min_share_of_base_rows", "notes")
    _OPTIONAL = ("notes",)

    def __init__(self, config):
        problems = self.validate_params(config)
        if problems:
            raise ValueError("; ".join(problems))
        self.config = {k: config[k] for k in self._PARAMS if k in config and k != "notes"}

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The roster configuration.

        Returns
        -------
        list of str
            One message per problem.
        """
        problems = []
        if not _exact_keys(problems, params, "roster", cls._PARAMS, cls._OPTIONAL):
            return problems
        for key in ("min_roster_share", "min_share_of_base_rows"):
            if not (number_ok(params[key]) and 0.0 < params[key] <= 1.0):
                problems.append(f"{key} must be a number in (0, 1]")
        return problems

    def freeze(self, base_keys, candidate_keys, inventory):
        """Decide coverage, intersect, and freeze the roster with ``inventory``.

        Parameters
        ----------
        base_keys : iterable
            Identity keys (lists or tuples of values) of the stage's base rows.
        candidate_keys : dict
            Candidate name to the identity keys it forecasts (keys outside the base rows are not counted).
        inventory : ReferenceInventory
            The window's reference inventory, frozen into the roster.

        Returns
        -------
        FrozenRoster
            Status ``"ok"``, or ``"stopped_for_owner"`` when no candidate covers the floor or the roster's
            share of the base rows is below ``min_roster_share``.

        Raises
        ------
        ValueError
            On an empty base, a repeated key, or a malformed candidate mapping.
        """
        base = _identity_keys(base_keys, "base rows")
        if not base:
            raise ValueError("the stage has no base rows")
        if not isinstance(candidate_keys, dict) or not candidate_keys:
            raise ValueError("candidate_keys must map at least one candidate name to its identity keys")
        floor = self.config["min_share_of_base_rows"]
        coverage, roster = [], set(base)
        for name in sorted(candidate_keys):
            if not _is_name(name):
                raise ValueError("candidate names must be non-empty strings")
            rows = _identity_keys(candidate_keys[name], f"candidate {name!r} keys") & base
            share = len(rows) / len(base)
            eligible = share >= floor
            coverage.append({"candidate": name, "base_rows_forecast": len(rows), "share": share,
                             "eligible": eligible})
            if eligible:
                roster &= rows
        status, reason = "ok", None
        if not any(c["eligible"] for c in coverage):
            roster = set()
            status, reason = STOPPED, f"no candidate forecasts min_share_of_base_rows {floor} of the base rows"
        elif len(roster) / len(base) < self.config["min_roster_share"]:
            status = STOPPED
            reason = (f"roster share {len(roster) / len(base)} of the base rows is below min_roster_share "
                      f"{self.config['min_roster_share']}")
        return FrozenRoster(keys=roster, base_rows=len(base), coverage=coverage, floors=self.config,
                            inventory=inventory, status=status, reason=reason)


# ------------------------------------------------------------------------------------------- D2 gates


class _TableIndex:
    """The ``all``-scope rows of a GridCDFMetrics table, keyed by (metric, curve, reference, component)."""

    def __init__(self, table):
        self.rows = {}
        for row in table[table["stratum"] == "all"].to_dict("records"):
            key = (row["metric"], self._plain(row["curve"]), self._plain(row["reference"]),
                   self._plain(row.get("component")))
            if key in self.rows:
                raise ValueError(f"the metric table holds two all-scope rows for {key}")
            self.rows[key] = row

    @staticmethod
    def _plain(value):
        """Return ``value`` with pandas' missing markers as None."""
        return None if value is None or (isinstance(value, float) and math.isnan(value)) else value

    def get(self, metric, curve, reference=None, component=None):
        """Return the row, or None."""
        return self.rows.get((metric, curve, reference, component))

    def value(self, metric, curve, reference=None, component=None):
        """Return the row's finite point estimate, or None when absent or unavailable."""
        row = self.get(metric, curve, reference, component)
        if row is None or row.get("status") != "ok":
            return None
        value = self._plain(row.get("value"))
        return float(value) if value is not None and math.isfinite(value) else None


class _Comparison(ABC):
    """One gate condition's test of a point estimate."""

    @classmethod
    @abstractmethod
    def problems(cls, argument):
        """Return the problems with the condition's argument."""

    def __init__(self, argument):
        self.argument = argument

    @abstractmethod
    def judge(self, value, index, condition):
        """Return ``(status, bound)`` of ``value`` (finite) for the condition."""


class _Between(_Comparison):
    """``low <= value <= high``, both end points inclusive."""

    @classmethod
    def problems(cls, argument):
        ok = (isinstance(argument, list) and len(argument) == 2 and all(number_ok(v) for v in argument)
              and argument[0] <= argument[1])
        return [] if ok else ["between must be [low, high] with finite low <= high"]

    def judge(self, value, index, condition):
        low, high = self.argument
        return ("pass" if low <= value <= high else "fail"), [low, high]


class _AtLeast(_Comparison):
    """``value >= bound``."""

    @classmethod
    def problems(cls, argument):
        return [] if number_ok(argument) else ["at_least must be a finite number"]

    def judge(self, value, index, condition):
        return ("pass" if value >= self.argument else "fail"), self.argument


class _AtMostReference(_Comparison):
    """``value <= the named reference curve's value of the same metric and component``."""

    @classmethod
    def problems(cls, argument):
        return [] if _is_name(argument) else ["at_most_reference must name a reference curve"]

    def judge(self, value, index, condition):
        bound = index.value(condition["metric"], self.argument, None, condition.get("component"))
        if bound is None:
            return "unavailable", None
        return ("pass" if value <= bound else "fail"), bound


#: The gate language: one comparison key per condition.
_COMPARISONS = {"at_least": _AtLeast, "at_most_reference": _AtMostReference, "between": _Between}


class GateSet:
    """Declarative point-estimate screening gates over a :class:`GridCDFMetrics` table.

    A gate passes when every one of its conditions passes. A condition selects one ``all``-scope table row
    of the gated curve by ``metric`` and optional ``reference`` and ``component``, and compares its point
    estimate by exactly one of ``between`` ([low, high], inclusive), ``at_least`` (>=) or
    ``at_most_reference`` (<= the named reference curve's value of the same metric and component). A
    missing or unavailable value is ``unavailable`` and can never pass; a gate with any failing condition
    is ``fail``, else with any unavailable one ``unavailable``.

    Parameters
    ----------
    gates : list of dict
        Each ``{"name", "conditions": [...], optional "notes"}``; names distinct. Unknown keys refuse.

    Examples
    --------
    A variance-level gate::

        gates = GateSet([{"name": "G5", "conditions": [{"metric": "V1", "between": [0.85, 1.2]}]}])
        gates.evaluate(result.table, "candidate")[0]["status"]
        # -> 'pass'
    """

    _GATE_KEYS = ("conditions", "name", "notes")
    _CONDITION_KEYS = ("component", "metric", "reference") + tuple(_COMPARISONS)

    def __init__(self, gates):
        problems = self.validate_params(gates)
        if problems:
            raise ValueError("; ".join(problems))
        self.gates = gates

    @classmethod
    def validate_params(cls, params):
        """List the problems with the gate list, empty when none.

        Parameters
        ----------
        params : list of dict
            The gates.

        Returns
        -------
        list of str
            One message per problem.
        """
        if not isinstance(params, list):
            return ["gates must be a list"]
        problems, names = [], []
        for gate in params:
            if not _exact_keys(problems, gate, "gate", cls._GATE_KEYS, ("notes",)):
                continue
            names.append(gate["name"])
            if not _is_name(gate["name"]):
                problems.append("gate name must be a non-empty string")
            if not isinstance(gate["conditions"], list) or not gate["conditions"]:
                problems.append(f"gate {gate['name']!r} needs a non-empty list of conditions")
                continue
            for condition in gate["conditions"]:
                cls._condition_problems(problems, condition, gate["name"])
        if len(set(names)) != len(names):
            problems.append("gate names must be distinct")
        return problems

    @classmethod
    def _condition_problems(cls, problems, condition, gate):
        """Append the problems of one condition."""
        label = f"gate {gate!r} condition"
        if not isinstance(condition, dict):
            problems.append(f"{label} must be a mapping")
            return
        unknown = sorted(set(condition) - set(cls._CONDITION_KEYS))
        if unknown:
            problems.append(f"{label}: unknown parameter(s) {unknown}")
        if not _is_name(condition.get("metric")):
            problems.append(f"{label} must name a metric")
        for key in ("reference", "component"):
            if condition.get(key) is not None and not _is_name(condition[key]):
                problems.append(f"{label} {key} must be a name or absent")
        tests = [k for k in _COMPARISONS if k in condition]
        if len(tests) != 1:
            problems.append(f"{label} must carry exactly one of {sorted(_COMPARISONS)}")
            return
        problems.extend(f"{label}: {p}" for p in _COMPARISONS[tests[0]].problems(condition[tests[0]]))

    def references(self):
        """Return the reference curve names the gates select or compare with.

        Returns
        -------
        set of str
            Every ``reference`` and ``at_most_reference`` named.
        """
        out = set()
        for gate in self.gates:
            for condition in gate["conditions"]:
                out.update(v for k, v in condition.items()
                           if k in ("reference", "at_most_reference") and v is not None)
        return out

    def evaluate(self, table, curve):
        """Return every gate's result for ``curve`` on the table's ``all`` scope.

        Parameters
        ----------
        table : pandas.DataFrame
            A :class:`GridCDFMetrics` metric table (``metric``, ``curve``, ``reference``, ``component``,
            ``stratum``, ``value``, ``status``).
        curve : str
            The gated curve.

        Returns
        -------
        list of dict
            Per gate: ``name``, ``status`` and per-condition ``conditions`` (selector, value, bound, status).
        """
        return self.judge(_TableIndex(table), curve)

    def judge(self, index, curve):
        """Return every gate's result for ``curve`` from a prepared table index."""
        out = []
        for gate in self.gates:
            conditions = [self._condition(index, curve, c) for c in gate["conditions"]]
            found = {c["status"] for c in conditions}
            status = "fail" if "fail" in found else "unavailable" if "unavailable" in found else "pass"
            out.append({"name": gate["name"], "status": status, "conditions": conditions})
        return out

    @staticmethod
    def _condition(index, curve, condition):
        """Return one condition's result."""
        key = next(k for k in _COMPARISONS if k in condition)
        value = index.value(condition["metric"], curve, condition.get("reference"), condition.get("component"))
        selector = {"metric": condition["metric"], "reference": condition.get("reference"),
                    "component": condition.get("component"), "test": key}
        if value is None:
            return {**selector, "value": None, "bound": None, "status": "unavailable"}
        status, bound = _COMPARISONS[key](condition[key]).judge(value, index, condition)
        return {**selector, "value": value, "bound": bound, "status": status}


# ------------------------------------------------------------------------------------------- D3 sign gates


class _Layout:
    """The roster rows' unit, regime and quote-month codes: the cells every paired sum is taken over."""

    def __init__(self, units, regimes, months, labels):
        import numpy as np

        self.labels = labels
        self.months = np.asarray(months, dtype=int)
        self.n_months = int(self.months.max() + 1) if len(self.months) else 0
        self.groups = {"unit": units, "regime": regimes, "pooled": (np.zeros(len(self.months), dtype=int), 1)}

    def sums(self, values, group):
        """Return the ``(cells, months)`` sums of per-row ``values`` over ``group``."""
        import numpy as np

        codes, size = self.groups[group]
        flat = np.bincount(np.asarray(codes) * self.n_months + self.months, weights=values,
                           minlength=size * self.n_months)
        return flat.reshape(size, self.n_months)

    def observed(self):
        """Return the ``(1, months)`` sign pattern of the data as observed (no month flipped)."""
        import numpy as np

        return np.ones((1, self.n_months), dtype=bool)


class _PairedSums:
    """One candidate's and one reference's per-row losses summed by (unit, month), (regime, month), month.

    A month whose sign is flipped swaps candidate and reference in it, which negates its paired loss
    differences. A cell passes when the candidate's flipped sum is strictly below the reference's: the gain
    ``100 (1 - sum candidate / sum reference)`` strictly above zero.
    """

    def __init__(self, candidate, reference, layout):
        self.c = {g: layout.sums(candidate, g) for g in layout.groups}
        self.r = {g: layout.sums(reference, g) for g in layout.groups}

    def totals(self, group, keep):
        """Return the ``(draws, cells)`` candidate and reference sums under month signs ``keep``."""
        w = keep.astype(float)
        v = 1.0 - w
        c, r = self.c[group], self.r[group]
        return w @ c.T + v @ r.T, w @ r.T + v @ c.T

    def beats(self, group, keep):
        """Return the ``(draws, cells)`` strict pass flags."""
        c, r = self.totals(group, keep)
        return c < r

    def gains(self, group, keep):
        """Return the observed gain of every cell in percent (None where the reference sums to zero)."""
        c, r = self.totals(group, keep)
        return [100.0 * (1.0 - a / b) if b > 0 else None for a, b in zip(c[0].tolist(), r[0].tolist())]


class _Reading(ABC):
    """How a unit/regime count combines several gating references."""

    @abstractmethod
    def passes(self, units, regimes, min_units, min_regimes):
        """Return the ``(draws,)`` pass flags from per-reference ``(draws, cells)`` cell flags."""


class _JointReading(_Reading):
    """A unit or regime counts only when the candidate beats every gating reference in it."""

    def passes(self, units, regimes, min_units, min_regimes):
        import numpy as np

        u = np.logical_and.reduce(list(units.values()))
        g = np.logical_and.reduce(list(regimes.values()))
        return (u.sum(axis=1) >= min_units) & (g.sum(axis=1) >= min_regimes)


class _PerReferenceReading(_Reading):
    """Each gating reference must be beaten in enough units and regimes, counted separately."""

    def passes(self, units, regimes, min_units, min_regimes):
        import numpy as np

        return np.logical_and.reduce([(units[r].sum(axis=1) >= min_units)
                                      & (regimes[r].sum(axis=1) >= min_regimes) for r in units])


#: The configurable readings of the unit/regime gate (``joint`` is the ADR's default).
_READINGS = {"joint": _JointReading, "per_reference": _PerReferenceReading}


class _SignGate(ABC):
    """A gain-sign gate over units: its configuration, its gating references and its pass rule."""

    _PARAMS = ()

    def __init__(self, spec):
        self.spec = spec
        self.score, self.references, self.min_units = spec["score"], list(spec["references"]), spec["min_units"]

    @classmethod
    def problems(cls, spec, label, required, declared):
        """Return the problems of the gate's configuration."""
        problems = []
        if not _exact_keys(problems, spec, label, cls._PARAMS):
            return problems
        if not _is_name(spec["score"]):
            problems.append(f"{label} score must name a per-row score")
        refs = spec["references"]
        if (not isinstance(refs, list) or not refs or len(set(refs)) != len(refs)
                or not set(refs) <= set(cls._allowed(required, declared))):
            problems.append(f"{label} references must be distinct names among {cls._allowed(required, declared)}")
        elif not set(refs) & set(required):
            problems.append(f"{label} references must include at least one required reference")
        if not _count(spec["min_units"]):
            problems.append(f"{label} min_units must be an integer >= 1")
        return problems + cls._extra_problems(spec, label)

    @staticmethod
    def _allowed(required, declared):
        """Return the references this gate may name."""
        return list(declared)

    @classmethod
    def _extra_problems(cls, spec, label):
        """Return the problems of a subclass's own keys."""
        return []

    def gating(self, inventory):
        """Return the configured references that gate in this window (complete in every scored unit)."""
        return [r for r in self.references if r in inventory.complete]

    @abstractmethod
    def passes(self, pairs, keep):
        """Return the ``(draws,)`` pass flags under month signs ``keep``."""

    @abstractmethod
    def counts(self, pairs, keep, layout):
        """Return the observed per-reference counts and gains for the report."""

    def judge(self, pairs, layout, inventory):
        """Return the observed gate result for one candidate (``pairs``: gating reference to sums)."""
        base = {"score": self.score, "min_units": self.min_units, "references_configured": self.references}
        missing = inventory.missing_required
        if missing:
            return {**base, "status": "unavailable", "references": {},
                    "reason": f"required reference(s) missing in scored unit(s): {missing}"}
        keep = layout.observed()
        status = "pass" if bool(self.passes(pairs, keep)[0]) else "fail"
        return {**base, "status": status, "reason": None, **self.counts(pairs, keep, layout)}


class _SkillGate(_SignGate):
    """Pooled gain strictly above zero AND in at least ``min_units`` units, for each declared reference."""

    _PARAMS = ("min_units", "references", "score")

    @staticmethod
    def _allowed(required, declared):
        return list(required)

    def passes(self, pairs, keep):
        import numpy as np

        out = np.ones(len(keep), dtype=bool)
        for p in pairs.values():
            out &= p.beats("pooled", keep)[:, 0] & (p.beats("unit", keep).sum(axis=1) >= self.min_units)
        return out

    def counts(self, pairs, keep, layout):
        refs = {}
        units = layout.labels["unit"]
        for name, p in pairs.items():
            refs[name] = {"pooled_gain": p.gains("pooled", keep)[0],
                          "unit_gains": dict(zip(units, p.gains("unit", keep))),
                          "units_passed": int(p.beats("unit", keep)[0].sum())}
        return {"references": refs}


class _EligibilityGate(_SignGate):
    """Gain strictly above zero in at least ``min_units`` units and ``min_regimes`` regimes, by a reading."""

    _PARAMS = ("min_regimes", "min_units", "reading", "references", "score")

    def __init__(self, spec):
        super().__init__(spec)
        self.min_regimes = spec["min_regimes"]
        self.reading = _READINGS[spec["reading"]]()

    @classmethod
    def _extra_problems(cls, spec, label):
        problems = []
        if not _count(spec["min_regimes"]):
            problems.append(f"{label} min_regimes must be an integer >= 1")
        if spec["reading"] not in _READINGS:
            problems.append(f"{label} reading must be one of {sorted(_READINGS)}")
        return problems

    def passes(self, pairs, keep):
        units = {r: p.beats("unit", keep) for r, p in pairs.items()}
        regimes = {r: p.beats("regime", keep) for r, p in pairs.items()}
        return self.reading.passes(units, regimes, self.min_units, self.min_regimes)

    def counts(self, pairs, keep, layout):
        import numpy as np

        refs = {}
        for name, p in pairs.items():
            refs[name] = {"unit_gains": dict(zip(layout.labels["unit"], p.gains("unit", keep))),
                          "regime_gains": dict(zip(layout.labels["regime"], p.gains("regime", keep))),
                          "units_passed": int(p.beats("unit", keep)[0].sum()),
                          "regimes_passed": int(p.beats("regime", keep)[0].sum())}
        joint_u = np.logical_and.reduce([p.beats("unit", keep)[0] for p in pairs.values()])
        joint_g = np.logical_and.reduce([p.beats("regime", keep)[0] for p in pairs.values()])
        return {"references": refs, "reading": self.spec["reading"], "min_regimes": self.min_regimes,
                "gating_references": list(pairs), "units_passed_joint": int(joint_u.sum()),
                "regimes_passed_joint": int(joint_g.sum())}

    def judge(self, pairs, layout, inventory):
        out = super().judge(pairs, layout, inventory)
        out["indeterminate"] = {r: why for r, why in inventory.indeterminate.items() if r in self.references}
        out.setdefault("reading", self.spec["reading"])
        return out


# ------------------------------------------------------------------------------------------- D5 null count


class _SignFlipNull:
    """The expected eligibility-gate pass count under a zero-paired-skill month-block sign-flip null."""

    DISCLOSURE = ("Expected pass count under a zero-paired-skill null: one random sign per quote month, shared "
                  "across all candidates and references, flips that month's paired loss differences and the "
                  "unit/regime sign gate is recomputed in every draw. It is conditional on the candidate "
                  "inventory tested and on exchangeability of the month sign vectors; it is not a "
                  "multiplicity correction and not a probability of passing the point-estimate gates; "
                  "selection used these same outcomes.")

    def __init__(self, spec):
        self.draws, self.seed = spec["draws"], spec["seed"]

    @classmethod
    def problems(cls, spec):
        """Return the problems of the null's configuration."""
        problems = []
        if not _exact_keys(problems, spec, "null", ("draws", "seed")):
            return problems
        if not _count(spec["draws"]):
            problems.append("null draws must be an integer >= 1")
        if not (type(spec["seed"]) is int and spec["seed"] >= 0):
            problems.append("null seed must be a nonnegative integer")
        return problems

    def count(self, gate, pairs_by_candidate, layout, observed):
        """Return the null count beside the ``observed`` count (``pairs_by_candidate``: name to pairs)."""
        import numpy as np

        base = {"observed_pass_count": observed, "draws": self.draws, "seed": self.seed,
                "candidates_tested": len(pairs_by_candidate), "disclosure": self.DISCLOSURE}
        rng = np.random.default_rng(self.seed)
        keep = rng.integers(0, 2, size=(self.draws, layout.n_months)).astype(bool)
        counts = np.zeros(self.draws, dtype=int)
        for pairs in pairs_by_candidate.values():
            counts += gate.passes(pairs, keep)
        return {**base, "status": "ok", "reason": None, "mean_pass_count": float(counts.mean()),
                "count_frequencies": np.bincount(counts, minlength=len(pairs_by_candidate) + 1).tolist()}

    def unavailable(self, reason, observed, tested):
        """Return the null result when the gate itself is unavailable."""
        return {"observed_pass_count": observed, "draws": self.draws, "seed": self.seed,
                "candidates_tested": tested, "disclosure": self.DISCLOSURE, "status": "unavailable",
                "reason": reason, "mean_pass_count": None, "count_frequencies": None}


# ------------------------------------------------------------------------------------------- D4 selection


class _SelectionRule(ABC):
    """How a stage picks its winner among gate-eligible candidates; stops for the owner rather than relax."""

    NAME = None
    _PARAMS = ("rule",)

    def __init__(self, spec):
        problems = self.problems(spec)
        if problems:
            raise ValueError("; ".join(problems))
        self.spec = spec

    @classmethod
    def problems(cls, spec):
        """Return the problems of the rule's configuration."""
        problems = []
        _exact_keys(problems, spec, "selection", cls._PARAMS)
        return problems

    @abstractmethod
    def admit(self, roster, names):
        """Refuse a candidate set this rule may not score on ``roster``."""

    @abstractmethod
    def select(self, rows):
        """Return the selection from per-candidate rows (candidate, identifier, inputs, eligible, P, SE)."""

    def stopped(self, reason, **extra):
        """Return a stop for the owner with its reason."""
        return {"rule": self.NAME, "status": STOPPED, "reason": reason, "selected": None, **extra}


class _OneStandardErrorRule(_SelectionRule):
    """Best primary P, then the fewest inputs within one SE of it, through ``OneStandardErrorSelector``.

    The selector's inventory lists only gate-eligible candidates, ordered by P then identifier (the
    selector breaks ties by position); its simplicity key is ``(inputs, -P, identifier)``; the SE that
    widens the best is the best candidate's own cluster SE. Every eligible row needs a finite SE.
    """

    NAME = "one_standard_error"
    _PARAMS = ("min_eligible", "rule")

    @classmethod
    def problems(cls, spec):
        problems = super().problems(spec)
        if not problems and not _count(spec["min_eligible"]):
            problems.append("selection min_eligible must be an integer >= 1")
        return problems

    def admit(self, roster, names):
        if sorted(names) != list(roster.eligible):
            raise ValueError(f"the one-standard-error rule scores exactly the roster's coverage-eligible "
                             f"candidates {list(roster.eligible)}, got {sorted(names)}")

    def select(self, rows):
        from dskit.pipeline.kinds_search import CandidateInventory, OneStandardErrorSelector, TrialLedger

        eligible = [r for r in rows if r["eligible"]]
        if not eligible:
            return self.stopped("no candidate is eligible")
        if len(eligible) < self.spec["min_eligible"]:
            return self.stopped(f"{len(eligible)} eligible candidate(s), fewer than min_eligible "
                                f"{self.spec['min_eligible']}")
        unranked = [r["candidate"] for r in eligible if r["primary"] is None]
        if unranked:
            return self.stopped(f"eligible candidate(s) {unranked} have no primary score")
        no_se = [r["candidate"] for r in eligible
                 if r["se"] is None or not math.isfinite(r["se"]) or r["se"] < 0]
        if no_se:
            return self.stopped(f"eligible candidate(s) {no_se} have no finite standard error")
        order = sorted(eligible, key=lambda r: (-r["primary"], r["identifier"]))
        inventory = CandidateInventory({"candidate": [r["candidate"] for r in order]}, max_candidates=len(order))
        ledger = TrialLedger(inventory, evidence_fields=("identifier", "inputs", "se"))
        for r in order:
            ledger.record({"candidate": r["candidate"]}, score=float(r["primary"]), se=float(r["se"]),
                          inputs=int(r["inputs"]), identifier=r["identifier"])
        selector = OneStandardErrorSelector(
            select="max", simplicity_key=lambda row: (row["inputs"], -row["score"], row["identifier"]))
        record = selector.select(ledger)
        best = order[0]
        return {"rule": self.NAME, "status": "selected", "reason": None,
                "selected": record.selected_candidate["candidate"], "best": best["candidate"],
                "best_primary": best["primary"], "se": best["se"], "se_units": best["se_units"],
                "threshold": record.threshold,
                "within_one_se": [c["candidate"] for c in record.to_obj()["eligible_candidates"]],
                "month_interval": best["month_interval"], "record": record.to_obj()}


class _HighestPrimaryRule(_SelectionRule):
    """The tuning winner: among trials of one candidate on its frozen roster, the highest-P eligible trial.

    Ties go to the lower trial identifier. The roster must belong to exactly one coverage-eligible
    candidate (the untuned one it was frozen from before the first suggestion).
    """

    NAME = "highest_primary"

    def admit(self, roster, names):
        if len(roster.eligible) != 1:
            raise ValueError("the highest-primary rule tunes one candidate: its roster must have exactly one "
                             f"coverage-eligible candidate, got {list(roster.eligible)}")
        if not names:
            raise ValueError("no trial to score")

    def select(self, rows):
        eligible = [r for r in rows if r["eligible"]]
        if not eligible:
            return self.stopped("no trial is eligible")
        unranked = [r["candidate"] for r in eligible if r["primary"] is None]
        if unranked:
            return self.stopped(f"eligible trial(s) {unranked} have no primary score")
        order = sorted(eligible, key=lambda r: (-r["primary"], r["identifier"]))
        return {"rule": self.NAME, "status": "selected", "reason": None, "selected": order[0]["candidate"],
                "best_primary": order[0]["primary"], "eligible": [r["candidate"] for r in order]}


#: The configurable selection rules.
_RULES = {rule.NAME: rule for rule in (_OneStandardErrorRule, _HighestPrimaryRule)}


# ------------------------------------------------------------------------------------------- D6 stage


class StageResult:
    """Everything one stage evaluation decided, in one object.

    Parameters
    ----------
    status : str
        ``"selected"`` or ``"stopped_for_owner"``.
    reason : str or None
        Why the stage stopped.
    roster : FrozenRoster
        The roster the stage was scored on (with its inventory and hashes).
    metrics : GridCDFMetricsResult or None
        The scorer's per-row frame and table (None when the roster stopped the stage).
    candidates : dict
        Per candidate: ``status`` (``scored``, ``failed``), ``reason``, ``identifier``, ``inputs``,
        ``gates``, ``gates_pass``, ``skill_gate``, ``eligibility_gate``, ``eligible``, ``primary``, ``se``.
    selection : dict or None
        The selection rule's outcome.
    null : dict or None
        The observed and the sign-flip null pass counts, with the disclosure.
    leaderboard : pandas.DataFrame
        One row per candidate (scored, failed and coverage-ineligible).

    Examples
    --------
    Read the winner::

        result = StageEvaluation(config).evaluate(roster, recorded_digest, frame, curves, candidates)
        result.selection["selected"] if result.status == "selected" else result.reason
    """

    def __init__(self, *, status, reason, roster, metrics, candidates, selection, null, leaderboard):
        self.status, self.reason, self.roster, self.metrics = status, reason, roster, metrics
        self.candidates, self.selection, self.null, self.leaderboard = candidates, selection, null, leaderboard


class StageEvaluation:
    """Score one stage on a frozen roster: gates, sign gates, eligibility, selection, null count, leaderboard.

    Parameters
    ----------
    config : dict
        ``metrics`` (a :class:`GridCDFMetrics` configuration without ``candidates`` and ``references``,
        which come from the roster and the inventory; its ``market_reference`` must be required);
        ``references`` ({``required``, ``optional``}); ``units`` ({``unit_column``, ``regime_column``});
        ``gates`` (a :class:`GateSet` list); ``skill_gate`` ({``score``, ``references`` (required only),
        ``min_units``}: pooled and per-unit gain strictly above zero for each reference);
        ``eligibility_gate`` ({``score``, ``references``, ``min_units``, ``min_regimes``, ``reading``:
        ``joint`` or ``per_reference``}); ``primary`` ({``metric``, ``reference``}: the table row that
        ranks, e.g. the P gain over the neutral reference); ``selection`` ({``rule``:
        ``one_standard_error`` with ``min_eligible``, or ``highest_primary``}); ``null`` ({``draws``,
        ``seed``}); optional ``notes``. A sign gate's ``score`` names the scorer's per-row column suffix
        (``<curve>.<score>``). Unknown keys refuse.

    Examples
    --------
    Freeze, record the digest, then score::

        roster = ComparisonRoster(floors).freeze(base_keys, candidate_keys, inventory)
        recorded = roster.digest
        result = StageEvaluation(config).evaluate(roster, recorded, frame, curves,
                                                  {"cand": {"inputs": 21, "identifier": 1}})
        result.leaderboard
    """

    _PARAMS = ("eligibility_gate", "gates", "metrics", "notes", "null", "primary", "references", "selection",
               "skill_gate", "units")
    _OPTIONAL = ("notes",)
    _METRIC_STATS = ("value", "cluster_se", "cluster_low", "cluster_high", "boot_low", "boot_high")

    def __init__(self, config):
        problems = self.validate_params(config)
        if problems:
            raise ValueError("; ".join(problems))
        self.config = config
        self._gates = GateSet(config["gates"])
        self._skill = _SkillGate(config["skill_gate"])
        self._eligibility = _EligibilityGate(config["eligibility_gate"])
        self._rule = _RULES[config["selection"]["rule"]](config["selection"])
        self._null = _SignFlipNull(config["null"])

    @classmethod
    def validate_params(cls, params):
        """List the problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The stage configuration.

        Returns
        -------
        list of str
            One message per problem.
        """
        problems = []
        if not _exact_keys(problems, params, "stage", cls._PARAMS, cls._OPTIONAL):
            return problems
        refs = params["references"]
        if not _exact_keys(problems, refs, "references", ("optional", "required")):
            return problems
        try:
            required = _names(refs["required"], "references.required")
            optional = _names(refs["optional"], "references.optional", allow_empty=True)
        except ValueError as exc:
            return problems + [str(exc)]
        declared = required + optional
        if set(required) & set(optional):
            problems.append("required and optional references must be disjoint")
        cls._metric_problems(problems, params["metrics"], required, declared)
        if _exact_keys(problems, params["units"], "units", ("regime_column", "unit_column")):
            if not all(_is_name(params["units"][k]) for k in ("regime_column", "unit_column")):
                problems.append("units must name the unit and regime columns")
        problems.extend(GateSet.validate_params(params["gates"]))
        if isinstance(params["gates"], list) and not GateSet.validate_params(params["gates"]):
            unknown = sorted(GateSet(params["gates"]).references() - set(declared))
            if unknown:
                problems.append(f"gates name undeclared reference(s) {unknown}")
        problems.extend(_SkillGate.problems(params["skill_gate"], "skill_gate", required, declared))
        problems.extend(_EligibilityGate.problems(params["eligibility_gate"], "eligibility_gate", required,
                                                  declared))
        primary = params["primary"]
        if _exact_keys(problems, primary, "primary", ("metric", "reference")):
            if not _is_name(primary["metric"]) or primary["reference"] not in required:
                problems.append("primary must name a metric and a required reference")
        selection = params["selection"]
        if not isinstance(selection, dict) or selection.get("rule") not in _RULES:
            problems.append(f"selection rule must be one of {sorted(_RULES)}")
        else:
            problems.extend(_RULES[selection["rule"]].problems(selection))
        problems.extend(_SignFlipNull.problems(params["null"]))
        return problems

    @staticmethod
    def _metric_problems(problems, metrics, required, declared):
        """Check the scorer block: no curve lists of its own, a valid scorer once they are injected."""
        if not isinstance(metrics, dict):
            problems.append("metrics must be a GridCDFMetrics configuration mapping")
            return
        own = sorted({"candidates", "references"} & set(metrics))
        if own:
            problems.append(f"metrics must not carry {own}: candidates come from the roster, references "
                            "from the inventory")
            return
        problems.extend(GridCDFMetrics.validate_params({**metrics, "candidates": [], "references": declared}))
        if metrics.get("market_reference") not in required:
            problems.append("metrics market_reference must be a required reference")

    # ----------------------------------------------------------------------------------- evaluation

    def evaluate(self, roster, roster_digest, frame, curves, candidates, contexts=None):
        """Score the candidates on the frozen roster and decide eligibility and selection.

        Parameters
        ----------
        roster : FrozenRoster
            The roster, frozen before any score was read.
        roster_digest : str
            The digest recorded when the roster was frozen.
        frame : pandas.DataFrame
            Exactly the roster's rows (any order): the scorer's role columns plus the unit and regime
            columns.
        curves : dict
            Every scored candidate and every reference complete in the inventory, each a ``(rows, knots)``
            array aligned with ``frame``. A candidate that misses any roster row is recorded as failed and
            never scored on fewer rows.
        candidates : dict
            Candidate name to ``{"inputs": int >= 0, "identifier": int or str}`` (one type for all).
        contexts : list of dict or None
            Listed-threshold records, as :meth:`GridCDFMetrics.score` takes them.

        Returns
        -------
        StageResult
            The stage's decisions; ``stopped_for_owner`` with the reason when it cannot select.

        Raises
        ------
        ValueError
            On a roster digest mismatch, a frame row outside the roster or a roster row missing, an
            undeclared unit or regime, a curve set that disagrees with the candidates and the inventory,
            malformed candidate records, or anything :meth:`GridCDFMetrics.score` refuses.
        """
        if type(roster) is not FrozenRoster:
            raise TypeError("roster must be an exact FrozenRoster")
        roster.verify(roster_digest)
        inventory = roster.inventory
        if inventory.required != tuple(self.config["references"]["required"]) or \
                inventory.optional != tuple(self.config["references"]["optional"]):
            raise ValueError("the roster's inventory declares other references than this stage's configuration")
        if roster.status != "ok":
            return self._stopped(roster, roster.reason)
        info = self._checked_candidates(candidates)
        self._rule.admit(roster, list(info))
        if self.config["metrics"]["market_reference"] not in inventory.complete:
            raise ValueError("the market reference controls R1 and R2 and must exist in every scored unit")
        frame = self._checked_frame(frame, roster)
        references = list(inventory.complete)
        complete, failed = self._split_curves(curves, list(info), references, len(frame))
        records = {name: {"status": "failed", "reason": why, **info[name]} for name, why in failed.items()}
        if not complete:
            return self._stopped(roster, "no candidate forecasts every roster row", records, info)
        metrics = GridCDFMetrics({**self.config["metrics"], "candidates": complete, "references": references})
        scored = metrics.score(frame, {n: curves[n] for n in complete + references}, contexts)
        index = _TableIndex(scored.table)
        layout = self._layout(frame, inventory)
        pairs = {}
        for name in complete:
            records[name], pairs[name] = self._judge(name, info[name], index, scored.rows, layout, inventory)
        selection = self._rule.select([self._ranked(name, records[name], index) for name in complete])
        null = self._null_count(records, pairs, layout, inventory)
        status = "selected" if selection["status"] == "selected" else STOPPED
        board = self._leaderboard(roster, records, info, selection, null, index, len(frame))
        return StageResult(status=status, reason=selection["reason"], roster=roster, metrics=scored,
                           candidates=records, selection=selection, null=null, leaderboard=board)

    def _stopped(self, roster, reason, records=None, info=None):
        """Return the result of a stage that stops before ranking."""
        board = self._leaderboard(roster, records or {}, info or {}, None, None, None, 0)
        return StageResult(status=STOPPED, reason=reason, roster=roster, metrics=None,
                           candidates=records or {}, selection=None, null=None, leaderboard=board)

    @staticmethod
    def _checked_candidates(candidates):
        """Return the candidate records after their refusals."""
        if not isinstance(candidates, dict) or not candidates:
            raise ValueError("candidates must map at least one candidate name to its inputs and identifier")
        kinds = set()
        for name, record in candidates.items():
            if not _is_name(name) or not isinstance(record, dict) or set(record) != {"identifier", "inputs"}:
                raise ValueError(f"candidate {name!r} must carry exactly 'inputs' and 'identifier'")
            if type(record["inputs"]) is not int or record["inputs"] < 0:
                raise ValueError(f"candidate {name!r} inputs must be a nonnegative integer")
            if type(record["identifier"]) not in (int, str):
                raise ValueError(f"candidate {name!r} identifier must be an int or a str")
            kinds.add(type(record["identifier"]))
        if len(kinds) != 1:
            raise ValueError("candidate identifiers must all be ints or all be strs")
        identifiers = [r["identifier"] for r in candidates.values()]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("candidate identifiers must be distinct")
        return {name: dict(candidates[name]) for name in sorted(candidates)}

    def _checked_frame(self, frame, roster):
        """Return ``frame`` (reset index) after the roster and unit refusals."""
        import pandas as pd

        if not isinstance(frame, pd.DataFrame):
            raise ValueError("frame must be a pandas DataFrame")
        identity = self.config["metrics"]["columns"]["identity"]
        units = self.config["units"]
        absent = sorted(set(identity + [units["unit_column"], units["regime_column"]]) - set(frame.columns))
        if absent:
            raise ValueError(f"missing required column(s) {absent}")
        frame = frame.reset_index(drop=True)
        keys = [tuple(k) for k in frame[identity].astype(str).itertuples(index=False, name=None)]
        found = set(keys)
        if len(found) != len(keys):
            raise ValueError("duplicate identity keys")
        outside = len(found - roster.key_set)
        if outside:
            raise ValueError(f"{outside} frame row(s) outside the frozen roster")
        lacking = len(roster.key_set - found)
        if lacking:
            raise ValueError(f"frame lacks {lacking} roster row(s)")
        for column, declared in ((units["unit_column"], roster.inventory.units),
                                 (units["regime_column"], roster.inventory.regimes)):
            values = frame[column]
            if values.isna().any():
                raise ValueError(f"missing values in column {column!r}")
            stray = sorted(set(values.astype(str)) - set(declared))
            if stray:
                raise ValueError(f"column {column!r} holds undeclared value(s) {stray}")
        return frame

    @staticmethod
    def _split_curves(curves, names, references, n):
        """Return the candidates that forecast every roster row, and the failed ones with their reason."""
        import numpy as np

        if not isinstance(curves, dict):
            raise ValueError("curves must be a mapping of curve name to (rows, knots) array")
        expected = set(names) | set(references)
        extra, absent = sorted(set(curves) - expected), sorted(expected - set(curves))
        if extra or absent:
            raise ValueError(f"missing curve(s) {absent}; curve(s) not scored on this roster {extra} (a "
                             "reference absent from a scored unit is not scored)")
        complete, failed = [], {}
        for name in names:
            cdf = np.asarray(curves[name], dtype=float)
            if cdf.ndim != 2 or cdf.shape[0] != n:
                raise ValueError(f"curve {name!r} has shape {cdf.shape}, expected {n} rows")
            missing = int((~np.isfinite(cdf).all(axis=1)).sum())
            if missing:
                failed[name] = f"does not forecast {missing} of {n} roster rows: never scored on fewer rows"
            else:
                complete.append(name)
        return complete, failed

    def _layout(self, frame, inventory):
        """Return the unit, regime and quote-month codes of the roster rows."""
        import numpy as np
        import pandas as pd

        units = self.config["units"]
        codes = [(np.searchsorted(np.asarray(labels), frame[col].astype(str).to_numpy()), len(labels))
                 for col, labels in ((units["unit_column"], inventory.units),
                                     (units["regime_column"], inventory.regimes))]
        months = pd.factorize(frame[self.config["metrics"]["columns"]["quote_month"]].astype(str), sort=True)[0]
        return _Layout(*codes, months, {"unit": list(inventory.units), "regime": list(inventory.regimes)})

    def _pairs(self, gate, name, rows, layout, inventory):
        """Return ``{gating reference: _PairedSums}`` of one candidate for ``gate``'s score."""
        import numpy as np

        if inventory.missing_required:
            return {}
        out = {}
        for ref in gate.gating(inventory):
            columns = [f"{name}.{gate.score}", f"{ref}.{gate.score}"]
            if not set(columns) <= set(rows.columns):
                raise ValueError(f"sign gate score {gate.score!r} has no per-row column {columns}")
            c, r = (rows[col].to_numpy(float) for col in columns)
            if not (np.isfinite(c).all() and np.isfinite(r).all()):
                raise ValueError(f"sign gate score {gate.score!r} must be defined on every roster row")
            out[ref] = _PairedSums(c, r, layout)
        return out

    def _judge(self, name, info, index, rows, layout, inventory):
        """Return one scored candidate's record and its eligibility-gate paired sums."""
        gates = self._gates.judge(index, name)
        gates_pass = all(g["status"] == "pass" for g in gates)
        skill = self._skill.judge(self._pairs(self._skill, name, rows, layout, inventory), layout, inventory)
        pairs = self._pairs(self._eligibility, name, rows, layout, inventory)
        eligibility = self._eligibility.judge(pairs, layout, inventory)
        primary = self.config["primary"]
        row = index.get(primary["metric"], name, primary["reference"]) or {}
        se = row.get("cluster_se") if row.get("cluster_status") == "ok" else None
        record = {"status": "scored", "reason": None, **info, "gates": gates, "gates_pass": gates_pass,
                  "skill_gate": skill, "eligibility_gate": eligibility,
                  "eligible": gates_pass and skill["status"] == "pass" and eligibility["status"] == "pass",
                  "primary": index.value(primary["metric"], name, primary["reference"]),
                  "se": None if se is None or not math.isfinite(se) else float(se),
                  "se_units": row.get("se_units"),
                  "month_interval": {k: row.get(f"boot_{k}") for k in ("low", "high", "status", "reason")}}
        return record, pairs

    @staticmethod
    def _ranked(name, record, index):
        """Return the selection rule's view of one scored candidate."""
        return {"candidate": name, **{k: record[k] for k in ("identifier", "inputs", "eligible", "primary", "se",
                                                             "se_units", "month_interval")}}

    def _null_count(self, records, pairs, layout, inventory):
        """Return the observed eligibility-gate pass count beside its sign-flip null count."""
        scored = [n for n, r in records.items() if r["status"] == "scored"]
        observed = sum(records[n]["eligibility_gate"]["status"] == "pass" for n in scored)
        if inventory.missing_required:
            return self._null.unavailable(f"required reference(s) missing in scored unit(s): "
                                          f"{inventory.missing_required}", observed, len(scored))
        return self._null.count(self._eligibility, {n: pairs[n] for n in scored}, layout, observed)

    # ----------------------------------------------------------------------------------- leaderboard

    def _leaderboard(self, roster, records, info, selection, null, index, rows_used):
        """Return the stage table: one row per candidate, deterministic order (P descending, identifier)."""
        import pandas as pd

        coverage = {c["candidate"]: c for c in roster.coverage}
        within = set((selection or {}).get("within_one_se", []))
        chosen = (selection or {}).get("selected")
        out = []
        for name, record in records.items():
            row = self._board_identity(roster, name, coverage, record["identifier"], record["inputs"], null)
            if record["status"] == "failed":
                row.update({"status": "failed", "status_reason": record["reason"], "rows_used": 0,
                            "selection": "failed"})
            else:
                row.update(self._board_scored(name, record, index, rows_used))
                row["selection"] = ("selected" if name == chosen else "within_one_se" if name in within
                                    else "eligible_not_selected" if record["eligible"] else "ineligible")
            out.append(row)
        for name, c in coverage.items():
            if name in records:
                continue
            # Coverage-eligible but unscored: the roster stopped the stage, or it is the untuned candidate
            # whose roster a tuning stage borrows.
            label = "not_scored" if c["eligible"] else "coverage_ineligible"
            row = self._board_identity(roster, name, coverage, None, None, null)
            row.update({"status": label, "status_reason": None, "rows_used": 0, "selection": label})
            out.append(row)
        out.sort(key=self._board_order)
        board = pd.DataFrame(out)
        for column in ("identifier", "inputs"):  # keep ints and strings as given beside missing ones
            if column in board:
                board[column] = pd.Series([row[column] for row in out], dtype=object)
        return board

    @staticmethod
    def _board_order(row):
        """Return the deterministic sort key: scored by P descending, then identifier, then the rest."""
        primary = row.get("primary")
        if row["identifier"] is None:
            return (2, 0.0, 0, row["candidate"])
        if primary is None:
            return (1, 0.0, row["identifier"], row["candidate"])
        return (0, -primary, row["identifier"], row["candidate"])

    @staticmethod
    def _board_identity(roster, name, coverage, identifier, inputs, null):
        """Return the identity columns every leaderboard row carries."""
        c = coverage.get(name, {})
        return {"candidate": name, "identifier": identifier, "inputs": inputs, "coverage_share": c.get("share"),
                "coverage_eligible": c.get("eligible"), "roster_hash": roster.roster_hash,
                "inventory_hash": roster.inventory_hash, "roster_digest": roster.digest,
                "observed_pass_count": (null or {}).get("observed_pass_count"),
                "null_mean_pass_count": (null or {}).get("mean_pass_count")}

    def _board_scored(self, name, record, index, rows_used):
        """Return a scored candidate's gate, sign-gate, eligibility and metric columns."""
        row = {"status": "scored", "status_reason": None, "rows_used": rows_used, "primary": record["primary"],
               "primary_se": record["se"]}
        row.update({f"gate.{g['name']}": g["status"] for g in record["gates"]})
        row["gates_pass"] = record["gates_pass"]
        skill, elig = record["skill_gate"], record["eligibility_gate"]
        row["skill_gate"] = skill["status"]
        row.update({f"skill_gate.units.{r}": v["units_passed"] for r, v in skill["references"].items()})
        row["eligibility_gate"] = elig["status"]
        row["eligibility_gate.units_joint"] = elig.get("units_passed_joint")
        row["eligibility_gate.regimes_joint"] = elig.get("regimes_passed_joint")
        for r, v in elig["references"].items():
            row[f"eligibility_gate.units.{r}"] = v["units_passed"]
            row[f"eligibility_gate.regimes.{r}"] = v["regimes_passed"]
        row["eligible"] = record["eligible"]
        for (metric, curve, reference, component), entry in index.rows.items():
            if curve != name:
                continue
            label = metric + (f"@{reference}" if reference else "") + (f"#{component}" if component else "")
            row.update({f"{label}.{stat}": entry.get(stat) for stat in self._METRIC_STATS})
        return row
