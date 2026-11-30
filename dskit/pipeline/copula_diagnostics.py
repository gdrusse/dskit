"""Report-only diagnostics of a copula over settled PITs (ADR-0332 section 9).

* :class:`PitCentringCheck` asks whether a cell's mapped PITs sit evenly around 1/2: a sample
  of non-overlapping rows and the exact two-sided sign test. It is the rule of the Julia
  kernel ``DskitChain.centring_sample`` and ``sign_test_p`` (ADR-0334 addendum 1 item 1),
  pinned to it by the shared fixtures ``sign_test_parity.json`` and
  ``sign_test_selection.json``.
* :class:`CoExceedanceReport` lays out the joint-tail rows a copula fit reports per cell pair.
* :class:`BreadthScore` scores the share of cells at or below a level with
  :class:`~dskit.pipeline.distribution_scores.ThresholdBrier`.

None of them chooses anything: they are read beside a verdict, never instead of one.

Import cost: stdlib only.
"""

import math
from fractions import Fraction

from dskit.pipeline import stats
from dskit.pipeline.distribution_scores import SampleDistribution, ThresholdBrier
from dskit.pipeline.records import number_ok

__all__ = ["BreadthScore", "CoExceedanceReport", "PitCentringCheck"]

#: The centre a centred PIT sits around; a value equal to it counts on the lower side.
_CENTRE = 0.5


class PitCentringCheck:
    """The centring check of one cell: every ``hmax``-th row in origin order, and the sign test.

    For a cell's rows ``(origin, w)`` in increasing origin order, the sample keeps positions
    1, 1 + hmax, ..., 1 + (n - 1) hmax with ``n = len(rows) // hmax`` (0 when ``hmax`` is 0), so
    the kept origins are at least ``hmax`` sessions apart and their windows do not overlap. ``k``
    counts kept rows with ``w`` above 1/2 (a tie is lower) and ``p`` is the exact two-sided sign
    test of ``k`` of ``n``. ``n`` comes from the rows given: for a consistent record it is the
    cell's count M, and there is no second argument to disagree with them.

    Examples
    --------
    ::

        PitCentringCheck.check([(9, 0.9), (2, 0.6), (8, 0.5), (3, 0.9)], 3)
        # {"n": 1, "k": 1, "p": 1.0}
    """

    @staticmethod
    def sample(rows, hmax):
        """Return the kept ``(origin, w)`` rows of one cell, in origin order.

        Parameters
        ----------
        rows : iterable of (int, float)
            One cell's ``(origin, w)`` pairs, in any order. A repeated origin refuses.
        hmax : int
            The cell's horizon in sessions, at least 0.
        """
        if type(hmax) is not int or hmax < 0:
            raise ValueError(f"hmax must be an integer >= 0, got {hmax!r}")
        ordered = sorted(((origin, w) for origin, w in rows), key=lambda r: r[0])
        for before, after in zip(ordered, ordered[1:]):
            if before[0] == after[0]:
                raise ValueError(f"origin {after[0]} appears twice in one cell's rows")
        n = len(ordered) // hmax if hmax else 0
        return [ordered[i * hmax] for i in range(n)]

    @staticmethod
    def upper_count(sample):
        """Return how many kept rows have ``w`` above 1/2 (a tie counts on the lower side)."""
        return sum(1 for _, w in sample if w > _CENTRE)

    @staticmethod
    def p_value(k, n):
        """Return ``min(1, 2 P(X <= min(k, n - k)))``, X binomial(n, 1/2); 1 when ``n`` is 0."""
        if type(k) is not int or type(n) is not int or n < 0 or not 0 <= k <= n:
            raise ValueError(f"a sign test needs integers 0 <= k <= n, got k={k!r}, n={n!r}")
        if n == 0:
            return 1.0
        tail = sum(math.comb(n, i) for i in range(min(k, n - k) + 1))
        return float(min(Fraction(1), Fraction(2 * tail, 2 ** n)))

    @classmethod
    def check(cls, rows, hmax):
        """Return ``{n, k, p}`` of one cell's rows."""
        kept = cls.sample(rows, hmax)
        k = cls.upper_count(kept)
        return {"n": len(kept), "k": k, "p": cls.p_value(k, len(kept))}

    @staticmethod
    def benjamini_hochberg(p_by_cell, alpha):
        """Return ``{cell: rejected}`` of the cells' p-values under BH at ``alpha`` (the toolkit's step-up)."""
        return stats.benjamini_hochberg(p_by_cell, alpha)


class CoExceedanceReport:
    """The joint-tail rows of copula fits, observed against simulated, per cell pair (report only).

    A fit document holds ``fold``, ``candidate`` and ``exceedance`` rows, each with ``pair``,
    ``level``, ``terms`` and the observed and simulated low and high co-exceedance rates, as
    the DskitChain ``copula_terms`` task writes them to ``fits.json``.
    """

    FIELDS = ("pair", "level", "terms", "observed_low", "observed_high", "simulated_low", "simulated_high")

    @staticmethod
    def _excess(observed, simulated):
        """Return observed minus simulated, or None when there was no observation."""
        if observed is None:
            return None
        if not number_ok(observed) or not number_ok(simulated):
            raise ValueError(f"co-exceedance rates must be finite numbers, got {observed!r}, {simulated!r}")
        return observed - simulated

    def report(self, fits):
        """Return one row per fit and exceedance row: the pair, level, terms and both excesses."""
        out = []
        for fit in fits:
            for row in fit.get("exceedance", ()):
                missing = [f for f in self.FIELDS if f not in row]
                if missing:
                    raise ValueError(f"an exceedance row lacks {missing}")
                out.append({"fold": fit.get("fold"), "candidate": fit.get("candidate"), "pair": list(row["pair"]),
                            "level": row["level"], "terms": row["terms"],
                            "low_excess": self._excess(row["observed_low"], row["simulated_low"]),
                            "high_excess": self._excess(row["observed_high"], row["simulated_high"])})
        return out


class BreadthScore:
    """The Brier score of a copula's simulated breadth: the share of cells at or below a level.

    The forecast is the empirical distribution of the simulated shares; the outcome is the
    observed share; the score is :class:`ThresholdBrier` at the declared ``thresholds``.
    """

    def __init__(self, thresholds):
        self.rule = ThresholdBrier(thresholds)

    @staticmethod
    def share(pits, level):
        """Return the share of ``pits`` at or below ``level``."""
        values = list(pits)
        if not values or not number_ok(level):
            raise ValueError("a breadth share needs at least one PIT and a finite level")
        return sum(1 for p in values if p <= level) / len(values)

    def score(self, simulated, observed):
        """Return the threshold Brier score of the simulated shares against the observed one."""
        return self.rule.score(SampleDistribution(simulated), observed)
