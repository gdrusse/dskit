"""Offline conditional CDFs and paired chronological research (ADR-0189).

This array-oriented library pack complements the existing sample-score and
fitted-transform seams; it does not grant serving authority. All statistical
libraries are imported at method depth. Curves use one row per forecast and
one column per query. Models predict a caller-standardized scalar outcome.
"""

from abc import ABC, abstractmethod
from functools import lru_cache
import hashlib
import importlib
import json
import math
from pathlib import Path
import time
import warnings

from dskit.pipeline.base import value_hash
from dskit.pipeline.document import date_problem
from dskit.pipeline.folds import declared_width
from dskit.pipeline.kinds_split import label_reaches
from dskit.pipeline.node import Node, JsonArtifact, reject_unknown_params
from dskit.pipeline.records import price_ok

__all__ = ["MixtureCurve", "GridCurve", "CalibratedCurve", "ConvexCurve",
           "BetaTransformedCurve", "CDFEstimator",
           "HorizonEmpiricalCDF", "ScaledEmpiricalCDF", "MonotoneCDF",
           "QuantileCDF", "CatBoostQuantileCDF", "OptionImpliedTransportCDF",
           "TailConstrainedQuantileBlendCDF", "DynamicPITRecalibratedCDF",
           "BetaTransformedPoolCDF", "SemiparametricGPDTailCDF",
           "SplineFlowCDF", "SetMixtureCDF", "MixtureMLPCDF", "StudentMixtureCurve",
           "StudentMixtureMLPCDF", "QuantileForestCDF", "NGBoostCDF",
           "EmpiricalMLPBlendCDF", "AdaptiveEmpiricalMLPBlendCDF", "PCAAugmentedCDF",
           "DecisionWeightedMixtureMLPCDF", "DecisionWeightedMonotoneCDF",
           "ChronologicalCDFStudy", "CDFHyperparameterStudy", "CDFThresholdAudit",
           "DiscreteCDFGrid", "MeanPreservingCDFGrid", "TorchCDF", "BoostedTorchCDF", "DecisionRegionScores",
           "OptionPriceCDF", "InnerBlockOptionPriceCDF", "TailCompletedOptionPriceCDF", "MedianTailCompletedOptionPriceCDF", "ExpiryCloseLabels",
           "OptionCDFPanel", "NominalStrikeMasses",
           "MixtureLossSpec", "mixture_family", "MIXTURE_FAMILY_KINDS",
           "mlp_stack", "MLP_ACTIVATIONS", "mixture_parts", "CurveMoments",
           "AUTO_DEVICE", "DEVICE_KINDS", "resolve_device"]

# Gauss-Legendre points per sub-piece: ONE constant serves the Torch wing and
# CRPS terms (training) and the numpy curve rule (evaluation), so a loss and the
# metric that scores it can never integrate on different grids (ADR-0218).
_QUADRATURE_NODES = 64
# Positive remainder terms of the Student lower-tail series (ADR-0218).
_STUDENT_TAIL_TERMS = 64
#: The fit-row floor a study that declares no ``min_task_fit_rows`` is checked
#: against: one row, which its every-band rule already requires (ADR-0236 amendment).
_DEFAULT_MIN_TASK_FIT_ROWS = 1


@lru_cache(maxsize=None)
def _legendre_rule(n):
    import numpy as np
    return np.polynomial.legendre.leggauss(n)


def _gauss_legendre(n):
    """Return fresh copies of the n-point Gauss-Legendre nodes and weights."""
    nodes, weights = _legendre_rule(n)
    return nodes.copy(), weights.copy()


_QUADRATURE_TENSORS = {}


def _quadrature_tensors(dtype, device):
    """Return the Gauss-Legendre nodes and weights as tensors, built once per dtype and device."""
    import torch
    key = (dtype, str(device), _QUADRATURE_NODES)
    if key not in _QUADRATURE_TENSORS:
        _QUADRATURE_TENSORS[key] = tuple(
            torch.as_tensor(a, dtype=dtype, device=device) for a in _gauss_legendre(_QUADRATURE_NODES))
    return _QUADRATURE_TENSORS[key]


#: The device request that means "the best one this machine has", resolved once per estimator.
AUTO_DEVICE = "auto"
#: The concrete device kinds the torch mixture estimators accept, in ``AUTO_DEVICE``'s order of preference.
DEVICE_KINDS = ("cuda", "mps", "cpu")


def resolve_device(requested):
    """Return the concrete torch device a ``device`` request names on this machine.

    ``"auto"`` picks CUDA when it is available, else MPS, else CPU, and is
    resolved by the caller once, so a fit never changes device midway. Any other
    request is returned unchanged and stays strict: an explicit device that is
    not available is an error where it is first used, never a silent fallback.

    Parameters
    ----------
    requested : str
        ``"auto"`` or an explicit torch device string (``"cpu"``, ``"cuda"``,
        ``"cuda:1"``, ``"mps"``).

    Returns
    -------
    str
        ``requested`` for an explicit device, else ``"cuda"``, ``"mps"`` or ``"cpu"``.

    Examples
    --------
    ::

        resolve_device("cpu")   # "cpu", always
        resolve_device("auto")  # "cuda" on a GPU box, "mps" on Apple silicon, else "cpu"
    """
    if requested != AUTO_DEVICE:
        return requested
    import torch
    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    return "mps" if mps is not None and mps.is_available() else "cpu"


def _is_mps(device):
    """Say whether a device string names Apple's Metal backend, which has no float64."""
    return isinstance(device, str) and device.startswith("mps")


class _DeviceLossSum:
    """Epoch loss sum accumulated in float64 on the training device: one host read at the end."""

    def __init__(self, device):
        import torch
        self._total = torch.zeros((), dtype=torch.float64, device=device)

    def add(self, loss, rows):
        """Add one mini-batch's mean ``loss`` over ``rows`` rows, without a host read."""
        self._total += loss.detach().double()*rows

    def value(self):
        """Return the sum as a Python float."""
        return self._total.item()


class _HostLossSum(_DeviceLossSum):
    """The MPS epoch loss sum: MPS has no float64, so the terms are summed in float64 on the CPU.

    Each step keeps its device scalar (no host read per step); the epoch end
    moves them across once and adds them in float64.
    """

    def __init__(self, device):
        self._terms, self._rows = [], []

    def add(self, loss, rows):
        self._terms.append(loss.detach())
        self._rows.append(rows)

    def value(self):
        import torch
        if not self._terms:
            return 0.
        terms = torch.stack(self._terms).cpu().double()
        return float((terms*torch.tensor(self._rows, dtype=torch.float64)).sum())


def _loss_sum(device):
    """Return the epoch loss accumulator for a device: float64 on it, or on the host for MPS."""
    return (_HostLossSum if _is_mps(device) else _DeviceLossSum)(device)


class CDFThresholdAudit:
    """Score one coherent CDF on thresholds fixed before the forecast is ranked.

    ``intervals`` is the complete entry-known decision-region inventory, not a
    selected position. The positive floor keeps the whole declared support in
    the proper threshold score. All values use the caller's outcome units.
    """

    def __init__(self, grid, intervals, floor):
        import numpy as np

        self.grid = np.asarray(grid, dtype=float)
        if (self.grid.ndim != 1 or len(self.grid) < 2
                or not np.isfinite(self.grid).all()
                or not (np.diff(self.grid) > 0).all()
                or not np.isfinite(floor) or floor <= 0):
            raise ValueError("invalid threshold grid or positive floor")
        self.midpoints = (self.grid[:-1] + self.grid[1:]) / 2
        self.widths = np.diff(self.grid)
        coverage = np.zeros(len(self.midpoints))
        for bounds in intervals:
            if (len(bounds) != 2 or not np.isfinite(bounds).all()
                    or not self.grid[0] <= bounds[0] < bounds[1] <= self.grid[-1]):
                raise ValueError("interval outside threshold grid")
            coverage += ((self.midpoints >= bounds[0])
                         & (self.midpoints < bounds[1]))
        self.weights = floor + coverage / max(1., coverage.max(initial=0.))

    def _cdf(self, cdf):
        import numpy as np

        values = np.asarray(cdf, dtype=float)
        if (values.shape != self.grid.shape or not np.isfinite(values).all()
                or (values < 0).any() or (values > 1).any()
                or (np.diff(values) < -1e-12).any()):
            raise ValueError("invalid coherent CDF on threshold grid")
        return values

    def strike_brier(self, cdf, strike, outcome):
        """Brier loss for the inclusive expiry event at one declared strike."""
        import numpy as np

        values = self._cdf(cdf)
        if (not np.isfinite([strike, outcome]).all()
                or not self.grid[0] <= strike <= self.grid[-1]):
            raise ValueError("strike outside threshold grid")
        return float((np.interp(strike, self.grid, values)
                      - float(outcome <= strike)) ** 2)

    def weighted_crps(self, cdf, outcome, *, midpoint_cdf=None):
        """Positive fixed-weight discrete approximation to threshold CRPS."""
        import numpy as np

        values = self._cdf(cdf)
        if not np.isfinite(outcome):
            raise ValueError("invalid outcome")
        probabilities = (np.interp(self.midpoints, self.grid, values)
                         if midpoint_cdf is None else np.asarray(midpoint_cdf, dtype=float))
        if (probabilities.shape != self.midpoints.shape
                or not np.isfinite(probabilities).all()
                or (probabilities < 0).any() or (probabilities > 1).any()
                or (np.diff(probabilities) < -1e-12).any()):
            raise ValueError("invalid midpoint CDF")
        truth = (outcome <= self.midpoints).astype(float)
        mass = self.weights * self.widths
        return float(np.dot(mass, (probabilities - truth) ** 2) / mass.sum())

    def expected_spread_loss(self, cdf, low, high, right):
        """Integrate put CDF or call survival over a capped spread wing."""
        import numpy as np

        values = self._cdf(cdf)
        if (right not in ("put", "call") or not np.isfinite([low, high]).all()
                or not self.grid[0] <= low < high <= self.grid[-1]):
            raise ValueError("invalid spread interval or right")
        interior = self.grid[(self.grid > low) & (self.grid < high)]
        points = np.r_[low, interior, high]
        probabilities = np.interp(points, self.grid, values)
        return float(np.trapezoid(probabilities if right == "put" else
                                  1 - probabilities, points))

    @staticmethod
    def gridcurve_log_spread_loss(curve, row, low, high, right, spot, scale):
        """Integrate an archived piecewise CDF exactly in log-price space.

        Equal curve abscissae are atoms. Splitting at each distinct knot and
        integrating the open segments prevents a jump from being smeared over
        the preceding price-grid cell.
        """
        import numpy as np

        if (not isinstance(curve, GridCurve) or type(row) is not int
                or not 0 <= row < len(curve.values)
                or right not in ("put", "call")
                or not np.isfinite([low, high, spot, scale]).all()
                or not 0 < low < high or spot <= 0 or scale <= 0):
            raise ValueError("invalid GridCurve spread integral")
        values, probabilities = curve.values[row], curve.probabilities[row]
        z_low, z_high = np.log(low/spot)/scale, np.log(high/spot)/scale
        inner = values[(values > z_low) & (values < z_high)]
        points = np.r_[low, spot*np.exp(scale*np.unique(inner)), high]
        integral = 0.
        for left, upper in zip(points[:-1], points[1:]):
            if upper <= left:
                continue
            midpoint = (left+upper)/2
            index = int(np.searchsorted(values, np.log(midpoint/spot)/scale,
                                        side="right")-1)
            if index < 0:
                continue
            if index >= len(values)-1:
                integral += upper-left
                continue
            slope = ((probabilities[index+1]-probabilities[index]) /
                     (values[index+1]-values[index]))
            intercept = probabilities[index]-slope*values[index]
            log_area = (upper*np.log(upper/spot)-upper
                        -left*np.log(left/spot)+left)
            integral += intercept*(upper-left)+(slope/scale)*log_area
        return float(integral if right == "put" else high-low-integral)


class DiscreteCDFGrid:
    """Clip a coherent CDF to one shared support and stress it by 1D W1.

    The rightmost mass absorbs the upper tail. On a grid containing every
    payoff kink, clipping does not change bounded payoffs outside the support.
    Transport budgets use price distance divided by entry spot.
    """

    def __init__(self, grid, cdf):
        import numpy as np

        self.grid = np.asarray(grid, dtype=float)
        values = np.asarray(cdf, dtype=float)
        if (self.grid.ndim != 1 or len(self.grid) < 2
                or values.shape != self.grid.shape
                or not np.isfinite(self.grid).all()
                or not (np.diff(self.grid) > 0).all()
                or not np.isfinite(values).all()
                or (values < 0).any() or (values > 1).any()
                or (np.diff(values) < -1e-12).any()):
            raise ValueError("invalid grid or coherent CDF")
        self.masses = np.diff(np.r_[0., values[:-1], 1.])
        if (self.masses < -1e-12).any():
            raise ValueError("invalid CDF masses")
        self.masses = np.maximum(self.masses, 0.)
        self.masses /= self.masses.sum()
        self._matrix = None
        self._spot = None

    @classmethod
    def from_masses(cls, grid, masses):
        """Construct directly from a probability simplex on a shared grid.

        Parameters
        ----------
        grid, masses : array-like
            Matching finite vectors; grid strictly increases and masses are
            nonnegative, summing to one within absolute roundoff 1e-12.

        Returns
        -------
        DiscreteCDFGrid
            A private copy of the normalized mass vector and grid.

        Raises
        ------
        ValueError
            If the grid or simplex is invalid.
        """
        import numpy as np

        values = np.asarray(masses, dtype=float)
        points = np.asarray(grid, dtype=float)
        if (values.ndim != 1 or values.shape != points.shape
                or not np.isfinite(values).all() or (values < 0).any()
                or not np.isclose(values.sum(), 1., rtol=0., atol=1e-12)):
            raise ValueError("invalid probability masses")
        values = values.copy() / values.sum()
        cumulative = np.minimum(np.cumsum(values), 1.)
        obj = cls.__new__(cls)
        DiscreteCDFGrid.__init__(obj, points.copy(), cumulative)
        obj.masses = values
        return obj

    def validate_bands(self, q_lo=None, q_hi=None):
        """Validate optional nominal-containing cumulative probability bands.

        Parameters
        ----------
        q_lo, q_hi : array-like or None
            Both omitted, or matching grid-length cumulative bounds, ordered
            in [0, 1], ending at exactly one and containing the nominal CDF.
            An unconstrained interior location uses bounds zero and one.

        Returns
        -------
        tuple or None
            Private lower/upper arrays, or None when bands are disabled.

        Raises
        ------
        ValueError
            If either band is missing, invalid or excludes the nominal CDF.
        """
        import numpy as np

        if q_lo is None and q_hi is None:
            return None
        if q_lo is None or q_hi is None:
            raise ValueError("both CDF bands are required")
        lo, hi = (np.asarray(v, dtype=float) for v in (q_lo, q_hi))
        nominal = np.minimum(np.cumsum(self.masses), 1.)
        nominal[-1] = 1.
        if (any(v.shape != self.masses.shape or not np.isfinite(v).all()
                or (v < 0).any() or (v > 1).any()
                or (np.diff(v) < 0).any() or v[-1] != 1.
                for v in (lo, hi))
                or (lo > nominal).any() or (hi < nominal).any()):
            raise ValueError("invalid or non-nominal-containing CDF bands")
        return lo.copy(), hi.copy()

    def _constraints(self, spot):
        import numpy as np
        from scipy.sparse import csr_matrix, hstack, vstack

        if self._matrix is not None and self._spot == spot:
            return self._matrix
        n = len(self.grid)
        cumulative = csr_matrix(np.tril(np.ones((n - 1, n))))
        identity = csr_matrix(np.eye(n - 1))
        zeros = csr_matrix((1, n))
        transport = csr_matrix(((np.diff(self.grid) / spot),
                                (np.zeros(n - 1, dtype=int), np.arange(n - 1))),
                               shape=(1, n - 1))
        constraints = vstack((hstack((cumulative, -identity)),
                              hstack((-cumulative, -identity)),
                              hstack((zeros, transport))), format="csr")
        cumulative_nominal = np.cumsum(self.masses)[:-1]
        self._matrix = constraints, cumulative_nominal
        self._spot = spot
        return self._matrix

    def worst_expected_loss(self, loss, radius, spot, *, q_lo=None, q_hi=None):
        """Maximize a fixed payoff over a discrete W1 ball and optional bands.

        Parameters
        ----------
        loss : array-like
            Finite payoff values in outcome units, one per support point.
        radius, spot : float
            Nonnegative dimensionless W1 budget and positive outcome scale.
        q_lo, q_hi : array-like or None
            Optional cumulative bands; see validate_bands.

        Returns
        -------
        float
            Maximum expected payoff over the common ambiguity set.

        Raises
        ------
        ValueError
            For invalid inputs, bands or an unsuccessful linear program.
        """
        import numpy as np
        from scipy.optimize import linprog

        values = np.asarray(loss, dtype=float)
        if (values.shape != self.masses.shape or not np.isfinite(values).all()
                or not np.isfinite(radius) or radius < 0
                or not np.isfinite(spot) or spot <= 0):
            raise ValueError("invalid loss, radius or spot")
        bands = self.validate_bands(q_lo, q_hi)
        nominal = float(self.masses @ values)
        if radius == 0:
            return nominal
        matrix, cumulative = self._constraints(spot)
        n = len(self.grid)
        rhs = np.r_[cumulative, -cumulative, radius]
        if bands is not None:
            from scipy.sparse import csr_matrix, hstack, vstack

            cumulative_matrix = csr_matrix(np.tril(np.ones((n - 1, n))))
            band_matrix = hstack((cumulative_matrix,
                                  csr_matrix((n - 1, n - 1))))
            matrix = vstack((matrix, band_matrix, -band_matrix), format="csr")
            rhs = np.r_[rhs, bands[1][:-1], -bands[0][:-1]]
        objective = np.r_[-values, np.zeros(n - 1)]
        equality = np.r_[np.ones(n), np.zeros(n - 1)][None, :]
        result = linprog(objective, A_ub=matrix, b_ub=rhs,
                         A_eq=equality, b_eq=[1.], bounds=(0, None), method="highs")
        if not result.success or not np.isfinite(result.fun):
            raise ValueError(f"W1 worst-loss program failed: {result.message}")
        return max(nominal, float(-result.fun))

    def choose(self, candidates, radius, spot, *, q_lo=None, q_hi=None):
        """Select the maximum positive robust value; ties favor no trade.

        Parameters
        ----------
        candidates : sequence of dict
            Unique id, net_credit and nonnegative loss vector for each choice.
        radius, spot : float
            Shared nonnegative W1 budget and positive outcome scale.
        q_lo, q_hi : array-like or None
            Shared optional nominal-containing cumulative bands.

        Returns
        -------
        dict
            Selected id, robust_value and worst_loss; id None means no trade.

        Raises
        ------
        ValueError
            For invalid candidates, bands or solver inputs.
        """
        import numpy as np

        self.validate_bands(q_lo, q_hi)
        if not isinstance(candidates, (list, tuple)):
            raise ValueError("candidates must be a finite declared sequence")
        seen = set()
        for item in candidates:
            if (not isinstance(item, dict) or set(item) != {"id", "net_credit", "loss"}
                    or not isinstance(item["id"], str) or not item["id"]
                    or item["id"] in seen or not np.isfinite(item["net_credit"])
                    or np.asarray(item["loss"]).shape != self.masses.shape
                    or not np.isfinite(item["loss"]).all()
                    or (np.asarray(item["loss"]) < 0).any()):
                raise ValueError("invalid or duplicate candidate")
            seen.add(item["id"])
        best = {"id": None, "robust_value": 0., "worst_loss": 0.}
        for item in sorted(candidates, key=lambda value: value["id"]):
            worst = self.worst_expected_loss(item["loss"], radius, spot,
                                             q_lo=q_lo, q_hi=q_hi)
            value = float(item["net_credit"] - worst)
            if value > best["robust_value"]:
                best = {"id": item["id"], "robust_value": value,
                        "worst_loss": worst}
        return best



class MeanPreservingCDFGrid(DiscreteCDFGrid):
    """Place a clipped CDF on interval endpoints preserving linear payoffs.

    Parameters
    ----------
    grid : array-like
        Strictly increasing finite outcome support containing every payoff kink.
    cdf : callable
        Scalar outcome to scalar cumulative probability. It must be a coherent
        right-continuous CDF; checks only establish coherence at evaluated points.
    spot : float
        Positive outcome scale for dimensionless transport distance.
    quadrature_tolerance, payoff_tolerance : float
        Positive absolute integration-error budget and maximum estimated
        discrepancy for capped 1-Lipschitz payoffs, in outcome units. The latter
        includes moment quadrature uncertainty, not just reconstruction residual.
    cdf_tolerance, w1_tolerance : float or None
        Maximum conservative CDF-deviation bound (probability units), and maximum
        clipped-support W1 divided by spot including distance quadrature and
        moment-projection uncertainty. Each explicit None disables only that
        admission limit; measured diagnostics are always retained.
    integration_limit : int
        Positive QUADPACK subdivision limit per interval.
    breakpoints : sequence of float
        Known interior jumps or kinks, split before integration.

    Notes
    -----
    Lower and upper tails collapse to the outer support points. Therefore only
    capped piecewise-linear payoffs with kinks on this support are preserved.
    Evidence labels clipped-support W1 separately from full-distribution W1,
    which is not computed and can be infinite. Numerical quadrature error is an
    estimate, not a mathematical certificate for arbitrary callable functions.

    Examples
    --------
    Project a uniform CDF onto a coarser outcome support::

        grid = MeanPreservingCDFGrid(
            [0., 1., 2.], lambda x: min(1., max(0., x / 2.)),
            spot=1., quadrature_tolerance=1e-9, payoff_tolerance=1e-8,
            cdf_tolerance=.5, w1_tolerance=.5, integration_limit=100)
    """

    def __init__(self, grid, cdf, *, spot, quadrature_tolerance,
                 payoff_tolerance, cdf_tolerance, w1_tolerance,
                 integration_limit, breakpoints=()):
        import numpy as np
        from dskit.pipeline.records import number_ok

        points = np.asarray(grid, dtype=float)
        tolerances = (spot, quadrature_tolerance, payoff_tolerance)
        mesh_limits = (cdf_tolerance, w1_tolerance)
        if (points.ndim != 1 or len(points) < 2
                or not np.isfinite(points).all()
                or not (np.diff(points) > 0).all() or not callable(cdf)
                or any(not number_ok(v) or v <= 0 for v in tolerances)
                or any(v is not None and (not number_ok(v) or v <= 0)
                       for v in mesh_limits)
                or (cdf_tolerance is not None and cdf_tolerance > 1)
                or type(integration_limit) is not int or integration_limit < 1):
            raise ValueError("invalid projection grid, CDF or explicit tolerances")
        knots = np.asarray(breakpoints, dtype=float)
        if (knots.ndim != 1 or not np.isfinite(knots).all()
                or (knots <= points[0]).any() or (knots >= points[-1]).any()
                or (np.diff(knots) <= 0).any()):
            raise ValueError("invalid projection breakpoints")
        self._cdf_function = cdf
        self._samples = {}
        self._quadrature_tolerance = quadrature_tolerance
        self._integration_limit = integration_limit
        self._breakpoints = knots
        self._integration_error = 0.
        self._per_integral_tolerance = quadrature_tolerance / (2 * (len(points) - 1))
        values = np.array([self._probability(x) for x in points])
        if (np.diff(values) < 0).any():
            raise ValueError("incoherent projection CDF")
        moments = np.array([self._integral(self._probability, a, b)
                            for a, b in zip(points[:-1], points[1:])])
        integrals, moment_errors = moments.T
        widths = np.diff(points)
        interval_mass = np.diff(values)
        upper_mass = values[1:] - integrals / widths
        uncertainty = quadrature_tolerance / widths
        if ((upper_mass < -uncertainty).any()
                or (upper_mass > interval_mass + uncertainty).any()):
            raise ValueError("projection moment outside interval")
        upper_mass = np.clip(upper_mass, 0., interval_mass)
        masses = np.zeros(len(points))
        masses[:-1] += interval_mass - upper_mass
        masses[1:] += upper_mass
        masses[0] += values[0]
        masses[-1] += 1. - values[-1]
        checked = DiscreteCDFGrid.from_masses(points, masses)
        super().__init__(checked.grid, np.minimum(np.cumsum(checked.masses), 1.))
        self.masses = checked.masses
        cumulative = np.cumsum(self.masses)[:-1]
        distances = np.array([
            self._integral(lambda x, q=q: abs(self._probability(x) - q), a, b)
            for a, b, q in zip(points[:-1], points[1:], cumulative)])
        w1, distance_error = distances.sum(axis=0)
        # The exact placed CDF is integral(F, interval) / interval width.
        # Thus summed area residuals plus moment errors estimate the W1 error
        # of the emitted masses relative to the ideal projection. This bounds
        # expectation error for every 1-Lipschitz payoff, including condors.
        projection_residual = float(np.abs(cumulative * widths - integrals).sum())
        projection_error = projection_residual + float(moment_errors.sum())
        # Include projection uncertainty as well as integration of |F-Q|. This
        # conservatively admits both the emitted and ideal-placement distances.
        w1_error = float(distance_error) + projection_error
        w1_upper = float(w1 + w1_error)
        # Each hinge at a grid knot is a basis payoff for bounded linear pieces.
        put_reference = np.r_[0., np.cumsum(integrals)]
        put_actual = np.array([self.masses @ np.maximum(k - points, 0.)
                               for k in points])
        call_reference = (points[-1] - points) - (
            integrals.sum() - put_reference)
        call_actual = np.array([self.masses @ np.maximum(points - k, 0.)
                                for k in points])
        payoff_residual = float(max(np.max(np.abs(put_reference - put_actual)),
                                    np.max(np.abs(call_reference - call_actual))))
        payoff_error = max(projection_residual, payoff_residual) + float(
            moment_errors.sum())
        cdf_bound = float(max(np.max(np.abs(values[:-1] - cumulative)),
                              np.max(np.abs(values[1:] - cumulative)),
                              values[0], 1. - values[-1]))
        sampled = sorted(self._samples.items())
        if any(b[1] < a[1] for a, b in zip(sampled[:-1], sampled[1:])):
            raise ValueError("incoherent projection CDF between grid points")
        if self._integration_error > quadrature_tolerance:
            raise ValueError("projection quadrature tolerance exceeded")
        if payoff_error > payoff_tolerance:
            raise ValueError("projection payoff tolerance exceeded")
        if ((cdf_tolerance is not None and cdf_bound > cdf_tolerance)
                or (w1_tolerance is not None and w1_upper / spot > w1_tolerance)):
            raise ValueError("projection mesh tolerance exceeded")
        self.evidence = {
            "tail_policy": "collapse_to_extreme_support",
            "lower_tail_mass": float(values[0]),
            "upper_tail_mass": float(1. - values[-1]),
            "clipped_mean": float(self.masses @ points),
            "clipped_w1_over_spot": float(w1 / spot),
            "clipped_w1_error_estimate_over_spot": float(w1_error / spot),
            "clipped_w1_admission_upper_estimate_over_spot": float(w1_upper / spot),
            "moment_quadrature_error_estimate": float(moment_errors.sum()),
            "distance_quadrature_error_estimate": float(distance_error),
            "projection_transport_reconstruction_residual": projection_residual,
            "payoff_reconstruction_residual": payoff_residual,
            "full_w1_over_spot": None,
            "full_w1_unavailable_reason": "unbounded tails not integrated; may be infinite",
            "cdf_deviation_upper_bound": cdf_bound,
            "max_payoff_error": payoff_error,
            "quadrature_error_estimate": self._integration_error,
            "quadrature_tolerance": float(quadrature_tolerance),
            "payoff_tolerance": float(payoff_tolerance),
            "cdf_tolerance": None if cdf_tolerance is None else float(cdf_tolerance),
            "w1_tolerance": None if w1_tolerance is None else float(w1_tolerance),
            "integration_limit": integration_limit,
            "cdf_evaluations": len(self._samples),
            "breakpoints": knots.tolist(),
        }

    def _probability(self, x):
        """Evaluate a scalar CDF and retain the sampled coherence evidence."""
        import numpy as np

        value = np.asarray(self._cdf_function(float(x)), dtype=float)
        if value.ndim != 0 or not np.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("invalid scalar projection CDF probability")
        self._samples[float(x)] = float(value)
        return float(value)

    def _integral(self, function, low, high):
        """Integrate with explicit breakpoints, refusing QUADPACK failures."""
        from scipy.integrate import quad

        knots = self._breakpoints[
            (self._breakpoints > low) & (self._breakpoints < high)]
        result = quad(function, low, high, points=knots.tolist(),
                      epsabs=self._per_integral_tolerance, epsrel=0.,
                      limit=self._integration_limit, full_output=True)
        if len(result) != 3:
            raise ValueError("projection quadrature failed: " + str(result[3]))
        value, error, _ = result
        self._integration_error += error
        return value, error

def _validate_temporal_frame(frame, date_field, end_field):
    """Refuse incomplete or noncanonical temporal metadata before filtering."""
    import pandas as pd

    parsed = []
    for field in (date_field, end_field):
        values = frame[field]
        strings = values.map(lambda value: isinstance(value, str))
        dates = pd.to_datetime(values.where(strings), format="%Y-%m-%d", errors="coerce")
        canonical = dates.dt.strftime("%Y-%m-%d").eq(values)
        if values.isna().any() or not (strings & dates.notna() & canonical).all():
            raise ValueError(f"invalid canonical ISO date metadata: {field}")
        parsed.append(dates)
    if not (parsed[1] > parsed[0]).all():
        raise ValueError("outcome date must be strictly after forecast date")


class _Curve(ABC):
    @abstractmethod
    def cdf(self, values):
        """Evaluate rowwise cumulative probabilities."""

    @abstractmethod
    def quantile(self, probabilities):
        """Evaluate rowwise inverse cumulative probabilities."""

    @abstractmethod
    def _arrays(self):
        """Return exact numerical research state, without executable objects."""

    def _quadrature_breakpoints(self):
        """Return rowwise interior kinks the numeric rule splits at, or None."""
        return None

    def _segment_integrals(self, lower, upper, y):
        """Integrate (F(z) - 1{y <= z})**2 over (rows, segments) bounds.

        Each segment is cut at the clipped outcome and at the curve's
        breakpoints, with ``_QUADRATURE_NODES`` Gauss-Legendre points per
        sub-piece; a curve with unlisted kinks is a bounded approximation.
        """
        import numpy as np

        nodes, weights = _gauss_legendre(_QUADRATURE_NODES)
        kinks = self._quadrature_breakpoints()
        result = np.zeros(lower.shape)
        for s in range(lower.shape[1]):
            low, high = lower[:, s], upper[:, s]
            if not (high > low).any():
                continue
            cut = np.clip(y, low, high)
            for start, stop, left in ((low, cut, True), (cut, high, False)):
                edges = np.column_stack([start, stop]) if kinks is None else np.sort(
                    np.column_stack([start, np.clip(kinks, start[:, None], stop[:, None]),
                                     stop]), axis=1)
                for a, b in zip(edges[:, :-1].T, edges[:, 1:].T):
                    z = ((a+b)/2)[:, None] + ((b-a)/2)[:, None]*nodes
                    f = self.cdf(z)
                    result[:, s] += (b-a)/2*(((f if left else 1-f)**2)*weights).sum(1)
        return result


class MixtureCurve(_Curve):
    """Finite Gaussian mixture, with analytic CDF and numerical inverse.

    Parameters
    ----------
    weights, means, scales : array-like
        Matching (rows, components) finite arrays. Weights sum to one;
        scales are strictly positive.

    Examples
    --------
    Standard normal::

        curve = MixtureCurve([[1]], [[0]], [[1]])
    """

    def __init__(self, weights, means, scales):
        import numpy as np

        self.weights, self.means, self.scales = [
            np.asarray(v, dtype=float) for v in (weights, means, scales)]
        arrays = (self.weights, self.means, self.scales)
        if (self.weights.ndim != 2 or min(self.weights.shape) < 1
                or any(a.shape != self.weights.shape for a in arrays)
                or not all(np.isfinite(a).all() for a in arrays)
                or (self.weights < 0).any() or (self.scales <= 0).any()
                or not np.allclose(self.weights.sum(1), 1, atol=1e-7)):
            raise ValueError("invalid mixture weights, means or scales")
        self.weights = self.weights/self.weights.sum(1, keepdims=True)

    def _arrays(self):
        return {"kind": "mixture", "weights": self.weights,
                "means": self.means, "scales": self.scales}

    def _component_variances(self):
        """Rowwise component variances: a Gaussian component's scale is its standard deviation."""
        return self.scales ** 2

    def moments(self):
        """Return the rowwise analytic mean and standard deviation.

        The mixture mean is the weighted component mean; the variance is
        the weighted second moment (each component's variance from
        :meth:`_component_variances` plus its squared mean) less the
        squared mean.

        Returns
        -------
        tuple of ndarray
            ``(mean, sd)``, each of shape ``(rows,)``.
        """
        import numpy as np

        mean = (self.weights * self.means).sum(1)
        second = (self.weights * (self._component_variances() + self.means ** 2)).sum(1)
        return mean, np.sqrt(np.maximum(second - mean ** 2, 0.))

    def _quadrature_breakpoints(self):
        return self.means

    def _standard_cdf(self, values):
        from scipy.special import ndtr
        return ndtr(values)

    def _standard_quantile(self, probabilities):
        from scipy.special import ndtri
        return ndtri(probabilities)

    def cdf(self, values):
        """Return cumulative probabilities.

        Parameters
        ----------
        values : array-like
            Broadcastable to (forecast rows, query columns).

        Returns
        -------
        ndarray
            Probabilities with query shape.
        """
        import numpy as np

        values = np.atleast_1d(values)
        values = np.broadcast_to(values, (len(self.weights), values.shape[-1]))
        result = np.zeros_like(values, dtype=float)
        for j in range(self.weights.shape[1]):
            result += self.weights[:, j, None] * self._standard_cdf(
                (values - self.means[:, j, None]) / self.scales[:, j, None])
        return result

    def quantile(self, probabilities):
        """Invert the analytic CDF for probabilities strictly inside (0, 1).

        Parameters
        ----------
        probabilities : array-like
            Common or rowwise query probabilities.

        Returns
        -------
        ndarray
            Quantiles; bisection bounds cover the requested normal quantiles.
        """
        import numpy as np

        probabilities = np.atleast_1d(probabilities)
        p = np.broadcast_to(probabilities, (len(self.weights), probabilities.shape[-1]))
        if not np.isfinite(p).all() or (p <= 0).any() or (p >= 1).any():
            raise ValueError("quantile probabilities must be strictly inside (0,1)")
        component = self.means[:, :, None] + self.scales[:, :, None] * self._standard_quantile(p[:, None, :])
        lo, hi = component.min(1), component.max(1)
        if self.weights.shape[1] == 1:
            return lo
        for _ in range(42):
            mid = (lo + hi) / 2
            mask = self.cdf(mid) < p
            lo = np.where(mask, mid, lo)
            hi = np.where(mask, hi, mid)
        return (lo + hi) / 2


class StudentMixtureCurve(MixtureCurve):
    """Fixed-degree Student mixtures; scale is not standard deviation.

    Parameters
    ----------
    weights, means, scales : array-like
        Matching row/component arrays, as for MixtureCurve.
    degrees : float
        Finite degrees of freedom above two (finite log-return variance).

    Examples
    --------
    A heavy-tailed curve::

        curve = StudentMixtureCurve([[1]], [[0]], [[1]], degrees=5)
    """

    def __init__(self, weights, means, scales, degrees):
        import math
        if isinstance(degrees, bool) or not math.isfinite(degrees) or degrees <= 2:
            raise ValueError("degrees must be finite and greater than two")
        self.degrees = degrees
        super().__init__(weights, means, scales)

    def _standard_cdf(self, values):
        from scipy.special import stdtr
        return stdtr(self.degrees, values)

    def _standard_quantile(self, probabilities):
        from scipy.special import stdtrit
        return stdtrit(self.degrees, probabilities)

    def _component_variances(self):
        """Rowwise component variances: scale squared times nu / (nu - 2), finite above two degrees."""
        return self.scales ** 2 * (self.degrees / (self.degrees - 2.))

    def _arrays(self):
        return {**super()._arrays(), "kind": "student_mixture", "degrees": self.degrees}


def _restore_curve(raw):
    """Restore a saved single-family curve from its serialized mapping.

    Parameters
    ----------
    raw : dict
        ``kind`` (``"mixture"`` or ``"student_mixture"``) with its
        ``weights``, ``means``, ``scales`` and, for Student, ``degrees``.

    Returns
    -------
    MixtureCurve
        The restored curve.

    Raises
    ------
    ValueError
        Not a mapping, an unsupported kind, or invalid arrays.
    KeyError
        A missing array.
    """
    if not isinstance(raw, dict):
        raise ValueError("serialized curve must be a mapping")
    kind = raw.get("kind")
    if kind == "mixture":
        return MixtureCurve(raw["weights"], raw["means"], raw["scales"])
    if kind == "student_mixture":
        return StudentMixtureCurve(
            raw["weights"], raw["means"], raw["scales"], raw["degrees"]
        )
    raise ValueError("unsupported serialized forecast curve")


class GridCurve(_Curve):
    """Continuous, monotone piecewise-linear CDF with explicit finite tails.

    Parameters
    ----------
    values, probabilities : array-like
        Rowwise increasing abscissae and nondecreasing probabilities. End
        probabilities must be exactly zero and one. Ties in values are atoms.

    Examples
    --------
    Uniform distribution::

        curve = GridCurve([[0, 1]], [[0, 1]])
    """

    def __init__(self, values, probabilities):
        import numpy as np

        self.values = np.asarray(values, dtype=float)
        self.probabilities = np.broadcast_to(probabilities, self.values.shape).copy()
        if (self.values.ndim != 2 or self.values.shape[1] < 2
                or not np.isfinite(self.values).all()
                or not np.isfinite(self.probabilities).all()
                or (np.diff(self.values, axis=1) < 0).any()
                or (np.diff(self.probabilities, axis=1) < 0).any()
                or not (self.probabilities[:, 0] == 0).all()
                or not (self.probabilities[:, -1] == 1).all()):
            raise ValueError("invalid CDF grid or endpoints")

    def _arrays(self):
        return {"kind": "grid", "values": self.values, "probabilities": self.probabilities}

    def moments(self):
        """Return exact mean and standard deviation, including grid atoms.

        Returns
        -------
        tuple of numpy.ndarray
            Rowwise means and standard deviations in the curve's units.
        """
        import numpy as np
        mass = np.diff(self.probabilities, axis=1)
        a, b = self.values[:, :-1], self.values[:, 1:]
        mean = np.sum(mass * (a / 2 + b / 2), axis=1)
        left, right = a - mean[:, None], b - mean[:, None]
        variance = np.sum(mass * (left * left + left * right + right * right) / 3, axis=1)
        if not np.isfinite(mean).all() or not np.isfinite(variance).all():
            raise ValueError("nonfinite grid moments")
        return mean, np.sqrt(np.maximum(variance, 0))

    #: Knot-by-segment slots per row block of the vectorized segment rule (bounds its memory).
    _SEGMENT_BLOCK = 1 << 20

    def _segment_integrals(self, lower, upper, y):
        """Exact rule: F is piecewise linear, so 2-point Gauss-Legendre is exact per cell."""
        import numpy as np

        offset = 1/np.sqrt(3)
        result = np.zeros(lower.shape)
        # NaN inputs keep the row loop, whose operation order fixes the sign of NaN results.
        if (all(type(a) is np.ndarray and a.dtype == np.float64 for a in (lower, upper, y))
                and lower.ndim == 2 and upper.shape == lower.shape
                and y.shape == lower.shape[:1] and len(lower) <= len(self.values)
                and self.probabilities.dtype.kind in "biuf"
                and not any(np.isnan(a).any() for a in (lower, upper, y))):
            step = max(1, self._SEGMENT_BLOCK // (self.values.shape[1]*max(1, lower.shape[1])))
            # Floating-point events the caller does not ignore are reported by the
            # row loop below, once per segment as before, not once per block.
            raised = {key: "ignore" if mode == "ignore" else "raise"
                      for key, mode in np.geterr().items()}
            try:
                with np.errstate(**raised):
                    for start in range(0, len(lower), step):
                        block = slice(start, start+step)
                        self._block_integrals(lower[block], upper[block], y[block],
                                              self.values[block], self.probabilities[block],
                                              result[block], offset)
                return result
            except FloatingPointError:
                result = np.zeros(lower.shape)
        for row in range(lower.shape[0]):
            for s in range(lower.shape[1]):
                low, high = lower[row, s], upper[row, s]
                if not high > low:
                    continue
                knots = self.values[row]
                edges = np.unique(np.r_[low, high, min(max(y[row], low), high),
                                        knots[(knots > low) & (knots < high)]])
                mid, half = (edges[:-1]+edges[1:])/2, (edges[1:]-edges[:-1])/2
                truth = (y[row] <= mid).astype(float)
                for point in (mid-half*offset, mid+half*offset):
                    f = np.interp(point, knots, self.probabilities[row], left=0, right=1)
                    result[row, s] += (half*(f-truth)**2).sum()
        return result

    @staticmethod
    def _block_integrals(lower, upper, y, knots, probabilities, out, offset):
        """Add one row block's segment integrals to ``out``, all segments at once.

        Each (row, segment) gets the row loop's cells: the same sorted, deduplicated
        edges, ``np.interp`` on its own row, and each point's sum over its own cells.
        """
        import numpy as np

        rows, segments = np.nonzero(upper > lower)
        if not len(rows):
            return
        low, high = lower[rows, segments], upper[rows, segments]
        clipped = np.where(low > y[rows], low, y[rows])          # max(y, low)
        cut = np.where(high < clipped, high, clipped)             # min(..., high)
        # A sorted row's knots strictly inside (low, high) are the run first:stop.
        first, stop = np.empty((2,)+lower.shape, dtype=np.intp)
        for row in np.unique(rows):
            first[row] = np.searchsorted(knots[row], lower[row], "right")
            stop[row] = np.searchsorted(knots[row], upper[row], "left")
        first, stop = first[rows, segments], stop[rows, segments]
        count = stop-first
        pair = np.repeat(np.arange(len(rows)), count)
        rank = np.arange(len(pair))-np.repeat(np.cumsum(count)-count, count)
        inner = knots[rows[pair], first[pair]+rank]
        # Lay out the sorted edges: low, knots below cut, cut, the rest, high.
        below = np.bincount(pair[inner < cut[pair]], minlength=len(rows))
        size = count+3
        begin = np.cumsum(size)-size
        edges = np.empty(size.sum())
        edges[begin] = low
        edges[begin[pair]+1+rank+(rank >= below[pair])] = inner
        edges[begin+below+1] = cut
        edges[begin+count+2] = high
        group = np.repeat(np.arange(len(rows)), size)
        keep = np.ones(len(edges), dtype=bool)
        keep[1:] = (edges[1:] != edges[:-1]) | (group[1:] != group[:-1])
        edges, group = edges[keep], group[keep]
        cell = group[1:] == group[:-1]
        left, right, owner = edges[:-1][cell], edges[1:][cell], group[:-1][cell]
        mid, half = (left+right)/2, (right-left)/2
        truth = (y[rows[owner]] <= mid).astype(float)
        points = np.stack([mid-half*offset, mid+half*offset])
        f = np.empty_like(points)
        row_of = rows[owner]
        splits = np.flatnonzero(row_of[1:] != row_of[:-1])+1
        for a, b in zip(np.r_[0, splits], np.r_[splits, len(row_of)]):
            f[:, a:b] = np.interp(points[:, a:b], knots[row_of[a]], probabilities[row_of[a]],
                                  left=0, right=1)
        terms = half*(f-truth)**2
        # Sum each pair's run on its own, batched by run length (same pairwise sum).
        cells = np.bincount(owner, minlength=len(rows))
        start = np.cumsum(cells)-cells
        sums = np.empty((2, len(rows)))
        for n in np.unique(cells):
            pick = np.flatnonzero(cells == n)
            index = start[pick, None]+np.arange(n)
            for k in range(2):
                sums[k, pick] = terms[k][index].sum(1)
        out[rows, segments] += sums[0]
        out[rows, segments] += sums[1]

    def cdf(self, values):
        """Interpolate CDF queries, using zero/one outside the declared tails.

        Parameters
        ----------
        values : array-like
            Common or rowwise cutoffs.

        Returns
        -------
        ndarray
            Rowwise cumulative probabilities.
        """
        import numpy as np

        values = np.atleast_1d(values)
        queries = np.broadcast_to(values, (len(self.values), values.shape[-1]))
        return np.array([np.interp(q, x, p, left=0, right=1)
                         for q, x, p in zip(queries, self.values, self.probabilities)])

    def quantile(self, probabilities):
        """Interpolate inverse-CDF queries.

        Parameters
        ----------
        probabilities : array-like
            Common or rowwise probabilities in [0,1].

        Returns
        -------
        ndarray
            Rowwise quantiles.
        """
        import numpy as np

        probabilities = np.atleast_1d(probabilities)
        queries = np.broadcast_to(probabilities, self.values.shape[:1] + (probabilities.shape[-1],))
        if not np.isfinite(queries).all() or (queries < 0).any() or (queries > 1).any():
            raise ValueError("probabilities outside [0,1]")
        return np.array([np.interp(q, p, x) for q, x, p in
                         zip(queries, self.values, self.probabilities)])


class CalibratedCurve(_Curve):
    """Compose a curve with a held-out PIT calibration map.

    Parameters
    ----------
    base : curve
        Uncalibrated forecasts.
    pit : array-like
        CDF values at outcomes in a separate, already-settled calibration band.
    knots : int
        Fixed number of calibration probability knots.

    Examples
    --------
    Recalibrate a uniform curve::

        curve = CalibratedCurve(GridCurve([[0, 1]], [[0, 1]]), [.2, .6, .9], 5)
    """

    def __init__(self, base, pit, knots):
        import numpy as np

        p = np.linspace(0, 1, knots)
        x = np.quantile(pit, p)
        # Endpoint anchors retain a proper CDF, including tails absent in cal.
        self.map = GridCurve(np.r_[0., np.clip(x[1:-1], 1e-9, 1-1e-9), 1.][None, :], p[None, :])
        self.base = base

    def _arrays(self):
        return {**self.base._arrays(), "calibration_x": self.map.values,
                "calibration_p": self.map.probabilities}

    def cdf(self, values):
        """Apply the monotone map to base CDF values.

        Parameters
        ----------
        values : array-like
            Query cutoffs.

        Returns
        -------
        ndarray
            Recalibrated probabilities.
        """
        import numpy as np

        return np.interp(self.base.cdf(values), self.map.values[0], self.map.probabilities[0])

    def quantile(self, probabilities):
        """Pass inverse calibration probabilities to the base curve.

        Parameters
        ----------
        probabilities : array-like
            Query probabilities strictly inside (0,1).

        Returns
        -------
        ndarray
            Recalibrated quantiles.
        """
        import numpy as np

        p = np.interp(probabilities, self.map.probabilities[0], self.map.values[0])
        return self.base.quantile(np.clip(p, 1e-9, 1-1e-9))


class ConvexCurve(_Curve):
    """Convex combination of two row-compatible cumulative distributions.

    Parameters
    ----------
    left, right : curve
        Component distributions with the same forecast-row count.
    weight : float or array-like
        Right-component weight in the closed interval zero to one, either
        shared by all rows or one value per forecast row.

    Examples
    --------
    Average two finite grids::

        curve = ConvexCurve(GridCurve([[0, 1]], [0, 1]),
                            GridCurve([[1, 2]], [0, 1]), .5)
    """

    def __init__(self, left, right, weight):
        import numpy as np
        if not isinstance(left, _Curve) or not isinstance(right, _Curve):
            raise ValueError("invalid convex curve or weight")
        if left.cdf([0]).shape[0] != right.cdf([0]).shape[0]:
            raise ValueError("convex components must have matching rows")
        rows = left.cdf([0]).shape[0]
        if isinstance(weight, (bool, np.bool_)):
            raise ValueError("invalid convex curve weight")
        raw = np.asarray(weight)
        if raw.dtype.kind not in "fiu" or raw.ndim > 2:
            raise ValueError("invalid convex curve weight")
        if raw.ndim == 0:
            value = float(raw)
        elif raw.shape in ((rows,), (rows, 1)):
            value = np.asarray(raw, dtype=float).reshape(rows, 1)
        else:
            raise ValueError("invalid convex curve row weight shape")
        if not np.isfinite(value).all() or np.any(np.asarray(value) < 0) or np.any(np.asarray(value) > 1):
            raise ValueError("invalid convex curve weight")
        self.left, self.right, self.weight = left, right, value

    @staticmethod
    def _prefixed(prefix, values):
        return {prefix+key: value for key, value in values.items()}

    def _arrays(self):
        return {"kind": "convex", "weight": self.weight,
                **self._prefixed("left_", self.left._arrays()),
                **self._prefixed("right_", self.right._arrays())}

    def cdf(self, values):
        """Return the exact convex sum of both component CDFs."""
        return (1-self.weight)*self.left.cdf(values)+self.weight*self.right.cdf(values)

    def quantile(self, probabilities):
        """Invert the convex CDF by deterministic bisection."""
        import numpy as np
        p = np.atleast_1d(probabilities).astype(float)
        if not np.isfinite(p).all() or (p <= 0).any() or (p >= 1).any():
            raise ValueError("quantile probabilities must be strictly inside (0,1)")
        if isinstance(self.weight, float) and self.weight == 0:
            return self.left.quantile(p)
        if isinstance(self.weight, float) and self.weight == 1:
            return self.right.quantile(p)
        rows = self.cdf([0]).shape[0]
        p = np.broadcast_to(p, (rows, p.shape[-1]))
        bounds = [curve.quantile(p) for curve in (self.left, self.right)]
        lo, hi = np.minimum(*bounds), np.maximum(*bounds)
        for _ in range(60):
            mid = (lo+hi)/2
            mask = self.cdf(mid) < p
            lo = np.where(mask, mid, lo)
            hi = np.where(mask, hi, mid)
        return (lo+hi)/2


class BetaTransformedCurve(_Curve):
    """Apply a beta-CDF calibration map to a row-compatible base CDF."""

    def __init__(self, base, alpha, beta):
        import math
        if (not isinstance(base, _Curve) or isinstance(alpha, bool) or isinstance(beta, bool)
                or not math.isfinite(alpha) or not math.isfinite(beta)
                or alpha <= 0 or beta <= 0):
            raise ValueError("invalid beta-transformed curve")
        self.base, self.alpha, self.beta = base, float(alpha), float(beta)

    def cdf(self, values):
        from scipy.special import betainc
        return betainc(self.alpha, self.beta, self.base.cdf(values))

    def quantile(self, probabilities):
        import numpy as np
        from scipy.special import betaincinv
        p = np.asarray(probabilities, dtype=float)
        if not np.isfinite(p).all() or (p <= 0).any() or (p >= 1).any():
            raise ValueError("quantile probabilities must be strictly inside (0,1)")
        return self.base.quantile(betaincinv(self.alpha, self.beta, p))

    def _arrays(self):
        return {"kind": "beta_transformed", "alpha": self.alpha, "beta": self.beta,
                **{"base_"+key: value for key, value in self.base._arrays().items()}}


class CDFEstimator(ABC):
    """Array estimator seam; calibration is always supplied separately.

    Parameters
    ----------
    None
        Subclasses declare their own default-deny constructor knobs.

    Examples
    --------
    Instantiate a concrete subclass::

        model = MonotoneCDF(thresholds=[-4, -2, 0, 2, 4])
    """

    @abstractmethod
    def fit(self, x, y, cal_x, cal_y):
        """Learn from training arrays; an empirical shape may use calibration."""

    @abstractmethod
    def curve(self, x):
        """Return one curve per feature row."""

    def _validate_x(self, x):
        """Validate raw identity features before optional imputation."""


class HorizonEmpiricalCDF(CDFEstimator):
    """Training-only empirical outcomes conditioned on an exact horizon.

    Parameters
    ----------
    horizon_index, reference_index : int
        Column positions of the untransformed horizon and reference divisor.
    knots : int
        Number of empirical quantile knots, including support endpoints.

    Examples
    --------
    Name the special feature positions::

        model = HorizonEmpiricalCDF(0, 1, 401)
    """

    #: Its fit never reads the calibration rows, so a study may hand it none (ADR-0236 amendment 2).
    ignores_calibration_rows = True

    def __init__(self, horizon_index, reference_index, knots, condition_indices=None):
        self.horizon_index, self.reference_index, self.knots = horizon_index, reference_index, knots
        self.condition_indices = tuple(condition_indices or [horizon_index])

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        positions = (*self.condition_indices, self.reference_index)
        if (x.ndim != 2 or not positions or min(positions) < 0
                or max(positions) >= x.shape[1]
                or not np.isfinite(x[:, positions]).all()):
            raise ValueError("condition and reference features must be finite")

    def _keys(self, x):
        import numpy as np
        conditions = x[:, self.condition_indices]
        if type(conditions) is np.ndarray and conditions.ndim == 2 and conditions.shape[1]:
            # Zipping the columns yields the same scalar tuples without one view per row.
            return list(zip(*conditions.T))
        return [tuple(row) for row in conditions]

    def fit(self, x, y, cal_x, cal_y):
        """Learn exact-horizon raw-outcome empirical quantiles.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            Training and disjoint calibration data; calibration is unused.

        Returns
        -------
        self
            Fitted estimator.
        """
        import numpy as np

        self.p = np.linspace(0, 1, self.knots)
        raw = y * x[:, self.reference_index]
        keys = self._keys(x)
        if type(x) is not np.ndarray or x.dtype.kind not in "biufcmM":
            # Object keys may disagree between == and hash (pd.NA, mixed scalars): scan.
            self.shapes = {key: np.quantile(raw[np.array([value == key for value in keys])], self.p)
                           for key in dict.fromkeys(keys)}
            return self
        # Numeric keys: == and hash agree, so one pass groups the rows (first-seen order).
        rows = {}
        for row, key in enumerate(keys):
            rows.setdefault(key, []).append(row)
        shapes = {}
        for key, found in rows.items():
            mask = np.zeros(len(keys), dtype=bool)
            mask[found] = True
            shapes[key] = np.quantile(raw[mask], self.p)
        self.shapes = shapes
        return self

    def curve(self, x):
        """Return the exact-horizon shape in each row's standardized units.

        Parameters
        ----------
        x : array-like
            Feature rows; a horizon absent in training refuses.

        Returns
        -------
        GridCurve
            Interpolated empirical quantiles, not an assumption about unseen tails.
        """
        import numpy as np

        values = np.array([self.shapes[key] for key in self._keys(x)])
        return GridCurve(values / x[:, self.reference_index, None], self.p)


class ScaledEmpiricalCDF(CDFEstimator):
    """Ridge conditional scale with shape learned only from held-out outcomes.

    Parameters
    ----------
    alpha : float
        Ridge penalty for log absolute standardized outcomes.
    floor : float
        Positive absolute-outcome floor, not a tail truncation.
    knots : int
        Number of held-out empirical shape quantiles.

    Examples
    --------
    Regularized filtered empirical reference::

        model = ScaledEmpiricalCDF(alpha=10, floor=.02, knots=401)
    """

    def __init__(self, alpha, floor, knots):
        self.alpha, self.floor, self.knots = alpha, floor, knots

    def fit(self, x, y, cal_x, cal_y):
        """Fit scale on training and residual shape on calibration only.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            Disjoint chronological arrays.

        Returns
        -------
        self
            Fitted estimator.
        """
        import numpy as np
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        self.model = make_pipeline(StandardScaler(), Ridge(alpha=self.alpha))
        self.model.fit(x, np.log(np.maximum(abs(y), self.floor)))
        self.p = np.linspace(0, 1, self.knots)
        self.shape = np.quantile(cal_y / self._scale(cal_x), self.p)
        return self

    def _scale(self, x):
        import numpy as np

        return np.exp(np.clip(self.model.predict(x), -5, 5))

    def curve(self, x):
        """Stretch held-out shape by a conditional scale.

        Parameters
        ----------
        x : array-like
            Feature rows.

        Returns
        -------
        GridCurve
            Conditional empirical curve.
        """
        return GridCurve(self._scale(x)[:, None] * self.shape, self.p)


class MonotoneCDF(CDFEstimator):
    """One boosted binary classifier, constrained increasing in the cutoff.

    Parameters
    ----------
    thresholds : list of float
        Fixed interior standardized cutoffs. End support extends by tail_width.
    trees, leaves, min_child, threads : int
        Bounded boosting complexity and execution width.
    learning_rate, regularization, tail_width : float
        Learning rate, L2 penalty, and finite tail extension.

    Examples
    --------
    A small direct CDF::

        model = MonotoneCDF(thresholds=[-4, -2, 0, 2, 4])
    """

    def __init__(self, thresholds, trees=100, leaves=7, min_child=200,
                 threads=2, learning_rate=.05, regularization=5., tail_width=4.):
        if thresholds and any(a >= b for a, b in zip(thresholds, thresholds[1:])):
            raise ValueError("thresholds must be strictly increasing")
        if min(trees, leaves, min_child, threads, learning_rate, tail_width) <= 0 or regularization < 0:
            raise ValueError("invalid positive complexity or tail parameter")
        self.thresholds = thresholds
        self.settings = dict(n_estimators=trees, num_leaves=leaves,
                             min_child_samples=min_child, n_jobs=threads,
                             learning_rate=learning_rate, reg_lambda=regularization,
                             verbosity=-1, deterministic=True, force_col_wise=True,
                             random_state=0)
        self.tail_width = tail_width

    def _expanded(self, x):
        import numpy as np

        return np.column_stack([np.repeat(x, len(self.thresholds), axis=0),
                                np.tile(self.thresholds, len(x))])

    def fit(self, x, y, cal_x, cal_y):
        """Learn shared cutoff probabilities; calibration remains separate.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            Training and calibration arrays.

        Returns
        -------
        self
            Fitted estimator.
        """
        import numpy as np
        from lightgbm import LGBMClassifier

        self.model = LGBMClassifier(**self.settings, monotone_constraints=[0]*x.shape[1]+[1])
        self.model.fit(self._expanded(x), (y[:, None] <= np.array(self.thresholds)).ravel().astype(int))
        return self

    def curve(self, x):
        """Interpolate monotone cutoff probabilities with declared finite tails.

        Parameters
        ----------
        x : array-like
            Feature rows.

        Returns
        -------
        GridCurve
            Conditional direct CDF.
        """
        import numpy as np

        p = self.model.predict_proba(self._expanded(x))[:, 1].reshape(len(x), -1)
        if (np.diff(p, axis=1) < -1e-10).any():
            raise ValueError("monotone classifier returned crossing CDFs")
        t = self.thresholds
        grid = np.array([t[0]-self.tail_width, *t, t[-1]+self.tail_width])
        return GridCurve(np.broadcast_to(grid, (len(x), len(grid))),
                         np.column_stack([np.zeros(len(x)), p, np.ones(len(x))]))


def _decision_threshold_inventory(context):
    """Validate immutable identity-keyed, entry-known decision thresholds."""
    import numpy as np

    if not isinstance(context, (list, tuple)):
        raise ValueError("decision context must be an ordered sequence")
    inventories = []
    identities = []
    required = {"identity", "thresholds", "weights", "intervals", "status", "clock",
                "provenance_sha256"}
    for record in context:
        if not isinstance(record, dict) or set(record) != required:
            raise ValueError("invalid decision-context record")
        identity = tuple(record["identity"])
        if len(identity) != 3 or any(not isinstance(v, str) or not v for v in identity):
            raise ValueError("invalid decision-context identity")
        if record["clock"] != "after_date_close_indicative_not_executable":
            raise ValueError("executable or unknown decision clock refused")
        if (not isinstance(record["provenance_sha256"], str)
                or len(record["provenance_sha256"]) != 64
                or any(v not in "0123456789abcdef"
                       for v in record["provenance_sha256"])):
            raise ValueError("invalid decision-context provenance")
        cutoffs = np.asarray(record["thresholds"], dtype=float)
        weights = np.asarray(record["weights"], dtype=float)
        if (not isinstance(record["intervals"], list)
                or any(not isinstance(pair, list) or len(pair) != 2
                       for pair in record["intervals"])):
            raise ValueError("invalid decision-wing intervals")
        intervals = np.asarray(record["intervals"], dtype=float).reshape(-1, 2)
        if (cutoffs.ndim != 1 or weights.shape != cutoffs.shape
                or not np.isfinite(cutoffs).all() or not np.isfinite(weights).all()
                or (weights <= 0).any() or list(cutoffs) != sorted(set(cutoffs.tolist()))):
            raise ValueError("decision thresholds must be finite, unique and weighted")
        if (not np.isfinite(intervals).all()
                or (len(intervals) and (intervals[:, 0] >= intervals[:, 1]).any())):
            raise ValueError("invalid decision-wing intervals")
        if len(cutoffs):
            if record["status"] != "eligible" or not np.isclose(weights.sum(), 1.):
                raise ValueError("invalid eligible decision context")
        elif record["status"] != "no_eligible_condor":
            raise ValueError("empty decision context lacks explicit refusal")
        identities.append(identity)
        inventories.append((cutoffs, weights))
    if len(identities) != len(set(identities)):
        raise ValueError("duplicate decision-context identity")
    if len({record["provenance_sha256"] for record in context}) > 1:
        raise ValueError("mixed decision-context provenance")
    return inventories


class DecisionWeightedMonotoneCDF(MonotoneCDF):
    """Monotone LightGBM CDF trained at global and actual entry strikes.

    LightGBM's scalar custom-objective API cannot soundly express a coupled
    multi-parameter distribution. This model instead uses proper binary
    threshold log loss on a global grid plus each row's listed strikes.
    """

    def __init__(self, thresholds, decision_weight=1., global_weight=1., **settings):
        import math

        super().__init__(thresholds=thresholds, **settings)
        if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0
               for v in (decision_weight, global_weight)):
            raise ValueError("invalid decision-weighted LightGBM parameters")
        self.decision_weight = float(decision_weight)
        self.global_weight = float(global_weight)

    def fit_decision_context(self, fit_context, cal_context):
        self._fit_decisions = _decision_threshold_inventory(fit_context)
        _decision_threshold_inventory(cal_context)
        return self

    def fit(self, x, y, cal_x, cal_y):
        """Fit weighted threshold events defined before outcomes are observed."""
        import numpy as np
        from lightgbm import LGBMClassifier

        if not hasattr(self, "_fit_decisions") or len(self._fit_decisions) != len(x):
            raise ValueError("identity-keyed decision context was not attached")
        inventory = self._fit_decisions
        global_mass = self.global_weight/len(self.thresholds)
        # The vector path matches the loop bit for bit only on float64 rows:
        # the loop keeps a narrower row or outcome dtype and compares in it.
        if (not len(inventory) or len(y) != len(inventory)
                or np.asarray(x).dtype != np.float64
                or np.asarray(y).dtype != np.float64):
            expanded, labels, weights = self._expanded_events_loop(x, y, inventory, global_mass)
        else:
            expanded, labels, weights = self._expanded_events(x, y, inventory, global_mass)
        self.model = LGBMClassifier(
            **self.settings, monotone_constraints=[0]*np.asarray(x).shape[1]+[1])
        self.model.fit(expanded, np.asarray(labels, dtype=int),
                       sample_weight=np.asarray(weights, dtype=float))
        return self

    def _expanded_events(self, x, y, inventory, global_mass):
        """Each row's global then strike events as arrays, in the loop's order."""
        import numpy as np

        rows = np.asarray(x)
        thresholds = np.asarray(self.thresholds, dtype=float)
        counts = [len(self.thresholds)+len(cutoffs) for cutoffs, _ in inventory]
        cutoffs = np.concatenate([np.r_[thresholds, own] for own, _ in inventory])
        expanded = np.column_stack([np.repeat(rows, counts, axis=0), cutoffs]).astype(float)
        labels = np.repeat(np.asarray(y), counts) <= cutoffs
        weights = np.concatenate([
            np.r_[np.full(len(self.thresholds), global_mass), self.decision_weight*own]
            for _, own in inventory])
        return expanded, labels, weights

    def _expanded_events_loop(self, x, y, inventory, global_mass):
        """Expand per event, the reference path kept for an empty or ragged inventory."""
        import numpy as np

        expanded, labels, weights = [], [], []
        for row, outcome, (cutoffs, strike_weights) in zip(np.asarray(x), y, inventory):
            for cutoff in self.thresholds:
                expanded.append(np.r_[row, cutoff])
                labels.append(outcome <= cutoff)
                weights.append(global_mass)
            for cutoff, weight in zip(cutoffs, strike_weights):
                expanded.append(np.r_[row, cutoff])
                labels.append(outcome <= cutoff)
                weights.append(self.decision_weight*weight)
        return np.asarray(expanded, dtype=float), labels, weights

    def curve_decision_context(self, x, context):
        """Predict directly at every row's decision strikes, without interpolation."""
        import numpy as np

        inventory = _decision_threshold_inventory(context)
        if len(inventory) != len(x):
            raise ValueError("decision curve context length mismatch")
        knots = [np.unique(np.r_[self.thresholds, cutoffs])
                 for cutoffs, _ in inventory]
        width = max(len(values) for values in knots)+2
        values = np.empty((len(x), width), dtype=float)
        probabilities = np.empty_like(values)
        rows = np.asarray(x)
        # One predict_proba over every row's knots: trees score each event
        # row independently, so the slices equal the per-row calls exactly.
        everything = self.model.predict_proba(np.column_stack([
            np.repeat(rows, [len(cutoffs) for cutoffs in knots], axis=0),
            np.concatenate(knots)]))[:, 1]
        offset = 0
        for row, cutoffs in enumerate(knots):
            p = everything[offset:offset+len(cutoffs)]
            offset += len(cutoffs)
            if (np.diff(p) < -1e-10).any():
                raise ValueError("monotone classifier returned crossing CDFs")
            grid = np.r_[cutoffs[0]-self.tail_width, cutoffs,
                         cutoffs[-1]+self.tail_width]
            cdf = np.r_[0., p, 1.]
            values[row, :len(grid)] = grid
            probabilities[row, :len(grid)] = cdf
            values[row, len(grid):] = grid[-1]
            probabilities[row, len(grid):] = 1.
        return GridCurve(values, probabilities)

    def _research_state(self):
        return {"objective": "weighted_binary_logloss",
                "decision_weight": self.decision_weight,
                "global_weight": self.global_weight,
                "strike_weighting": "deduplicated_put_call_balanced"}


class QuantileCDF(MonotoneCDF):
    """LightGBM quantiles with rearrangement and explicit finite tails.

    Parameters
    ----------
    probabilities : list of float
        Fixed ordered quantile levels strictly inside (0,1).
    **settings : dict
        MonotoneCDF complexity settings, except thresholds.

    Examples
    --------
    A compact quantile model::

        model = QuantileCDF(probabilities=[.05, .5, .95])
    """

    def __init__(self, probabilities, **settings):
        super().__init__(thresholds=[], **settings)
        if (len(probabilities) < 2 or probabilities[0] <= 0 or probabilities[-1] >= 1
                or any(a >= b for a, b in zip(probabilities, probabilities[1:]))):
            raise ValueError("quantile levels must increase strictly inside (0,1)")
        self.probabilities = probabilities

    def fit(self, x, y, cal_x, cal_y):
        """Fit each declared quantile on the same training rows.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            Training and separate calibration arrays.

        Returns
        -------
        self
            Fitted estimator.
        """
        from lightgbm import LGBMRegressor

        self.models = [LGBMRegressor(**self.settings, objective="quantile", alpha=p).fit(x, y)
                       for p in self.probabilities]
        return self

    def curve(self, x):
        """Sort quantiles and interpolate a valid CDF with bounded tails.

        Parameters
        ----------
        x : array-like
            Feature rows.

        Returns
        -------
        GridCurve
            Repaired noncrossing quantiles.
        """
        import numpy as np

        q = np.sort(np.column_stack([model.predict(x) for model in self.models]), axis=1)
        q = np.column_stack([q[:, 0]-self.tail_width, q, q[:, -1]+self.tail_width])
        return GridCurve(q, [0., *self.probabilities, 1.])


class CatBoostQuantileCDF(CDFEstimator):
    """One native CatBoost MultiQuantile model with rearranged finite tails."""

    def __init__(self, probabilities, iterations=200, depth=6, learning_rate=.05,
                 l2_leaf_reg=5., threads=2, task_type="CPU", tail_width=4., seed=829,
                 feature_indices=None):
        import math
        if (len(probabilities) < 2 or probabilities[0] <= 0 or probabilities[-1] >= 1
                or any(a >= b for a, b in zip(probabilities, probabilities[1:]))
                or any(type(v) is not int or v < 1 for v in (iterations, depth, threads))
                or task_type not in ("CPU", "GPU") or not math.isfinite(learning_rate)
                or not math.isfinite(l2_leaf_reg) or not math.isfinite(tail_width)
                or min(learning_rate, tail_width) <= 0 or l2_leaf_reg < 0
                or type(seed) is not int or seed < 0
                or (feature_indices is not None and
                    (not feature_indices or len(set(feature_indices)) != len(feature_indices)
                     or any(type(v) is not int or v < 0 for v in feature_indices)))):
            raise ValueError("invalid CatBoost multi-quantile parameters")
        self.probabilities = tuple(float(p) for p in probabilities)
        self.tail_width = float(tail_width)
        self.feature_indices = None if feature_indices is None else tuple(feature_indices)
        self.settings = dict(iterations=iterations, depth=depth, learning_rate=learning_rate,
                             l2_leaf_reg=l2_leaf_reg, thread_count=threads,
                             task_type=task_type, random_seed=seed, verbose=False,
                             allow_writing_files=False)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        indices = getattr(self, "feature_indices", None)
        if x.ndim != 2 or (indices is not None and max(indices) >= x.shape[1]):
            raise ValueError("CatBoost feature indices outside input")

    def _features(self, x):
        import numpy as np
        x = np.asarray(x)
        return x if getattr(self, "feature_indices", None) is None else x[:, self.feature_indices]

    def fit(self, x, y, cal_x, cal_y):
        from catboost import CatBoostRegressor
        alpha = ",".join(format(p, ".12g") for p in self.probabilities)
        self.model = CatBoostRegressor(loss_function=f"MultiQuantile:alpha={alpha}",
                                       **self.settings)
        self.model.fit(self._features(x), y)
        return self

    def curve(self, x):
        import numpy as np
        q = np.asarray(self.model.predict(self._features(x)), dtype=float)
        if q.ndim == 1:
            q = q[:, None]
        if q.shape != (len(x), len(self.probabilities)) or not np.isfinite(q).all():
            raise ValueError("CatBoost returned invalid multi-quantiles")
        q = np.maximum.accumulate(q, axis=1)
        values = np.column_stack([q[:, 0]-self.tail_width, q, q[:, -1]+self.tail_width])
        return GridCurve(values, [0., *self.probabilities, 1.])


class _ActiveGridCurve(GridCurve):
    """Grid curve retaining whether each row used its option-implied proxy."""

    def __init__(self, values, probabilities, active):
        import numpy as np
        super().__init__(values, probabilities)
        self.active = np.asarray(active, dtype="uint8").reshape(-1, 1)
        if len(self.active) != len(self.values):
            raise ValueError("active proxy mask does not match curve rows")

    def _arrays(self):
        return {**super()._arrays(), "active": self.active}


class OptionImpliedTransportCDF(CDFEstimator):
    """Calibrate row-wise risk-neutral proxy quantiles with empirical fallback.

    The proxy columns are standardized terminal-return quantiles prepared from
    the entry snapshot. A shared training-only PIT map transports active rows;
    inactive rows use the unchanged conditioned empirical distribution.
    """

    def __init__(self, proxy_indices, probabilities, eligible_index,
                 condition_indices, reference_index, knots=401, tail_width=4.,
                 transport_knots=21, transport_condition_indices=None,
                 transport_prior_strength=0., transport_local_bounds=None):
        import math
        indices = [*proxy_indices, eligible_index, *condition_indices, reference_index]
        transport_indices = ([] if transport_condition_indices is None
                             else list(transport_condition_indices))
        local_bounds = ([] if transport_local_bounds is None
                        else list(transport_local_bounds))
        if (len(proxy_indices) != len(probabilities) or len(probabilities) < 2
                or any(type(v) is not int or v < 0 for v in [*indices, *transport_indices])
                or len(set(proxy_indices)) != len(proxy_indices)
                or (transport_condition_indices is not None
                    and (not transport_indices
                         or len(set(transport_indices)) != len(transport_indices)))
                or probabilities[0] <= 0 or probabilities[-1] >= 1
                or any(a >= b for a, b in zip(probabilities, probabilities[1:]))
                or type(knots) is not int or knots < 5
                or type(transport_knots) is not int
                or (transport_knots != 0 and transport_knots < 3)
                or not math.isfinite(tail_width) or tail_width <= 0
                or isinstance(transport_prior_strength, bool)
                or not math.isfinite(transport_prior_strength)
                or transport_prior_strength < 0
                or (not transport_indices and transport_prior_strength != 0)
                or (transport_local_bounds is not None
                    and (not transport_indices or len(local_bounds) != 2
                         or any(isinstance(v, bool) or not math.isfinite(v)
                                for v in local_bounds)
                         or not 0 < local_bounds[0] < local_bounds[1] < 1))):
            raise ValueError("invalid option-implied transport parameters")
        self.proxy_indices = tuple(proxy_indices)
        self.probabilities = tuple(float(p) for p in probabilities)
        self.eligible_index = eligible_index
        self.tail_width, self.transport_knots = float(tail_width), transport_knots
        self.transport_condition_indices = tuple(transport_indices)
        self.transport_prior_strength = float(transport_prior_strength)
        self.transport_local_bounds = (None if not local_bounds
                                       else tuple(float(v) for v in local_bounds))
        self.output_knots = knots
        if not condition_indices:
            raise ValueError("option-implied fallback needs conditioning fields")
        self.fallback = HorizonEmpiricalCDF(condition_indices[0], reference_index, knots,
                                            condition_indices=condition_indices)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        checked = (*self.proxy_indices, self.eligible_index,
                   *self.transport_condition_indices)
        if x.ndim != 2 or max(checked) >= x.shape[1]:
            raise ValueError("proxy indices outside input")
        active = x[:, self.eligible_index]
        if not np.isin(active, [0, 1]).all():
            raise ValueError("proxy eligibility must be binary")
        q = x[:, self.proxy_indices]
        if (not np.isfinite(q[active == 1]).all()
                or (np.diff(q[active == 1], axis=1) < 0).any()):
            raise ValueError("active proxy quantiles must be finite and ordered")
        if (self.transport_condition_indices
                and not np.isfinite(x[:, self.transport_condition_indices]).all()):
            raise ValueError("transport conditions must be finite")
        self.fallback._validate_x(x)

    def proxy_curve(self, quantiles):
        """Build the raw proxy curve without fitting or consulting outcomes.

        Parameters
        ----------
        quantiles : array-like
            Finite ordered quantiles, one column per declared probability.

        Returns
        -------
        GridCurve
            Raw standardized proxy with the declared linear tails.

        Raises
        ------
        ValueError
            Quantiles are nonfinite, unordered or have the wrong width.
        """
        import numpy as np

        q = np.asarray(quantiles, dtype=float)
        if (q.ndim != 2 or q.shape[1] != len(self.probabilities)
                or not np.isfinite(q).all() or (np.diff(q, axis=1) < 0).any()):
            raise ValueError("invalid proxy quantiles")
        x = np.zeros((len(q), max(self.proxy_indices) + 1))
        x[:, self.proxy_indices] = q
        return self._proxy(x)

    def _proxy(self, x):
        import numpy as np
        q = np.asarray(x, dtype=float)[:, self.proxy_indices]
        q = np.maximum.accumulate(q, axis=1)
        values = np.column_stack([q[:, 0]-self.tail_width, q, q[:, -1]+self.tail_width])
        return GridCurve(values, [0., *self.probabilities, 1.])

    def fit(self, x, y, cal_x, cal_y):
        import numpy as np
        self._validate_x(x)
        self.fallback.fit(x, y, cal_x, cal_y)
        active = np.asarray(x)[:, self.eligible_index] == 1
        if not active.any():
            raise ValueError("no eligible option-implied training rows")
        pit = self._proxy(np.asarray(x)[active]).cdf(np.asarray(y)[active, None])[:, 0]
        if self.transport_knots:
            p = np.linspace(0, 1, self.transport_knots)
            knots = np.quantile(pit, p)
            self.transport_x = np.r_[0., np.clip(knots[1:-1], 1e-9, 1-1e-9), 1.]
            self.transport_p = p
        else:
            self.transport_x = self.transport_p = np.array([0., 1.])
        self.group_transports = {}
        if self.transport_condition_indices:
            conditions = np.asarray(x)[active][:, self.transport_condition_indices]
            for condition in np.unique(conditions, axis=0):
                mask = (conditions == condition).all(axis=1)
                local = np.quantile(pit[mask], self.transport_p)
                local = np.r_[0., np.clip(local[1:-1], 1e-9, 1-1e-9), 1.]
                weight = mask.sum()/(mask.sum()+self.transport_prior_strength)
                shrunk = weight*local + (1-weight)*self.transport_x
                self.group_transports[tuple(condition.tolist())] = np.maximum.accumulate(shrunk)
        return self

    def curve(self, x):
        import numpy as np
        self._validate_x(x)
        x = np.asarray(x)
        active = x[:, self.eligible_index] == 1
        p = np.linspace(0, 1, self.output_knots)
        fallback = self.fallback.curve(x).quantile(p)
        values = fallback.copy()
        if active.any():
            global_mapped = np.interp(p, self.transport_p, self.transport_x)
            mapped = np.tile(global_mapped, (active.sum(), 1))
            if self.transport_condition_indices:
                conditions = x[active][:, self.transport_condition_indices]
                for row, condition in enumerate(conditions):
                    transport = self.group_transports.get(tuple(condition.tolist()))
                    if transport is not None:
                        local = np.interp(p, self.transport_p, transport)
                        if self.transport_local_bounds is not None:
                            lo, hi = self.transport_local_bounds
                            middle = (p > lo) & (p < hi)
                            lower = np.interp(lo, self.transport_p, self.transport_x)
                            upper = np.interp(hi, self.transport_p, self.transport_x)
                            local[~middle] = global_mapped[~middle]
                            local[middle] = np.clip(local[middle], lower, upper)
                            local = np.maximum.accumulate(local)
                        mapped[row] = local
            mapped = np.clip(mapped, 0., 1.)
            proxy = self._proxy(x[active])
            lo, hi = self.probabilities[0], self.probabilities[-1]
            empirical = self.fallback.curve(x[active])
            left_anchor = proxy.quantile([lo])[:, 0]
            right_anchor = proxy.quantile([hi])[:, 0]
            empirical_at_left = empirical.cdf(left_anchor[:, None])[:, 0]
            empirical_at_right = empirical.cdf(right_anchor[:, None])[:, 0]
            raw_probability = mapped.copy()
            left = raw_probability < lo
            right = raw_probability > hi
            if left.any():
                raw_probability[left] *= np.repeat(
                    empirical_at_left[:, None]/lo, len(p), axis=1)[left]
            if right.any():
                raw_probability[right] = 1.-(1.-raw_probability[right])*np.repeat(
                    (1.-empirical_at_right)[:, None]/(1.-hi), len(p), axis=1)[right]
            raw_probability = np.clip(raw_probability, 0., 1.)
            spliced = empirical.quantile(raw_probability)
            middle = (mapped >= lo) & (mapped <= hi)
            proxy_values = proxy.quantile(mapped)
            spliced[middle] = proxy_values[middle]
            values[active] = np.maximum.accumulate(spliced, axis=1)
        return _ActiveGridCurve(values, p, active)


def _label_free_endpoint(path, params):
    if not isinstance(path, str) or path.count(":") != 1 or not isinstance(params, dict):
        raise ValueError("invalid endpoint declaration")
    module, name = path.split(":", 1)
    estimator = getattr(importlib.import_module(module), name)
    if getattr(estimator, "consumes_calibration_labels", False):
        raise ValueError("nested endpoint cannot consume calibration labels")
    return estimator(**params)


def _weighted_quantiles(values, probabilities, weights):
    import numpy as np
    values, probabilities, weights = (np.asarray(value, dtype=float)
                                      for value in (values, probabilities, weights))
    order = np.argsort(values, kind="stable")
    values, weights = values[order], weights[order]
    total = weights.sum()
    if not len(values) or not np.isfinite(values).all() or not np.isfinite(weights).all() \
            or (weights < 0).any() or total <= 0:
        raise ValueError("invalid weighted quantile inputs")
    cumulative = (np.cumsum(weights)-.5*weights)/total
    return np.interp(probabilities, cumulative, values, left=values[0], right=values[-1])


class DynamicPITRecalibratedCDF(CDFEstimator):
    """Causal rolling PIT recalibration with delayed-label admission."""

    consumes_calibration_labels = True

    def __init__(self, endpoint_class, endpoint_params, knots=401, map_knots=21,
                 half_life_days=90., lookback_days=1095, prior_strength=50.,
                 minimum_rows=50):
        import math
        if (type(knots) is not int or knots < 5 or type(map_knots) is not int
                or map_knots < 3 or isinstance(half_life_days, bool)
                or not math.isfinite(half_life_days) or half_life_days <= 0
                or type(lookback_days) is not int or lookback_days < 1
                or isinstance(prior_strength, bool) or not math.isfinite(prior_strength)
                or prior_strength < 0 or type(minimum_rows) is not int or minimum_rows < 2):
            raise ValueError("invalid dynamic PIT parameters")
        self.endpoint = _label_free_endpoint(endpoint_class, endpoint_params)
        self.knots, self.map_knots = knots, map_knots
        self.half_life_days, self.lookback_days = float(half_life_days), lookback_days
        self.prior_strength, self.minimum_rows = float(prior_strength), minimum_rows

    def _validate_x(self, x):
        self.endpoint._validate_x(x)

    def _map(self, pit, weights=None):
        import numpy as np
        p = np.linspace(0., 1., self.map_knots)
        x = (np.quantile(pit, p) if weights is None
             else _weighted_quantiles(pit, p, weights))
        return np.r_[0., np.clip(x[1:-1], 1e-9, 1-1e-9), 1.]

    def fit(self, x, y, cal_x, cal_y):
        import numpy as np
        self._validate_x(x); self._validate_x(cal_x)
        self.endpoint.fit(x, y, cal_x, cal_y)
        self.cal_pit = self.endpoint.curve(cal_x).cdf(np.asarray(cal_y)[:, None])[:, 0]
        if len(self.cal_pit) < 2 or not np.isfinite(self.cal_pit).all():
            raise ValueError("insufficient finite calibration PIT rows")
        self.map_p = np.linspace(0., 1., self.map_knots)
        self.global_map_x = self._map(self.cal_pit)
        self.cal_context = None
        self.admitted_rows_by_date = []
        return self

    def fit_context(self, calibration, date_field, end_field):
        import pandas as pd
        if len(calibration) != len(self.cal_pit):
            raise ValueError("calibration context length mismatch")
        _validate_temporal_frame(calibration, date_field, end_field)
        self.cal_context = pd.DataFrame({
            "date": pd.to_datetime(calibration[date_field]).to_numpy(),
            "end": pd.to_datetime(calibration[end_field]).to_numpy(),
            "pit": self.cal_pit})
        return self

    def _curve_from_maps(self, base, maps):
        import numpy as np
        p = np.linspace(0., 1., self.knots)
        mapped = np.array([np.interp(p, self.map_p, row) for row in maps])
        values = base.quantile(np.clip(mapped, 1e-9, 1-1e-9))
        return GridCurve(np.maximum.accumulate(values, axis=1), p)

    def curve(self, x):
        import numpy as np
        self._validate_x(x)
        maps = np.tile(self.global_map_x, (len(x), 1))
        return self._curve_from_maps(self.endpoint.curve(x), maps)

    def curve_context(self, x, dates, ends, outcomes):
        import numpy as np
        import pandas as pd
        if self.cal_context is None:
            raise ValueError("dynamic PIT temporal context was not fitted")
        self._validate_x(x)
        dates = pd.to_datetime(np.asarray(dates)).to_numpy()
        ends = pd.to_datetime(np.asarray(ends)).to_numpy()
        outcomes = np.asarray(outcomes, dtype=float)
        if (dates.shape != (len(x),) or ends.shape != (len(x),)
                or outcomes.shape != (len(x),) or not np.isfinite(outcomes).all()
                or np.any(ends <= dates)):
            raise ValueError("invalid forecast temporal context")
        base = self.endpoint.curve(x)
        validation_pit = base.cdf(outcomes[:, None])[:, 0]
        maps = np.tile(self.global_map_x, (len(x), 1))
        admitted = []
        for date in np.unique(dates):
            matured_cal = self.cal_context.end.to_numpy() < date
            prior = (self._map(self.cal_context.pit.to_numpy()[matured_cal])
                     if matured_cal.sum() >= 2 else self.map_p)
            cal_age = (date-self.cal_context.date.to_numpy()).astype("timedelta64[D]").astype(int)
            cal_mask = ((self.cal_context.end.to_numpy() < date) & (cal_age >= 0)
                        & (cal_age <= self.lookback_days))
            val_age = (date-dates).astype("timedelta64[D]").astype(int)
            val_mask = ((ends < date) & (val_age >= 0) & (val_age <= self.lookback_days))
            pit = np.r_[self.cal_context.pit.to_numpy()[cal_mask], validation_pit[val_mask]]
            age = np.r_[cal_age[cal_mask], val_age[val_mask]]
            admitted.append(int(len(pit)))
            local = prior
            if len(pit) >= self.minimum_rows:
                weights = np.exp2(-age/self.half_life_days)
                proposal = self._map(pit, weights)
                effective = weights.sum()**2/np.square(weights).sum()
                shrink = effective/(effective+self.prior_strength)
                local = np.maximum.accumulate(
                    shrink*proposal+(1.-shrink)*prior)
            maps[dates == date] = local
        self.admitted_rows_by_date = admitted
        return self._curve_from_maps(base, maps)

    def _research_state(self):
        return {"half_life_days": self.half_life_days,
                "lookback_days": self.lookback_days,
                "prior_strength": self.prior_strength,
                "minimum_rows": self.minimum_rows,
                "admitted_rows_by_date": self.admitted_rows_by_date}


class BetaTransformedPoolCDF(CDFEstimator):
    """Finite-grid beta-transformed CDF pool selected on calibration labels."""

    consumes_calibration_labels = True

    def __init__(self, left_class, left_params, right_class, right_params,
                 index_indices, cell_indices, knots, weights, alphas, betas,
                 tail_probability=.1, crps_weight=1., tail_weight=1.):
        import math
        grids = (weights, alphas, betas)
        if (not index_indices or not cell_indices or not set(index_indices).issubset(cell_indices)
                or any(type(v) is not int or v < 0 for v in [*index_indices, *cell_indices])
                or type(knots) is not int or knots < 11
                or any(not isinstance(g, (list, tuple)) or not g for g in grids)
                or any(isinstance(v, bool) or not math.isfinite(v)
                       for g in grids for v in g)
                or any(not 0 <= v <= 1 for v in weights)
                or any(v <= 0 for g in (alphas, betas) for v in g)
                or not 0 < tail_probability < .5
                or any(isinstance(v, bool) or not math.isfinite(v) or v < 0
                       for v in (crps_weight, tail_weight))
                or crps_weight+tail_weight <= 0):
            raise ValueError("invalid beta pool parameters")
        self.left = _label_free_endpoint(left_class, left_params)
        self.right = _label_free_endpoint(right_class, right_params)
        self.index_indices, self.cell_indices = tuple(index_indices), tuple(cell_indices)
        self.knots = knots
        self.weights, self.alphas, self.betas = tuple(weights), tuple(alphas), tuple(betas)
        self.tail_probability = float(tail_probability)
        self.crps_weight, self.tail_weight = float(crps_weight), float(tail_weight)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if x.ndim != 2 or max((*self.index_indices, *self.cell_indices)) >= x.shape[1]:
            raise ValueError("index or cell indices outside input")
        groups = x[:, self.index_indices]
        if not np.isfinite(x[:, self.cell_indices]).all() or not np.isin(groups, [0, 1]).all() \
                or not (groups.sum(1) == 1).all():
            raise ValueError("invalid index/cell metadata")
        self.left._validate_x(x); self.right._validate_x(x)

    @staticmethod
    def _row_scores(curve, outcomes, probabilities, tail_probability):
        import numpy as np
        q = curve.quantile(probabilities)
        residual = outcomes[:, None]-q
        pinball = (probabilities[None, :]-(residual < 0))*residual
        crps = 2*np.mean(pinball, axis=1)
        lower = 2*np.mean(pinball[:, probabilities <= tail_probability], axis=1)
        upper = 2*np.mean(pinball[:, probabilities >= 1-tail_probability], axis=1)
        return crps, lower, upper

    def _calibration_pool(self, left, right, weight):
        """Build one deterministic dense CDF grid; avoid repeated inversions."""
        import numpy as np
        p = (np.arange(self.knots)+.5)/self.knots
        values = np.sort(np.concatenate([left.quantile(p), right.quantile(p)], axis=1), axis=1)
        span = np.maximum(values[:, -1]-values[:, 0], 1.)
        values = np.column_stack([values[:, 0]-span, values, values[:, -1]+span])
        probabilities = ConvexCurve(left, right, weight).cdf(values)
        probabilities[:, 0], probabilities[:, -1] = 0., 1.
        return GridCurve(values, np.maximum.accumulate(probabilities, axis=1))

    def fit(self, x, y, cal_x, cal_y):
        import itertools
        import numpy as np
        self._validate_x(x); self._validate_x(cal_x)
        self.left.fit(x, y, cal_x, cal_y); self.right.fit(x, y, cal_x, cal_y)
        cells = np.asarray(cal_x)[:, self.cell_indices]
        _, cell = np.unique(cells, axis=0, return_inverse=True)
        counts = np.bincount(cell)
        row_weight = 1./(len(counts)*counts[cell])
        p = (np.arange(self.knots)+.5)/self.knots
        choices = []
        left, right = self.left.curve(cal_x), self.right.curve(cal_x)
        for weight in self.weights:
            pooled = self._calibration_pool(left, right, weight)
            for alpha, beta in itertools.product(self.alphas, self.betas):
                curve = BetaTransformedCurve(pooled, alpha, beta)
                crps, lower, upper = self._row_scores(curve, np.asarray(cal_y), p,
                                                       self.tail_probability)
                score = np.dot(row_weight, self.crps_weight*crps
                                + self.tail_weight*(lower+upper)/2)
                choices.append((float(score), float(weight), float(alpha), float(beta)))
        self.selected = min(choices)
        return self

    def curve(self, x):
        self._validate_x(x)
        _, weight, alpha, beta = self.selected
        return BetaTransformedCurve(ConvexCurve(self.left.curve(x), self.right.curve(x), weight),
                                    alpha, beta)

    def _research_state(self):
        score, weight, alpha, beta = self.selected
        return {"objective": score, "weight": weight, "alpha": alpha, "beta": beta,
                "grid_candidates": len(self.weights)*len(self.alphas)*len(self.betas)}


class SemiparametricGPDTailCDF(CDFEstimator):
    """Preserve an endpoint center and attach partially pooled GPD tails."""

    def __init__(self, endpoint_class, endpoint_params, index_indices, knots=401,
                 splice_probabilities=(.1, .9), minimum_exceedances=30,
                 prior_strength=50., shape_bounds=(-.4, .8), probability_floor=1e-5,
                 anchor_batch_size=8192):
        import math
        if (not index_indices or any(type(v) is not int or v < 0 for v in index_indices)
                or type(knots) is not int or knots < 11
                or len(splice_probabilities) != 2
                or not 0 < splice_probabilities[0] < .5 < splice_probabilities[1] < 1
                or type(minimum_exceedances) is not int or minimum_exceedances < 3
                or isinstance(prior_strength, bool) or not math.isfinite(prior_strength)
                or prior_strength < 0 or len(shape_bounds) != 2
                or not -1 < shape_bounds[0] < shape_bounds[1] < 1
                or not 0 < probability_floor < min(splice_probabilities[0],
                                                   1-splice_probabilities[1])
                or type(anchor_batch_size) is not int or anchor_batch_size < 1):
            raise ValueError("invalid semiparametric GPD parameters")
        if not isinstance(endpoint_class, str) or endpoint_class.count(":") != 1 \
                or not isinstance(endpoint_params, dict):
            raise ValueError("invalid GPD endpoint declaration")
        module, name = endpoint_class.split(":", 1)
        self.endpoint = getattr(importlib.import_module(module), name)(**endpoint_params)
        self.index_indices, self.knots = tuple(index_indices), knots
        self.splice_probabilities = tuple(float(v) for v in splice_probabilities)
        self.minimum_exceedances = minimum_exceedances
        self.prior_strength = float(prior_strength)
        self.shape_bounds = tuple(float(v) for v in shape_bounds)
        self.probability_floor = float(probability_floor)
        self.anchor_batch_size = anchor_batch_size

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if x.ndim != 2 or max(self.index_indices) >= x.shape[1]:
            raise ValueError("index indices outside input")
        groups = x[:, self.index_indices]
        if not np.isin(groups, [0, 1]).all() or not (groups.sum(1) == 1).all():
            raise ValueError("index identities must be one-hot")
        self.endpoint._validate_x(x)

    def _fit_tail(self, excess):
        import numpy as np
        from scipy.stats import genpareto
        excess = np.asarray(excess, dtype=float)
        if len(excess) < self.minimum_exceedances or not np.isfinite(excess).all() \
                or (excess <= 0).any():
            return None
        shape, _, scale = genpareto.fit(excess, floc=0.)
        shape = float(np.clip(shape, *self.shape_bounds))
        scale = float(max(scale, np.finfo(float).eps))
        return shape, scale

    def _anchor_quantiles(self, x):
        """Read only splice anchors through bounded endpoint predictions."""
        import numpy as np
        probabilities = list(self.splice_probabilities)
        return np.vstack([
            self.endpoint.curve(x[start:start+self.anchor_batch_size]).quantile(probabilities)
            for start in range(0, len(x), self.anchor_batch_size)
        ])

    def fit(self, x, y, cal_x, cal_y):
        import numpy as np
        self._validate_x(x)
        self.endpoint.fit(x, y, cal_x, cal_y)
        y = np.asarray(y, dtype=float)
        lo, hi = self.splice_probabilities
        anchors = self._anchor_quantiles(x)
        left_all, right_all = anchors[:, 0]-y, y-anchors[:, 1]
        self.global_tails = (self._fit_tail(left_all[left_all > 0]),
                             self._fit_tail(right_all[right_all > 0]))
        if any(value is None for value in self.global_tails):
            raise ValueError("insufficient global tail exceedances")
        groups = np.asarray(x)[:, self.index_indices].argmax(1)
        self.group_tails, self.group_diagnostics = [], []
        for group in range(len(self.index_indices)):
            mask = groups == group
            local = [self._fit_tail(tail[mask & (tail > 0)])
                     for tail in (left_all, right_all)]
            fitted, fallback = [], False
            for side, global_fit in zip(local, self.global_tails):
                if side is None:
                    fitted.append(global_fit); fallback = True
                else:
                    count = int((mask & ((left_all if len(fitted) == 0 else right_all) > 0)).sum())
                    weight = count/(count+self.prior_strength)
                    fitted.append(tuple(weight*a+(1-weight)*b
                                        for a, b in zip(side, global_fit)))
            self.group_tails.append(tuple(fitted))
            self.group_diagnostics.append({
                "index_position": group, "fallback": "global" if fallback else "pooled",
                "left_shape": fitted[0][0], "left_scale": fitted[0][1],
                "right_shape": fitted[1][0], "right_scale": fitted[1][1]})
        return self

    def curve(self, x):
        import numpy as np
        from scipy.stats import genpareto
        self._validate_x(x)
        p = np.linspace(0., 1., self.knots)
        safe = np.clip(p, self.probability_floor, 1-self.probability_floor)
        base = self.endpoint.curve(x)
        values = base.quantile(safe)
        lo, hi = self.splice_probabilities
        anchors = base.quantile([lo, hi])
        groups = np.asarray(x)[:, self.index_indices].argmax(1)
        for row, group in enumerate(groups):
            left, right = self.group_tails[group]
            mask = p < lo
            conditional = np.clip(1-safe[mask]/lo, 0, 1-self.probability_floor)
            values[row, mask] = anchors[row, 0]-genpareto.ppf(
                conditional, left[0], loc=0, scale=left[1])
            mask = p > hi
            conditional = np.clip((safe[mask]-hi)/(1-hi), 0, 1-self.probability_floor)
            values[row, mask] = anchors[row, 1]+genpareto.ppf(
                conditional, right[0], loc=0, scale=right[1])
        return GridCurve(np.maximum.accumulate(values, axis=1), p)

    def _research_state(self):
        return {"splice_probabilities": list(self.splice_probabilities),
                "anchor_batch_size": self.anchor_batch_size,
                "global": {"left": list(self.global_tails[0]),
                           "right": list(self.global_tails[1])},
                "groups": self.group_diagnostics}


class TailConstrainedQuantileBlendCDF(CDFEstimator):
    """Calibration-only, per-index quantile blend with incumbent tail guards."""

    consumes_calibration_labels = True
    anchors = (0.05, 0.50, 0.95)

    def __init__(self, incumbent_class, incumbent_params, option_class, option_params,
                 index_indices, cell_indices, knots, left_weights, center_weights,
                 right_weights, tolerance=1e-12):
        import math

        classes = (incumbent_class, option_class)
        mappings = (incumbent_params, option_params)
        grids = (left_weights, center_weights, right_weights)
        if (any(not isinstance(value, str) or value.count(":") != 1 for value in classes)
                or any(not isinstance(value, dict) for value in mappings)
                or not isinstance(index_indices, (list, tuple)) or not index_indices
                or not isinstance(cell_indices, (list, tuple)) or not cell_indices
                or any(type(v) is not int or v < 0 for v in [*index_indices, *cell_indices])
                or len(set(index_indices)) != len(index_indices)
                or len(set(cell_indices)) != len(cell_indices)
                or not set(index_indices).issubset(cell_indices)
                or type(knots) is not int or knots < 3
                or isinstance(tolerance, bool) or not math.isfinite(tolerance)
                or tolerance < 0):
            raise ValueError("invalid tail-constrained blend parameters")
        normalized = []
        for grid in grids:
            if (not isinstance(grid, (list, tuple)) or not grid
                    or any(isinstance(v, bool) or not math.isfinite(v)
                           or not 0 <= v <= 1 for v in grid)):
                raise ValueError("blend weight grids must be finite and bounded")
            values = tuple(float(v) for v in grid)
            if len(set(values)) != len(values) or tuple(sorted(values)) != values or 0. not in values:
                raise ValueError("blend weight grids must be sorted, unique and include zero")
            normalized.append(values)

        metadata = set(cell_indices) - set(index_indices)
        if not metadata:
            raise ValueError("actual-DTE cell metadata is required")

        def declared_indices(value):
            found = set()
            if isinstance(value, dict):
                for name, child in value.items():
                    if name.endswith("_index") and type(child) is int:
                        found.add(child)
                    elif name.endswith("_indices") and isinstance(child, (list, tuple)):
                        found.update(v for v in child if type(v) is int)
                    found.update(declared_indices(child))
            elif isinstance(value, (list, tuple)):
                for child in value:
                    found.update(declared_indices(child))
            return found

        if any(metadata & declared_indices(params) for params in mappings):
            raise ValueError("cell metadata must be excluded from endpoint predictors")
        self.incumbent_class, self.option_class = classes
        self.incumbent_params, self.option_params = (dict(v) for v in mappings)
        self.index_indices, self.cell_indices = tuple(index_indices), tuple(cell_indices)
        self.knots, self.weight_grids, self.tolerance = knots, tuple(normalized), float(tolerance)
        self.incumbent = self._endpoint(incumbent_class, self.incumbent_params)
        self.option = self._endpoint(option_class, self.option_params)

    @staticmethod
    def _endpoint(path, params):
        module, name = path.split(":", 1)
        estimator = getattr(importlib.import_module(module), name)
        if getattr(estimator, "consumes_calibration_labels", False):
            raise ValueError("nested endpoint cannot consume calibration labels")
        return estimator(**params)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if x.ndim != 2 or max((*self.index_indices, *self.cell_indices)) >= x.shape[1]:
            raise ValueError("index or cell indices outside input")
        cells = x[:, self.cell_indices]
        groups = x[:, self.index_indices]
        if not np.isfinite(cells).all():
            raise ValueError("reporting cell metadata must be finite")
        if (not np.isin(groups, [0, 1]).all() or not (groups.sum(1) == 1).all()):
            raise ValueError("index identities must be finite binary one-hot")
        self.incumbent._validate_x(x)
        self.option._validate_x(x)

    @staticmethod
    def _blend(incumbent, option, probabilities, weights):
        import numpy as np
        if all(weight == 0 for weight in weights):
            return np.asarray(incumbent).copy()
        if all(weight == 1 for weight in weights):
            return np.asarray(option).copy()
        curve_weight = np.interp(probabilities, TailConstrainedQuantileBlendCDF.anchors,
                                 weights, left=weights[0], right=weights[-1])
        return np.maximum.accumulate(
            incumbent + curve_weight[None, :] * (option - incumbent), axis=1)

    @staticmethod
    def _endpoint_quantiles(curve, probabilities):
        """Discretize strict-interior quantiles and extrapolate finite endpoints."""
        import numpy as np
        middle = curve.quantile(probabilities[1:-1])
        left = middle[:, :1] - (middle[:, 1:2] - middle[:, :1])
        right = middle[:, -1:] + (middle[:, -1:] - middle[:, -2:-1])
        return np.maximum.accumulate(np.column_stack([left, middle, right]), axis=1)

    @staticmethod
    def _row_scores(values, probabilities, outcomes):
        import numpy as np
        residual = outcomes[:, None] - values
        pinball = (probabilities[None, :] - (residual < 0)) * residual
        return 2 * np.trapezoid(pinball, probabilities, axis=1)

    @staticmethod
    def _tail_deviation(values, probabilities, outcomes):
        import numpy as np
        pit = GridCurve(values, probabilities).cdf(outcomes[:, None])[:, 0]
        return (abs(float(np.mean(pit < .05)) - .05),
                abs(float(np.mean(pit > .95)) - .05))

    def fit(self, x, y, cal_x, cal_y):
        import itertools
        import numpy as np

        self._validate_x(x); self._validate_x(cal_x)
        y, cal_y = np.asarray(y, dtype=float), np.asarray(cal_y, dtype=float)
        if (y.shape != (len(x),) or cal_y.shape != (len(cal_x),)
                or not len(cal_y) or not np.isfinite(y).all() or not np.isfinite(cal_y).all()):
            raise ValueError("invalid training or calibration labels")
        self.incumbent.fit(x, y, cal_x, cal_y)
        self.option.fit(x, y, cal_x, cal_y)
        p = np.linspace(0., 1., self.knots)
        incumbent = self._endpoint_quantiles(self.incumbent.curve(cal_x), p)
        option = self._endpoint_quantiles(self.option.curve(cal_x), p)
        groups = np.asarray(cal_x)[:, self.index_indices].argmax(1)
        cells = np.asarray(cal_x)[:, self.cell_indices]
        self.weights_by_index = np.zeros((len(self.index_indices), 3))
        self.calibration_diagnostics = []
        self.calibration_row_weights_by_index = []
        for group in range(len(self.index_indices)):
            mask = groups == group
            if not mask.any():
                raise ValueError("calibration fold missing an index")
            _, cell = np.unique(cells[mask], axis=0, return_inverse=True)
            counts = np.bincount(cell)
            row_weight = 1. / (len(counts) * counts[cell])
            self.calibration_row_weights_by_index.append(row_weight.copy())
            guard = self._tail_deviation(incumbent[mask], p, cal_y[mask])
            feasible = []
            for weights in itertools.product(*self.weight_grids):
                values = self._blend(incumbent[mask], option[mask], p, weights)
                tails = self._tail_deviation(values, p, cal_y[mask])
                if all(tails[i] <= guard[i] + self.tolerance for i in range(2)):
                    score = float(np.dot(row_weight,
                                         self._row_scores(values, p, cal_y[mask])))
                    feasible.append((score, sum(weights), tuple(weights), tails))
            if not feasible:
                raise ValueError("tail-constrained blend has no feasible candidate")
            score, _, weights, tails = min(feasible)
            self.weights_by_index[group] = weights
            self.calibration_diagnostics.append({
                "index_position": group, "weights": list(weights), "objective": score,
                "incumbent_tail_deviation": list(guard), "selected_tail_deviation": list(tails),
                "calibration_n": int(mask.sum()), "calibration_cells": int(len(counts)),
                "feasible_candidates": int(len(feasible)),
            })
        return self

    def curve(self, x):
        import numpy as np
        self._validate_x(x)
        p = np.linspace(0., 1., self.knots)
        incumbent = self._endpoint_quantiles(self.incumbent.curve(x), p)
        option = self._endpoint_quantiles(self.option.curve(x), p)
        groups = np.asarray(x)[:, self.index_indices].argmax(1)
        values = np.empty_like(incumbent)
        for group, weights in enumerate(self.weights_by_index):
            mask = groups == group
            values[mask] = self._blend(incumbent[mask], option[mask], p, weights)
        return GridCurve(values, p)

    def _research_state(self):
        """Return JSON-safe fitted calibration state for fold-level evidence."""
        return {"anchors": list(self.anchors),
                "weights_by_index": self.weights_by_index.tolist(),
                "calibration_diagnostics": self.calibration_diagnostics}


class PCAAugmentedCDF(CDFEstimator):
    """Append train-only principal components before fitting a declared estimator."""

    def __init__(self, estimator_class, estimator_params, pca_indices, components):
        if (not isinstance(estimator_class, str) or ":" not in estimator_class
                or not isinstance(estimator_params, dict)
                or not isinstance(pca_indices, (list, tuple)) or not pca_indices
                or any(type(value) is not int or value < 0 for value in pca_indices)
                or len(set(pca_indices)) != len(pca_indices)
                or type(components) is not int or not 0 < components <= len(pca_indices)
                or estimator_class.endswith(":PCAAugmentedCDF")):
            raise ValueError("invalid PCA augmentation parameters")
        self.estimator_class = estimator_class
        self.estimator_params = dict(estimator_params)
        self.pca_indices = tuple(pca_indices)
        self.components = components

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if (x.ndim != 2 or max(self.pca_indices) >= x.shape[1]
                or np.isinf(x[:, self.pca_indices]).any()):
            raise ValueError("PCA feature indices outside finite input")

    def _augment(self, x):
        import numpy as np
        x = np.asarray(x, dtype=float)
        scores = self.pca.transform(self.scaler.transform(x[:, self.pca_indices]))
        return np.column_stack([x, scores])

    def fit(self, x, y, cal_x, cal_y):
        from sklearn.decomposition import PCA
        from sklearn.preprocessing import StandardScaler
        self._validate_x(x); self._validate_x(cal_x)
        self.scaler = StandardScaler().fit(x[:, self.pca_indices])
        self.pca = PCA(n_components=self.components, svd_solver="full").fit(
            self.scaler.transform(x[:, self.pca_indices]))
        module, name = self.estimator_class.split(":", 1)
        self.estimator = getattr(importlib.import_module(module), name)(**self.estimator_params)
        self.estimator.fit(self._augment(x), y, self._augment(cal_x), cal_y)
        return self

    def curve(self, x):
        self._validate_x(x)
        return self.estimator.curve(self._augment(x))

    def _equivalence_state(self):
        state = self.estimator._equivalence_state()
        return {**state, "pca_components": self.pca.components_.tolist(),
                "pca_mean": self.scaler.mean_.tolist(),
                "pca_scale": self.scaler.scale_.tolist()}


class QuantileForestCDF(CDFEstimator):
    """Finite-grid conditional CDF from a mean-split quantile forest.

    Parameters
    ----------
    knots, trees, min_child, threads, seed : int
        Discretization and bounded forest controls.
    max_features : float
        Feature fraction per split.
    max_samples_leaf : int or None
        Optional retained samples per leaf; None retains the full leaf sample.

    Examples
    --------
    A small CPU forest::

        model = QuantileForestCDF(101, trees=100, min_child=20, threads=2)
    """

    def __init__(self, knots, trees=100, min_child=20, max_features=.5,
                 max_samples_leaf=None, threads=2, seed=829, feature_indices=None):
        import math
        values = (knots, trees, min_child, threads, seed)
        if (any(type(value) is not int for value in values) or knots < 3
                or min(trees, min_child, threads) < 1 or seed < 0
                or isinstance(max_features, bool) or not math.isfinite(max_features)
                or not 0 < max_features <= 1
                or (max_samples_leaf is not None
                    and (type(max_samples_leaf) is not int or max_samples_leaf < 1))
                or (feature_indices is not None and
                    (not feature_indices or len(set(feature_indices)) != len(feature_indices)
                     or any(type(v) is not int or v < 0 for v in feature_indices)))):
            raise ValueError("invalid quantile-forest parameters")
        self.knots, self.trees, self.min_child = knots, trees, min_child
        self.max_features, self.threads, self.seed = max_features, threads, seed
        self.max_samples_leaf = max_samples_leaf
        self.feature_indices = None if feature_indices is None else tuple(feature_indices)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if (x.ndim != 2 or (self.feature_indices is not None
                            and max(self.feature_indices) >= x.shape[1])):
            raise ValueError("quantile-forest feature indices outside input")

    def _features(self, x):
        import numpy as np
        x = np.asarray(x)
        return x if self.feature_indices is None else x[:, self.feature_indices]

    def fit(self, x, y, cal_x, cal_y):
        """Fit one quantile-regression forest on training rows only."""
        from quantile_forest import RandomForestQuantileRegressor
        self.model = RandomForestQuantileRegressor(
            n_estimators=self.trees, min_samples_leaf=self.min_child,
            max_samples_leaf=self.max_samples_leaf,
            max_features=self.max_features, n_jobs=self.threads,
            random_state=self.seed)
        self.model.fit(self._features(x), y)
        return self

    def curve(self, x):
        """Return the declared finite-support forest discretization."""
        import numpy as np
        p = np.linspace(0, 1, self.knots)
        values = np.asarray(self.model.predict(self._features(x), quantiles=p.tolist()), dtype=float)
        if values.ndim == 1:
            values = values[:, None]
        values = np.maximum.accumulate(values, axis=1)
        return GridCurve(values, p)


class NGBoostCDF(CDFEstimator):
    """Normal NGBoost distribution trained with the CRP score.

    Parameters
    ----------
    trees, depth, min_child, seed : int
        Bounded boosting and base-tree controls.
    learning_rate, minibatch_frac, col_sample, tol : float
        NGBoost optimization controls.

    Examples
    --------
    A compact normal booster::

        model = NGBoostCDF(trees=100, depth=2, min_child=20)
    """

    def __init__(self, trees=100, depth=2, min_child=20, learning_rate=.03,
                 minibatch_frac=.8, col_sample=1., tol=1e-4, seed=829):
        import math
        ints = (trees, depth, min_child, seed)
        floats = (learning_rate, minibatch_frac, col_sample, tol)
        if (any(type(value) is not int for value in ints) or min(ints[:3]) < 1 or seed < 0
                or any(isinstance(value, bool) or not math.isfinite(value) for value in floats)
                or learning_rate <= 0 or tol < 0
                or not 0 < minibatch_frac <= 1 or not 0 < col_sample <= 1):
            raise ValueError("invalid NGBoost parameters")
        self.trees, self.depth, self.min_child = trees, depth, min_child
        self.learning_rate, self.minibatch_frac = learning_rate, minibatch_frac
        self.col_sample, self.tol, self.seed = col_sample, tol, seed

    def fit(self, x, y, cal_x, cal_y):
        """Fit Normal NGBoost with CRPScore on training rows only."""
        from ngboost import NGBRegressor
        from ngboost.distns import Normal
        from ngboost.scores import CRPScore
        from sklearn.tree import DecisionTreeRegressor
        base = DecisionTreeRegressor(max_depth=self.depth,
                                     min_samples_leaf=self.min_child,
                                     random_state=self.seed)
        self.model = NGBRegressor(
            Dist=Normal, Score=CRPScore, Base=base, natural_gradient=True,
            n_estimators=self.trees, learning_rate=self.learning_rate,
            minibatch_frac=self.minibatch_frac, col_sample=self.col_sample,
            verbose=False, tol=self.tol, random_state=self.seed)
        self.model.fit(x, y)
        return self

    def curve(self, x):
        """Return the fitted analytic normal distribution per row."""
        import numpy as np
        params = self.model.pred_dist(x).params
        loc, scale = np.asarray(params["loc"]), np.asarray(params["scale"])
        return MixtureCurve(np.ones((len(loc), 1)), loc[:, None], scale[:, None])


class _EagerBatch:
    """One mini-batch's forward, loss, backward and clip, run op by op (the reference path).

    Parameters
    ----------
    owner : MixtureMLPCDF
        The estimator whose ``_train_batch`` is the step.
    model : torch.nn.Module
        The network being trained.
    optimizer : torch.optim.Optimizer
        The optimizer whose gradients the step fills; it is stepped by the caller.
    tensors : tuple
        The full ``(features, targets, heads)`` tensors the step gathers from.
    context : object
        The owner's training context.

    Examples
    --------
    One epoch's steps, the caller stepping the optimizer::

        stepper = _EagerBatch(estimator, model, optimizer, (xx, yy, hh), context)
        loss, code = stepper.run(order[:512])
        optimizer.step()
    """

    path = "eager"

    def __init__(self, owner, model, optimizer, tensors, context):
        self.owner, self.model, self.optimizer = owner, model, optimizer
        self.tensors, self.context = tensors, context
        self.fallback = None

    def run(self, ix):
        """Return the batch's ``(loss, fault code)`` with ``model`` gradients filled."""
        return self.owner._train_batch(
            self.model, self.optimizer, self.tensors, ix, self.context)


class _GraphStepDiffers(RuntimeError):
    """The replayed graph and the eager step disagreed by at least one bit."""


class _GraphedBatch(_EagerBatch):
    """The same step replayed from one CUDA graph for full batches (ADR-0270).

    The graph holds forward, loss, backward and gradient clipping for the fixed
    full-batch shape, with the row indices as its only input; the optimizer step
    stays outside it, eager, so the update arithmetic is untouched. A shorter
    last batch runs eagerly. The graph executes the very kernels the eager step
    launches, so the losses and weights are bit-identical. Capture runs a few
    warm-up steps, then restores the weights, buffers and random generators it
    touched, so the training that follows starts exactly where the eager path would.
    Before use, one replay is compared bit for bit with one eager step on the same
    rows and random stream; the build is undone if they differ.

    Raises
    ------
    _GraphStepDiffers
        When that check finds any difference.
    Exception
        Whatever warm-up or capture raises (an operation that cannot be captured,
        out of memory): the caller then trains eagerly.
    """

    path = "cuda_graph"
    _WARMUP_STEPS = 3

    def __init__(self, owner, model, optimizer, tensors, context):
        super().__init__(owner, model, optimizer, tensors, context)
        import torch
        device = tensors[0].device
        self.batch = owner.batch_size
        self.parameters = list(model.parameters())
        # Streams, the capture and the replay belong to the device the data lives on.
        with torch.cuda.device(device):
            self.index = torch.arange(self.batch, device=device)
            saved = {k: v.detach().clone() for k, v in model.state_dict().items()}
            generators = (torch.get_rng_state(), torch.cuda.get_rng_state(device))
            captured = built = False
            try:
                self._capture()
                captured = True
                self._verify(generators, device)
                built = True
            finally:
                try:
                    if not captured:
                        self._heal_generator(device)
                finally:
                    self._restore(saved, generators, device, built)
        self.gradients = [p.grad for p in self.parameters]
        self._detached = False

    def _restore(self, saved, generators, device, built):
        """Put back the weights, buffers and generators capture touched; drop dead gradients."""
        import torch
        with torch.no_grad():
            for key, value in self.model.state_dict().items():
                value.copy_(saved[key])
        torch.set_rng_state(generators[0])
        torch.cuda.set_rng_state(generators[1], device)
        if not built:
            # A failed build can leave gradients pointing into a freed graph pool.
            for parameter in self.parameters:
                parameter.grad = None

    def _verify(self, generators, device):
        """Replay once and compare with one eager step on the same rows and random stream.

        Raises
        ------
        _GraphStepDiffers
            When the replayed loss, fault code or any gradient differs by one bit.
        """
        import torch
        torch.cuda.set_rng_state(generators[1], device)
        torch.set_rng_state(generators[0])
        self.graph.replay()
        torch.cuda.synchronize(device)
        # A parameter the forward never reads has no gradient (None) on both sides.
        replayed = (self.loss.clone(), self.code.clone(),
                    [None if p.grad is None else p.grad.clone() for p in self.parameters])
        static = [p.grad for p in self.parameters]
        torch.cuda.set_rng_state(generators[1], device)
        torch.set_rng_state(generators[0])
        loss, code = self._eager(self.index)
        torch.cuda.synchronize(device)
        same = (torch.equal(replayed[0], loss) and torch.equal(replayed[1], code)
                and all((a is None and p.grad is None)
                        or (a is not None and p.grad is not None and torch.equal(a, p.grad))
                        for a, p in zip(replayed[2], self.parameters)))
        for parameter, gradient in zip(self.parameters, static):
            parameter.grad = gradient
        if not same:
            raise _GraphStepDiffers("graph_step_differs")

    def _eager(self, ix):
        """Run the eager step on the main stream; its autograd nodes were made on the side one."""
        with warnings.catch_warnings():
            # The mismatch is benign here (autograd syncs the two streams) and torch
            # warns about it on every first eager step after a side-stream capture.
            warnings.filterwarnings("ignore", message=".*AccumulateGrad node")
            return super().run(ix)

    @staticmethod
    def _heal_generator(device):
        """Leave graph-capture mode in the device's random generator after a failed capture.

        A capture that dies midway leaves the generator believing a capture is
        still open, so every later random draw (the next epoch's permutation)
        raises; one small successful capture clears it.
        """
        import torch
        with torch.cuda.graph(torch.cuda.CUDAGraph()):
            torch.zeros(1, device=device)

    def _capture(self):
        """Warm up on a side stream, then record one full-batch step."""
        import torch
        side = torch.cuda.Stream()
        side.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(side):
            for _ in range(self._WARMUP_STEPS):
                super().run(self.index)
        torch.cuda.current_stream().wait_stream(side)
        self.graph = torch.cuda.CUDAGraph()
        # The capture stream is the warm-up stream: one autograd stream throughout.
        with torch.cuda.graph(self.graph, stream=side):
            self.loss, self.code = super().run(self.index)

    def run(self, ix):
        """Replay the graph for a full batch; run any other size eagerly."""
        if len(ix) != self.batch:
            self._detached = True
            return self._eager(ix)
        if self._detached:
            for parameter, gradient in zip(self.parameters, self.gradients):
                parameter.grad = gradient
            self._detached = False
        self.index.copy_(ix)
        self.graph.replay()
        return self.loss, self.code


class _PatienceStop:
    """Early-stopping rule over a monitored loss, with best-weight restore.

    One instance per fitted network. ``exhausted`` records an epoch's loss and
    says whether ``patience`` epochs have passed without a STRICT improvement;
    ``restore`` puts the best epoch's weights back.
    """

    def __init__(self, patience):
        self.patience, self.history, self.best, self.best_epoch = patience, [], None, 0

    def exhausted(self, loss, model):
        import math
        if not math.isfinite(loss):
            raise ValueError("nonfinite monitored loss")
        self.history.append(loss)
        if self.best is None or loss < self.best:
            self.best, self.best_epoch = loss, len(self.history)
            self.state = self._snapshot(model)
        return len(self.history)-self.best_epoch >= self.patience

    def _snapshot(self, model):
        """Return a copy of the weights ``restore`` puts back."""
        return {k: v.detach().clone() for k, v in model.state_dict().items()}

    def restore(self, model):
        model.load_state_dict(self.state)


class _RoundPatienceStop(_PatienceStop):
    """The same rule over boosting rounds: the best round count IS the state."""

    def _snapshot(self, model):
        """Keep nothing: the booster is truncated at ``best_epoch`` rounds."""
        return None


#: The positive standardized scale floor of every mixture parameter transform.
_MIN_SCALE = .1

#: Hidden activation name -> ``torch.nn`` class name: the one vocabulary of
#: ``mlp_stack`` and ``MixtureMLPCDF``.
MLP_ACTIVATIONS = {"tanh": "Tanh", "relu": "ReLU", "silu": "SiLU"}


def mlp_stack(features, hidden, activation, dropout, outputs):
    """Build the plain MLP trunk-plus-linear-head that ``MixtureMLPCDF`` trains.

    Parameters
    ----------
    features : int
        Input width.
    hidden : list of int
        One width per hidden layer, in order (positive).
    activation : str
        A key of ``MLP_ACTIVATIONS``.
    dropout : float
        Dropout probability in ``[0, 1)`` after each hidden activation; 0 adds none.
    outputs : int
        Width of the final linear layer (positive).

    Returns
    -------
    torch.nn.Sequential
        On the CPU; the caller moves it. Layers are created in the order
        Linear, activation, [Dropout] per hidden width, then the head, so a
        fixed torch seed gives the same weights as before this was public.

    Raises
    ------
    ValueError
        For an unknown activation, a non-positive or non-integer width, an
        empty ``hidden``, or a dropout outside ``[0, 1)``.

    Examples
    --------
    A two-layer ReLU trunk with a six-wide head::

        net = mlp_stack(5, [16, 16], "relu", 0.1, 6)
    """
    import torch
    widths = [features, *hidden, outputs] if isinstance(hidden, (list, tuple)) else None
    if (activation not in MLP_ACTIVATIONS or not widths or len(widths) < 3
            or any(type(v) is not int or v <= 0 for v in widths)
            or isinstance(dropout, bool) or not 0 <= dropout < 1):
        raise ValueError("invalid MLP stack settings")
    act = getattr(torch.nn, MLP_ACTIVATIONS[activation])
    layers = []
    for width in hidden:
        layers.extend([torch.nn.Linear(features, width), act()])
        if dropout:
            layers.append(torch.nn.Dropout(dropout))
        features = width
    layers.append(torch.nn.Linear(features, outputs))
    return torch.nn.Sequential(*layers)


def mixture_parts(output, min_scale):
    """Split raw mixture outputs into log-weights, means and positive scales.

    Parameters
    ----------
    output : torch.Tensor
        ``(rows, 3 * K)`` raw logits, means and pre-softplus scales, concatenated.
    min_scale : float
        Positive floor added to every softplus scale.

    Returns
    -------
    tuple of torch.Tensor
        ``(log_weights, means, scales)``, each ``(rows, K)``; log-weights are a
        log-softmax over components and scales exceed ``min_scale``.

    Examples
    --------
    Decode a head's output for three components::

        logw, mu, sigma = mixture_parts(head(x), 0.1)
    """
    import torch
    logits, means, raw_scale = output.chunk(3, dim=1)
    return (torch.log_softmax(logits, dim=1), means,
            torch.nn.functional.softplus(raw_scale) + min_scale)


class _MixtureParameterCDF(CDFEstimator):
    """Estimator predicting ``3 * components`` raw mixture parameters per row.

    Owns what the network and boosted mixtures share: task-head routing from
    raw one-hot columns (``head_features``), the plain-input column pick
    (``feature_indices``), the raw-to-mixture transform (log-softmax weights,
    means, softplus scales above ``min_scale``) and the deterministic context.
    Subclasses set ``head_features`` (tuple), ``feature_indices`` (tuple or
    None), ``min_scale``, ``device`` and ``deterministic``.

    Examples
    --------
    A concrete member::

        model = MixtureMLPCDF(components=3, device="cpu")
    """

    @staticmethod
    def _checked_heads(head_features):
        """Return head positions as a tuple, refusing empty, repeated or negative ones."""
        if head_features is not None and (not head_features or len(set(head_features)) != len(head_features)
                or any(type(v) is not int or v < 0 for v in head_features)):
            raise ValueError("invalid head feature positions")
        return tuple(head_features or ())

    @staticmethod
    def _checked_indices(feature_indices):
        """Return the input column pick as a tuple or None, refusing a malformed one."""
        if (feature_indices is not None and
                (not isinstance(feature_indices, (list, tuple)) or not feature_indices
                 or any(type(v) is not int or v < 0 for v in feature_indices)
                 or len(set(feature_indices)) != len(feature_indices))):
            raise ValueError("invalid feature indices")
        return None if feature_indices is None else tuple(feature_indices)

    @staticmethod
    def _finite(value):
        """Say whether a knob is a finite real number (never a bool): the one numeric-knob rule."""
        import math
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))

    @classmethod
    def _shared_settings_ok(cls, components, batch_size, learning_rate, min_scale, deterministic):
        """Say whether the knobs every mixture estimator shares hold: positive counts, rates, a bool."""
        return (all(type(v) is int and v >= 1 for v in (components, batch_size))
                and all(cls._finite(v) and v > 0 for v in (learning_rate, min_scale))
                and type(deterministic) is bool)

    @staticmethod
    def _checked_patience(patience):
        """Return patience, refusing anything but an integer >= 1 or None."""
        if patience is not None and (type(patience) is not int or patience < 1):
            raise ValueError("invalid patience: an integer >= 1 or absent")
        return patience

    @staticmethod
    def _checked_device(requested, deterministic):
        """Return the concrete device for a request, refusing what this machine cannot honour.

        ``"auto"`` is resolved here, once (CUDA, else MPS, else CPU). An explicit
        ``"mps"`` that is not available is refused rather than run elsewhere;
        explicit CUDA keeps torch's own error at first use, as before.
        Deterministic training is refused on MPS: torch's deterministic-algorithms
        switch and the cuDNN flags do not constrain Metal kernels, so the run
        would claim a guarantee nothing enforces.
        """
        device = resolve_device(requested)
        if _is_mps(device):
            import torch
            mps = getattr(torch.backends, "mps", None)
            if mps is None or not mps.is_available():
                raise ValueError("device mps requested but MPS is not available")
            if deterministic:
                raise ValueError("deterministic training is not supported on MPS: "
                                 "Metal kernels carry no determinism guarantee")
        return device

    def _was_auto(self):
        """Say whether the weights were fitted under ``"auto"``.

        A fitted estimator answers by its own request. A restored one answers by what its checkpoint
        recorded, never by the ``device=`` of the restore: an ``"auto"`` checkpoint restored with an
        explicit device stays auto, and an explicit one restored with ``"auto"`` stays explicit, so
        that re-saving neither forgets nor invents what it was and where it was fitted.
        """
        if self.restored:
            return self.checkpoint_request == AUTO_DEVICE
        return self.device_requested == AUTO_DEVICE

    def _wide(self, tensor):
        """Return a float64 copy of a tensor; MPS has no float64, so it is made on the host."""
        return tensor.cpu().double() if _is_mps(self.device) else tensor.double()

    def _refuse_head_inputs(self):
        """Refuse task columns that would also enter the model as plain inputs."""
        if self.head_features and (self.feature_indices is None
                                   or set(self.head_features) & set(self.feature_indices)):
            raise ValueError(f"{type(self).__name__} head_features must be excluded from "
                             "feature_indices: a task column routes its head and is never "
                             "a plain input")

    def check_deterministic_environment(self):
        """Refuse deterministic CUDA training in a process launched without a fixed cuBLAS workspace.

        Nothing to check for a non-deterministic estimator or a device other than CUDA. The fit
        applies this rule when it starts; a caller that cannot afford the refusal arriving later
        (an experiment whose cells would each be skipped for it) calls it up front.

        Raises
        ------
        ValueError
            ``deterministic`` on a CUDA device with ``CUBLAS_WORKSPACE_CONFIG`` not ``:4096:8`` or
            ``:16:8`` in the environment the process was launched with.
        """
        import os
        if (self.deterministic and self.device.startswith("cuda")
                and os.environ.get("CUBLAS_WORKSPACE_CONFIG") not in (":4096:8", ":16:8")):
            raise ValueError("deterministic CUDA requires CUBLAS_WORKSPACE_CONFIG before launch")

    def _deterministic_context(self):
        from contextlib import contextmanager
        import torch

        @contextmanager
        def configured():
            if not self.deterministic:
                yield
                return
            self.check_deterministic_environment()
            old_algorithms = torch.are_deterministic_algorithms_enabled()
            old_cudnn = getattr(torch.backends.cudnn, "deterministic", False)
            old_benchmark = getattr(torch.backends.cudnn, "benchmark", False)
            torch.use_deterministic_algorithms(True)
            torch.backends.cudnn.deterministic = True
            torch.backends.cudnn.benchmark = False
            try:
                yield
            finally:
                torch.use_deterministic_algorithms(old_algorithms)
                torch.backends.cudnn.deterministic = old_cudnn
                torch.backends.cudnn.benchmark = old_benchmark
        return configured()

    def fit(self, x, y, cal_x, cal_y):
        """Fit the subclass's ``_fit`` under the deterministic context.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            Training and separate calibration arrays. The calibration rows are
            read only when ``patience`` is set, as the stop rule's monitor.

        Returns
        -------
        self
            The fitted estimator (networks, or LightGBM text truncated at the
            kept round), retained for exact CDF queries.

        Raises
        ------
        ValueError
            What ``_fit`` refuses: unattached context, unseen calibration heads,
            a nonfinite loss or gradient, patience not exhausted within the
            ceiling, and the booster's own (a task too rare to bin, a start scale
            at ``min_scale``, a design LightGBM cannot split).
        """
        with self._deterministic_context():
            return self._fit(x, y, cal_x, cal_y)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if self.head_features:
            if x.ndim != 2 or max(self.head_features) >= x.shape[1]:
                raise ValueError("head feature positions outside input")
            ids = x[:, self.head_features]
            if (not np.isfinite(ids).all() or not np.isin(ids, [0, 1]).all()
                    or not (ids.sum(1) == 1).all()):
                raise ValueError("head identifiers must be finite binary one-hot")

    def _heads(self, x):
        import numpy as np
        self._validate_x(x)
        return np.asarray(x)[:, self.head_features].argmax(1) if self.head_features else np.zeros(len(x), dtype=int)

    def _features(self, x):
        import numpy as np
        x = np.asarray(x)
        if x.ndim != 2 or (self.feature_indices is not None
                            and max(self.feature_indices) >= x.shape[1]):
            raise ValueError("feature indices outside input")
        return x if self.feature_indices is None else x[:, self.feature_indices]

    def _parts(self, output):
        return mixture_parts(output, self.min_scale)


class MixtureMLPCDF(_MixtureParameterCDF):
    """Small Gaussian mixture MLP ensemble trained with log likelihood.

    Parameters
    ----------
    components, hidden, epochs, batch_size : int
        Component count, two-layer width, passes and batch size.
    seeds : list of int
        Independently fitted networks, averaged as a mixture, never best-seed selected.
    device : str
        ``"cuda"``, ``"mps"`` or ``"cpu"`` is strict: a device that is not there is an
        error, never a silent CPU run. ``"auto"`` resolves once, at construction, to
        CUDA if available, else MPS, else CPU; ``device`` then holds the resolved
        device and ``device_requested`` what was asked.

        A different device is a different numerical run, not a rounding of the same one.
        Mini-batch shuffling (``torch.randperm(device=...)``) and dropout draw from each
        device's own random generator, so the same seed gives different batches and masks on
        CUDA, MPS and CPU and the fitted weights differ materially, not by float noise;
        the results are comparable in distribution, never bit for bit. MPS in addition
        has no float64: the compute dtype there is float32 (targets and loss contexts are
        narrowed), so predictions carry that rounding, and a label such as
        ``y <= threshold`` for an outcome within float32 rounding of a strike can fall on
        the other side than in float64, which changes a decision loss's target for that row.
        ``deterministic=True`` is refused on MPS (and on ``"auto"`` where it resolves to
        MPS), as Metal kernels carry no determinism guarantee. A Gaussian ``decision_log`` term
        is refused on MPS (``torch.special.log_ndtr`` is not implemented there). The hot paths
        are only checked on TorchCDF and this class; ``torch.cuda`` features (graphs, cache
        release) stay CUDA-only.
    learning_rate, weight_decay, min_scale : float
        Optimizer controls and positive standardized scale floor.
    activation, dropout, head_features : str, float, list or None
        Hidden activation, dropout probability, and raw one-hot task columns.
        A list for hidden declares individual layer widths; an integer keeps
        the legacy two-layer architecture. Heads share only the trunk.
    patience : int or None
        Absent trains exactly ``epochs``. An integer >= 1 watches the training
        objective on the calibration rows after every epoch, restores the best
        epoch's weights and stops once ``patience`` epochs bring no strict
        improvement. That is the only exit: ``epochs`` becomes a ceiling, and
        reaching it first raises. The calibration rows then steer training, so
        a PIT map fitted on them is refused by the study.

    Examples
    --------
    Three-component CPU research candidate::

        model = MixtureMLPCDF(components=3, device="cpu")
    """

    def __init__(self, components=3, hidden=32, epochs=20, batch_size=1024,
                 seeds=(11, 29), device="cuda", learning_rate=.001,
                 weight_decay=.01, min_scale=_MIN_SCALE, activation="tanh", dropout=0.,
                 head_features=None, deterministic=False, left_cdf_weight=0.,
                 left_cdf_bounds=(-6., 0.), left_cdf_points=61, feature_indices=None,
                 patience=None, max_parameters=None, mask_constant_features=False,
                 training_telemetry=False):
        import math
        widths = [hidden, hidden] if type(hidden) is int else hidden
        if (not isinstance(widths, (list, tuple)) or not widths
                or any(type(v) is not int or v <= 0 for v in [epochs, *widths])
                or not self._shared_settings_ok(components, batch_size, learning_rate, min_scale,
                                                deterministic)
                or not all(self._finite(v) for v in [weight_decay, dropout]) or weight_decay < 0
                or not 0 <= dropout < 1 or activation not in MLP_ACTIVATIONS
                or not seeds or any(type(v) is not int for v in seeds) or len(set(seeds)) != len(seeds)):
            raise ValueError("invalid mixture training parameters")
        head_features = self._checked_heads(head_features)
        if (isinstance(left_cdf_weight, bool) or not math.isfinite(left_cdf_weight)
                or left_cdf_weight < 0 or not isinstance(left_cdf_bounds, (list, tuple))
                or len(left_cdf_bounds) != 2
                or any(isinstance(v, bool) or not math.isfinite(v) for v in left_cdf_bounds)
                or left_cdf_bounds[0] >= left_cdf_bounds[1] or left_cdf_bounds[1] > 0
                or type(left_cdf_points) is not int or left_cdf_points < 2):
            raise ValueError("invalid left CDF training parameters")
        feature_indices = self._checked_indices(feature_indices)
        if max_parameters is not None and (type(max_parameters) is not int or max_parameters < 1):
            raise ValueError("max_parameters must be a positive integer")
        if type(mask_constant_features) is not bool or type(training_telemetry) is not bool:
            raise ValueError("mask and telemetry controls must be bool")
        self.max_parameters = max_parameters
        self.mask_constant_features = mask_constant_features
        self.training_telemetry = training_telemetry
        self.patience = self._checked_patience(patience)
        self.components, self.hidden, self.epochs = components, tuple(widths), epochs
        self.batch_size, self.seeds = batch_size, seeds
        self.device_requested, self.device = device, self._checked_device(device, deterministic)
        self.fit_device, self.checkpoint_request, self.restored = self.device, None, False
        self.learning_rate, self.weight_decay, self.min_scale = learning_rate, weight_decay, min_scale
        self.activation, self.dropout = activation, dropout
        self.head_features = head_features
        self.deterministic = deterministic
        self.left_cdf_weight = float(left_cdf_weight)
        self.left_cdf_bounds = tuple(float(v) for v in left_cdf_bounds)
        self.left_cdf_points = left_cdf_points
        self.feature_indices = feature_indices

    def _activation(self):
        """Return the configured hidden activation's torch module class."""
        import torch
        return getattr(torch.nn, MLP_ACTIVATIONS[self.activation])

    def _build_module(self, features):
        return mlp_stack(features, self.hidden, self.activation, self.dropout,
                         3*self.components*max(1, len(self.head_features))).to(self.device)

    def _forward(self, model, x, heads):
        import torch
        output = model(x).reshape(len(x), max(1, len(self.head_features)), 3*self.components)
        return self._parts(output[torch.arange(len(x), device=x.device), heads])

    def _logp(self, y, mu, sigma):
        return _GaussianFamily({"kind": _GaussianFamily.KIND}).log_density(y, mu, sigma)

    def _left_cdf_score(self, y, logw, mu, sigma):
        """Finite-grid CDF Brier score for a standardized left-tail interval."""
        import math
        import torch
        grid = torch.linspace(*self.left_cdf_bounds, self.left_cdf_points,
                              dtype=mu.dtype, device=mu.device)
        z = (grid[None, None, :] - mu[:, :, None]) / (sigma[:, :, None] * math.sqrt(2.))
        cdf = (logw.exp()[:, :, None] * (.5 * (1. + torch.erf(z)))).sum(1)
        observed = (y <= grid[None, :]).to(cdf.dtype)
        return (cdf - observed).square().mean()

    def _training_context(self, x):
        """Return optional immutable tensors used by subclass penalties."""
        return None

    def _monitor_context(self, cal_x):
        """Return the context the stop rule's loss reads on the calibration rows."""
        if type(self)._training_context is not MixtureMLPCDF._training_context:
            raise ValueError(f"{type(self).__name__} has no calibration-row context: "
                             "patience is unsupported")
        return None

    def _monitor_set(self, cal_x, cal_y):
        """Return the calibration rows as tensors, scaled by the TRAINING scaler."""
        import numpy as np
        import torch
        heads = self._heads(cal_x)
        if not set(heads).issubset(self.seen_heads):
            raise ValueError("unseen head in the calibration rows")
        return (torch.tensor(self._scaled_features(cal_x),
                             dtype=torch.float32, device=self.device),
                self._target_tensor(np.asarray(cal_y)),
                torch.tensor(heads, dtype=torch.long, device=self.device),
                self._monitor_context(cal_x))

    def _monitor_loss(self, model, monitor):
        """Return the training objective averaged over the calibration rows."""
        import torch
        xx, yy, hh, context = monitor
        modes = [(module, module.training) for module in model.modules()]
        try:
            model.eval()
            total = 0.
            with torch.no_grad():
                for start in range(0, len(xx), self.batch_size):
                    ix = torch.arange(start, min(start+self.batch_size, len(xx)), device=self.device)
                    logw, mu, sigma = self._forward(model, xx[ix], hh[ix])
                    total += self._objective_loss(
                        yy[ix], logw, mu, sigma, ix, context).item()*len(ix)
            return total/len(xx)
        finally:
            # Restore each flag without recursively overwriting mixed child modes.
            for module, training in modes:
                module.training = training

    def _extra_training_loss(self, y, logw, mu, sigma, indices, context):
        """Return an optional proper-score addend for one mini-batch."""
        return None

    def _objective_loss(self, y, logw, mu, sigma, indices, context):
        import torch
        loss = -torch.logsumexp(logw+self._logp(y, mu, sigma), dim=1).mean()
        if self.left_cdf_weight:
            loss = loss + self.left_cdf_weight*self._left_cdf_score(y, logw, mu, sigma)
        extra = self._extra_training_loss(y, logw, mu, sigma, indices, context)
        return loss if extra is None else loss + extra

    def _curve(self, weights, means, scales):
        return MixtureCurve(weights, means, scales)

    def _target_tensor(self, y):
        import torch
        return torch.tensor(y[:, None], dtype=torch.float32, device=self.device)

    #: What ``_refuse_fault`` says for each fault code ``_train_batch`` reports.
    _FAULTS = {1: "nonfinite mixture likelihood", 2: "nonfinite mixture gradient"}

    def _train_batch(self, model, optimizer, tensors, ix, context):
        """Run one mini-batch's forward, loss, backward and clip; return (loss, fault code)."""
        import torch
        xx, yy, hh = tensors
        logw, mu, sigma = self._forward(model, xx[ix], hh[ix])
        loss = self._objective_loss(yy[ix], logw, mu, sigma, ix, context)
        optimizer.zero_grad()
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(model.parameters(), 5.)
        # The first fault of an epoch is read once at its end: no host sync per step.
        code = torch.where(torch.isfinite(loss), torch.where(torch.isfinite(norm), 0, 2), 1)
        return loss, code

    def _graph_capable(self, model):
        """Say whether training may replay a CUDA graph: a CUDA device and a training-mode net."""
        return self.device.startswith("cuda") and model.training

    def _batch_stepper(self, model, optimizer, tensors, context):
        """Return the step runner: a CUDA graph when capturable, else the eager reference."""
        arguments = (self, model, optimizer, tensors, context)
        if not self._graph_capable(model) or len(tensors[0]) < self.batch_size:
            return _EagerBatch(*arguments)
        try:
            return _GraphedBatch(*arguments)
        except Exception as error:
            stepper = _EagerBatch(*arguments)
            # A fixed code and the exception class only: no message reaches a hashed file.
            stepper.fallback = ("graph_step_differs" if isinstance(error, _GraphStepDiffers)
                                else f"capture_failed: {type(error).__name__}")
            return stepper

    def _refuse_fault(self, fault):
        """Raise the first non-finite fault an epoch recorded (a zero code is clean)."""
        code = int(fault.item())
        if code:
            raise ValueError(self._FAULTS[code])

    def _fit(self, x, y, cal_x, cal_y):
        import gc
        import torch
        from sklearn.preprocessing import StandardScaler

        self._checkpoint_ready = False
        # this fit, here, is the new provenance
        self.fit_device, self.checkpoint_request, self.restored = self.device, None, False
        self._validate_x(cal_x)
        self._features(cal_x)
        heads = self._heads(x)
        features = self._features(x)
        self.seen_heads = set(heads)
        hh = torch.tensor(heads, dtype=torch.long, device=self.device)
        self.scaler = StandardScaler().fit(features)
        xx = torch.tensor(self._scaled_features(x), dtype=torch.float32, device=self.device)
        yy = self._target_tensor(y)
        training_context = self._training_context(x)
        monitor = None if self.patience is None else self._monitor_set(cal_x, cal_y)
        self.models, self.losses, self.monitor_losses, self.best_epochs = [], [], [], []
        self.training_diagnostics, self.step_paths, self.parameters_moved = [], [], []
        diagnostic_monitor = (self._monitor_set(cal_x, cal_y)
                              if self.training_telemetry and monitor is None else monitor)
        for seed in self.seeds:
            torch.manual_seed(seed)
            model = self._build_module(features.shape[1])
            parameter_count = sum(p.numel()*(2 if p.is_complex() else 1) for p in model.parameters() if p.requires_grad)
            if self.max_parameters is not None and parameter_count > self.max_parameters:
                raise ValueError(f"parameter budget exceeded: {parameter_count} > {self.max_parameters}")
            initial = [p.detach().clone() for p in model.parameters()]
            epoch_zero = (self._monitor_loss(model, diagnostic_monitor)
                          if self.training_telemetry else None)
            steps = 0
            optimizer = torch.optim.AdamW(model.parameters(), lr=self.learning_rate,
                                          weight_decay=self.weight_decay)
            losses = []
            stop = None if monitor is None else _PatienceStop(self.patience)
            stepper = self._batch_stepper(model, optimizer, (xx, yy, hh), training_context)
            self.step_paths.append(stepper.path)
            for _ in range(self.epochs):
                order = torch.randperm(len(xx), device=self.device)
                # Epoch sums stay on the device: one host read per epoch, not three per step.
                # MPS has no float64: its sum is made on the host (see ``_HostLossSum``).
                total = _loss_sum(self.device)
                fault = torch.zeros((), dtype=torch.int64, device=self.device)
                for start in range(0, len(xx), self.batch_size):
                    ix = order[start:start+self.batch_size]
                    loss, code = stepper.run(ix)
                    optimizer.step()
                    steps += 1
                    total.add(loss, len(ix))
                    fault = torch.where(fault == 0, code, fault)
                self._refuse_fault(fault)
                losses.append(total.value()/len(xx))
                if stop is not None and stop.exhausted(self._monitor_loss(model, monitor), model):
                    break
            else:
                if stop is not None:
                    raise ValueError(
                        f"patience {self.patience} was not exhausted within epochs "
                        f"{self.epochs}: the monitored loss may still be improving; "
                        "raise epochs, the ceiling")
            if stop is not None:
                stop.restore(model)
                self.monitor_losses.append(stop.history)
                self.best_epochs.append(stop.best_epoch)
            self.parameters_moved.append(any(not torch.equal(p.detach(), v) for p, v in zip(model.parameters(), initial)))
            if self.training_telemetry:
                delta = sum(self._wide((p.detach()-v).abs()).square().sum().item()
                            for p, v in zip(model.parameters(), initial))**.5
                self.training_diagnostics.append({"parameters": parameter_count,
                    "optimizer_steps": steps, "parameter_delta_l2": delta,
                    "epoch_zero_monitor_loss": epoch_zero, "finite_gradients": True,
                    "step_path": stepper.path,
                    **({} if stepper.fallback is None
                       else {"step_path_fallback": stepper.fallback})})
            model.eval()
            self.models.append(model)
            self.losses.append(losses)
        del xx, yy, hh, optimizer, order, loss, ix, stepper, initial
        gc.collect()
        if self.device.startswith("cuda"):
            torch.cuda.empty_cache()
        self._checkpoint_ready = True
        return self


    def parameter_count(self, features):
        """Count all instantiated trainable parameters without retaining a model."""
        import torch
        with torch.random.fork_rng(devices=[]):
            module = self._build_module(features)
            return sum(p.numel()*(2 if p.is_complex() else 1) for p in module.parameters() if p.requires_grad)

    def _scaled_features(self, x):
        values = self.scaler.transform(self._features(x))
        if self.mask_constant_features:
            values[:, self.scaler.var_ == 0] = 0.
        return values

    @classmethod
    def _check_checkpoint_support(cls):
        if cls is not MixtureMLPCDF:
            raise ValueError("checkpoint serialization unsupported for "+cls.__name__)

    def _checkpoint_settings(self):
        return self._equivalence_settings()

    def save_checkpoint(self, path):
        """Persist this fitted model as JSON and tensor-only weights, atomically.

        The directory is immutable. Caller preprocessing and forecast identities
        belong in the enclosing fit manifest.
        """
        self._check_checkpoint_support()
        if not getattr(self, "_checkpoint_ready", False):
            raise ValueError("checkpoint requires a successfully fitted model")
        import os
        import tempfile
        import torch
        path = Path(path)
        if path.exists():
            raise ValueError("checkpoint already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=path.name+".", dir=path.parent))
        state = {"class": type(self).__name__, "settings": self._checkpoint_settings(),
                 "scaler": {k: getattr(self.scaler, k).tolist()
                            for k in ("mean_", "scale_", "var_")},
                 "seen_heads": sorted(int(i) for i in self.seen_heads),
                 "losses": self.losses, "monitor_losses": self.monitor_losses,
                 "best_epochs": self.best_epochs,
                 "diagnostics": self.training_diagnostics}
        if self._was_auto():
            # The settings carry the RESOLVED device the weights were fitted on (also after a restore
            # elsewhere); this marks that the request was "auto", so a restore on another machine
            # resolves afresh. Absent for an explicit device: those checkpoints are byte-identical
            # to what they always were.
            state["device_requested"] = AUTO_DEVICE
        torch.save([m.state_dict() for m in self.models], temp/"weights.pt")
        state["weights_sha256"] = hashlib.sha256((temp/"weights.pt").read_bytes()).hexdigest()
        (temp/"state.json").write_text(json.dumps(state, allow_nan=False))
        os.rename(temp, path)

    @classmethod
    def load_checkpoint(cls, path, device=None):
        """Restore the same estimator type, refusing modified tensor payloads.

        Parameters
        ----------
        path : path-like
            A checkpoint directory from ``save_checkpoint``.
        device : str or None
            Where to restore. Absent: the checkpoint's own device, strictly, unless
            it was fitted with ``device="auto"``, which resolves again on this
            machine. A given value (``"auto"`` or explicit) overrides either, so a
            checkpoint fitted on one device restores on another; weights are mapped
            to the restore device. The device it was fitted on stays in
            ``fit_device``. Weights are the same numbers on any device, but
            predictions from a different device agree only to that device's
            floating-point arithmetic.
        """
        cls._check_checkpoint_support()
        import numpy as np
        import torch
        from sklearn.preprocessing import StandardScaler
        path = Path(path)
        state = json.loads((path/"state.json").read_text())
        if state["class"] != cls.__name__:
            raise ValueError("checkpoint estimator type mismatch")
        if hashlib.sha256((path/"weights.pt").read_bytes()).hexdigest() != state["weights_sha256"]:
            raise ValueError("checkpoint weights hash mismatch")
        if not state["settings"].get("head_features"):
            state["settings"]["head_features"] = None
        fit_device = state["settings"].get("device")
        request = device if device is not None else state.get("device_requested")
        if request is not None:
            state["settings"]["device"] = request
        model = cls(**state["settings"])
        model.fit_device, model.checkpoint_request = fit_device, state.get("device_requested")
        model.restored = True
        model.scaler = StandardScaler()
        for key, value in state["scaler"].items():
            setattr(model.scaler, key, np.asarray(value))
        model.scaler.n_features_in_ = len(model.scaler.mean_)
        model.seen_heads = set(state["seen_heads"])
        weights = torch.load(path/"weights.pt", map_location=model.device, weights_only=True)
        if len(weights) != len(model.seeds):
            raise ValueError("checkpoint seed inventory mismatch")
        model.models = []
        for seed, values in zip(model.seeds, weights):
            torch.manual_seed(seed)
            module = model._build_module(model.scaler.n_features_in_)
            module.load_state_dict(values, strict=True)
            model.models.append(module.eval())
        model.losses, model.monitor_losses = state["losses"], state["monitor_losses"]
        model.best_epochs = state["best_epochs"]
        model.training_diagnostics = state["diagnostics"]
        model._checkpoint_ready = True
        return model

    def _equivalence_settings(self):
        """Return the settings the equivalence digest covers.

        ``device`` is the device the estimator computes on, so an explicit-device estimator restored
        with a different ``device=`` reports the restore device. An ``"auto"`` estimator (or one restored
        from an ``"auto"`` checkpoint) reports the device its weights were fitted on instead.
        """
        settings = {"components": self.components, "hidden": self.hidden,
                    "epochs": self.epochs, "batch_size": self.batch_size,
                    "seeds": list(self.seeds),
                    "device": self.fit_device if self._was_auto() else self.device,
                    "learning_rate": self.learning_rate,
                    "weight_decay": self.weight_decay, "min_scale": self.min_scale,
                    "activation": self.activation, "dropout": self.dropout,
                    "head_features": self.head_features,
                    "deterministic": self.deterministic}
        if self.max_parameters is not None:
            settings["max_parameters"] = self.max_parameters
        if self.mask_constant_features:
            settings["mask_constant_features"] = True
        if self.training_telemetry:
            settings["training_telemetry"] = True
        if self.feature_indices is not None:
            settings["feature_indices"] = self.feature_indices
        if self.patience is not None:
            settings["patience"] = self.patience
        if self.left_cdf_weight:
            settings.update(left_cdf_weight=self.left_cdf_weight,
                            left_cdf_bounds=self.left_cdf_bounds,
                            left_cdf_points=self.left_cdf_points)
        return settings

    def _equivalence_state(self):
        """Digest effective preprocessing and every fitted network tensor.

        The digest covers the settings, including ``device``, and the bytes of every tensor. For an
        explicit-device estimator ``device`` is where it computes, so a digest taken after restoring on
        another device (``load_checkpoint(path, device=...)``) is not comparable with the digest taken
        where it was fitted: a cross-device restore changes the digest though the weights are the same
        numbers. An ``"auto"`` estimator digests the device it was fitted on, so a restore elsewhere
        leaves it unchanged; predictions made on another device still agree only to that device's
        floating-point arithmetic, which no digest of the weights can show.
        """
        import numpy as np
        digest = hashlib.sha256()
        settings = self._equivalence_settings()
        digest.update(json.dumps(settings, sort_keys=True).encode())
        for name in ("mean_", "scale_", "var_"):
            value = np.asarray(getattr(self.scaler, name), dtype="<f8")
            digest.update(name.encode()+value.tobytes())
        for model in self.models:
            for name, value in sorted(model.state_dict().items()):
                array = value.detach().cpu().contiguous().numpy()
                digest.update(name.encode()+str(array.dtype).encode()+array.tobytes())
        return digest.hexdigest()

    def curve(self, x):
        """Produce an analytic mixture CDF, averaging all declared seeds.

        Parameters
        ----------
        x : array-like
            Feature rows.

        Returns
        -------
        MixtureCurve
            Ensemble curve; components times seeds Gaussian terms.
        """
        import numpy as np
        import torch

        heads = self._heads(x)
        if not set(heads).issubset(self.seen_heads):
            raise ValueError("unseen head requested")
        hh = torch.tensor(heads, dtype=torch.long, device=self.device)
        xx = torch.tensor(self._scaled_features(x), dtype=torch.float32, device=self.device)
        weights, means, scales = [], [], []
        with torch.no_grad():
            for model in self.models:
                logw, mu, sigma = self._forward(model, xx, hh)
                weights.append(logw.exp().cpu().numpy()/len(self.models))
                means.append(mu.cpu().numpy())
                scales.append(sigma.cpu().numpy())
        result = self._curve(np.concatenate(weights, 1), np.concatenate(means, 1),
                             np.concatenate(scales, 1))
        # The tensors hold no reference cycles, so dropping them frees them; a full
        # gc.collect here cost ~0.1 s per call, seven calls per model and ticker-fold
        # in a pooled study (ADR-0236 amendment 2).
        del xx, hh, logw, mu, sigma
        if self.device.startswith("cuda"):
            torch.cuda.empty_cache()
        return result


class DecisionRegionScores:
    """Proper scores at immutable caller-supplied decision thresholds.

    Parameters
    ----------
    context : list of dict
        Source-hashed threshold inventories, bound to caller identities. A
        record may also carry ``intervals``: the decision wings as
        ``[low, high]`` pairs whose endpoints are among its thresholds, in the
        same units. Only the wing methods read them. A record with thresholds
        and no intervals is legal: it scores strikes but has no wing (NaN, count
        zero), like an empty record; intervals without thresholds are refused.

    Attributes
    ----------
    METRIC_COUNTS : dict
        Per-row metric name to the count column that says which rows count.
    PROPER_METRICS : tuple of str
        Metrics that are proper scores, usable as a selection metric.
    WING_METRICS : tuple of str
        The proper metrics that need the wing intervals.

    Examples
    --------
    Score a forecast against its entry-known threshold inventory::

        scorer = DecisionRegionScores(context)
        scores = scorer.score(curve, outcomes)
        wings = scorer.wing_score(curve, outcomes)  # needs ``intervals``
    """

    WING_METRICS = ("decision_wing_twcrps",)
    PROPER_METRICS = ("decision_strike_brier", *WING_METRICS)
    METRIC_COUNTS = {"decision_strike_brier": "decision_strike_count",
                     "decision_bias": "decision_strike_count",
                     "decision_wing_twcrps": "decision_wing_segment_count"}

    def __init__(self, context):
        import numpy as np
        self.inventory, identities, self._intervals = [], set(), []
        self.identities = []
        self._segments = None
        for record in context:
            identity = tuple(record["identity"])
            self.identities.append(identity)
            values = np.asarray(record["thresholds"], dtype=float)
            weights = np.asarray(record["weights"], dtype=float)
            if (not identity or any(not isinstance(v, str) or not v for v in identity)
                    or identity in identities or values.ndim != 1
                    or weights.shape != values.shape or not np.isfinite(values).all()
                    or not np.isfinite(weights).all() or (weights <= 0).any()
                    or list(values) != sorted(set(values.tolist()))
                    or (len(values) and not np.isclose(weights.sum(), 1.))):
                raise ValueError("invalid generic decision inventory")
            identities.add(identity)
            self.inventory.append((values, weights))
            self._intervals.append(record.get("intervals"))

    def arrays(self):
        """Return padded thresholds, normalized masses and observation counts."""
        import numpy as np
        width = max(1, max((len(v) for v, _ in self.inventory), default=0))
        thresholds = np.zeros((len(self.inventory), width), dtype="float64")
        weights = np.zeros_like(thresholds)
        for row, (values, mass) in enumerate(self.inventory):
            thresholds[row, :len(values)] = values
            weights[row, :len(mass)] = mass
        return thresholds, weights, np.asarray([len(v) for v, _ in self.inventory])

    def _outcomes(self, y):
        """Return outcomes as a finite float vector paired with the inventories."""
        import numpy as np
        y = np.asarray(y, dtype=float)
        if y.ndim != 1 or len(y) != len(self.inventory) or not np.isfinite(y).all():
            raise ValueError("outcomes must be finite and paired with decision inventories")
        return y

    def score(self, curve, y):
        """Return local Brier, calibration residual and eligible strike counts."""
        import numpy as np
        thresholds, weights, counts = self.arrays()
        y = self._outcomes(y)
        error = curve.cdf(thresholds) - (y[:, None] <= thresholds)
        brier, bias = (weights * error**2).sum(1), (weights * error).sum(1)
        brier[counts == 0] = np.nan
        bias[counts == 0] = np.nan
        return {"decision_strike_brier": brier, "decision_bias": bias,
                "decision_strike_count": counts}

    @staticmethod
    def fixed_wing_records(identities, intervals):
        """Return the same fixed-wing record for every identity: the one owner of that context.

        Parameters
        ----------
        identities : iterable of tuple
            One forecast identity per row.
        intervals : list of [low, high]
            The wings, such as a study's ``tail_intervals``.

        Returns
        -------
        list of dict
            Per row: its ``identity``, the wings as its ``intervals`` and their
            distinct endpoints, equally weighted, as its ``thresholds`` (a
            local loss needs the two together).

        Examples
        --------
        Two rows on the wings either side of zero::

            DecisionRegionScores.fixed_wing_records([("A", "d1"), ("A", "d2")],
                                                    [[-2.5, -.5], [.5, 2.5]])
        """
        wings = [list(pair) for pair in intervals]
        edges = sorted({float(edge) for pair in wings for edge in pair})
        return [{"identity": tuple(identity), "thresholds": edges,
                 "weights": [1./len(edges)]*len(edges), "intervals": wings}
                for identity in identities]

    @classmethod
    def overlapping(cls, intervals):
        """Say whether any two ``[low, high]`` intervals overlap (touching is not overlap)."""
        pairs = sorted(cls._checked_intervals(intervals).tolist())
        return any(b[0] < a[1] for a, b in zip(pairs, pairs[1:]))

    @staticmethod
    def _checked_intervals(intervals):
        """Return ``[low, high]`` pairs as a finite (n, 2) float array or refuse."""
        import numpy as np
        try:
            pairs = np.asarray(intervals, dtype=float)
        except (TypeError, ValueError):
            raise ValueError("invalid decision wing intervals") from None
        if pairs.size == 0:
            return pairs.reshape(0, 2)
        if (pairs.ndim != 2 or pairs.shape[1] != 2 or not np.isfinite(pairs).all()
                or (pairs[:, 0] >= pairs[:, 1]).any()):
            raise ValueError("invalid decision wing intervals")
        return pairs

    @staticmethod
    def wing_groups(intervals):
        """Split decision-wing intervals by side of zero, the underlying's return.

        Parameters
        ----------
        intervals : list of [low, high]
            Standardized wing intervals, such as ``[[-2., -1.], [.5, 1.]]``.

        Returns
        -------
        list
            ``[lower, upper]``: intervals with ``high <= 0`` and with
            ``low >= 0``, each a list of ``[low, high]`` in input order.

        Raises
        ------
        ValueError
            For an invalid interval, or one that straddles zero: its side is
            not guessed.

        Examples
        --------
        Put wings below zero, call wings above::

            DecisionRegionScores.wing_groups([[-2., -1.], [.5, 1.]])
            # -> [[[-2.0, -1.0]], [[0.5, 1.0]]]
        """
        pairs = DecisionRegionScores._checked_intervals(intervals)
        if ((pairs[:, 0] < 0) & (pairs[:, 1] > 0)).any():
            raise ValueError("decision wing interval straddles zero")
        return [pairs[pairs[:, 1] <= 0].tolist(), pairs[pairs[:, 0] >= 0].tolist()]

    @staticmethod
    def segments_from_groups(groups):
        """Union each group and give every non-empty group equal mass, uniform.

        Parameters
        ----------
        groups : list of list of [low, high]
            Interval groups; empty groups carry no mass.

        Returns
        -------
        list of [low, high, density]
            Sorted segments of each group's union. A group's mass is
            ``1 / number of non-empty groups``, spread uniformly over its
            union, so the densities integrate to one.

        Raises
        ------
        ValueError
            For invalid intervals or a positive-measure overlap between the
            unions of different groups (touching is allowed).

        Examples
        --------
        One put wing and one call wing, half the mass each::

            DecisionRegionScores.segments_from_groups([[[-2., -1.]], [[1., 3.]]])
            # -> [[-2.0, -1.0, 0.5], [1.0, 3.0, 0.25]]
        """
        if not isinstance(groups, (list, tuple)):
            raise ValueError("invalid decision wing groups")
        unions = []
        for group in groups:
            union = []
            pairs = DecisionRegionScores._checked_intervals(group)
            for low, high in sorted(map(tuple, pairs.tolist())):
                if union and low <= union[-1][1]:
                    union[-1][1] = max(union[-1][1], high)
                else:
                    union.append([low, high])
            if union:
                unions.append(union)
        segments = [[low, high, 1./(len(unions)*sum(b-a for a, b in union))]
                    for union in unions for low, high in union]
        segments.sort()
        if any(nxt[0] < prev[1] for prev, nxt in zip(segments, segments[1:])):
            raise ValueError("decision wing groups overlap")
        return segments

    def _wing_segments(self):
        """Validate once and return each record's (S, 3) low/high/density array."""
        import numpy as np
        if self._segments is None:
            rows = []
            for (cutoffs, _), intervals in zip(self.inventory, self._intervals):
                if intervals is None:
                    raise ValueError("decision wing intervals missing")
                pairs = self._checked_intervals(intervals)
                if len(pairs) and not len(cutoffs):
                    raise ValueError("decision wing intervals need listed thresholds: a record with "
                                     "intervals and no thresholds is refused")
                if not np.isin(pairs, cutoffs).all():
                    raise ValueError("decision wing endpoint is not a listed threshold")
                rows.append(np.asarray(self.segments_from_groups(self.wing_groups(pairs)),
                                       dtype=float).reshape(-1, 3))
            self._segments = rows
        return self._segments

    def segment_arrays(self):
        """Return padded wing segments and their per-record counts.

        Returns
        -------
        tuple
            ``(lower, upper, density, counts)``: three (records, width) float
            arrays, zero padded (a zero-width padding segment integrates to
            zero), and the integer segment count per record. A record with
            no thresholds, or thresholds but no wing intervals (two strikes
            straddling zero make none), is a null region with count zero.

        Raises
        ------
        ValueError
            When a record lacks ``intervals``, has intervals but no thresholds,
            lists an endpoint that is not among its thresholds, or has an
            interval straddling zero.
        """
        import numpy as np
        segments = self._wing_segments()
        width = max(1, max((len(rows) for rows in segments), default=0))
        lower = np.zeros((len(segments), width))
        upper, density = np.zeros_like(lower), np.zeros_like(lower)
        for row, found in enumerate(segments):
            lower[row, :len(found)] = found[:, 0]
            upper[row, :len(found)] = found[:, 1]
            density[row, :len(found)] = found[:, 2]
        return lower, upper, density, np.asarray([len(rows) for rows in segments])

    def wing_score(self, curve, y):
        """Score the CDF across whole condor wings, not only at strikes.

        ``decision_wing_twcrps`` is ``sum_s d_s * int (F(z) - 1{y <= z})**2 dz``
        over each record's wing segments (indicator-weighted CRPS). A mixture
        curve is integrated with Gauss-Legendre cut at the outcome and at its
        component means, a grid curve exactly, any other curve with plain
        Gauss-Legendre (within 1e-3 relative on kinked curves).

        Parameters
        ----------
        curve : curve
            Rowwise forecasts paired with the records.
        y : array-like
            One finite outcome per record, in the thresholds' units.

        Returns
        -------
        dict
            ``decision_wing_twcrps`` (NaN on null regions) and
            ``decision_wing_segment_count``; ``score`` is unchanged.

        Raises
        ------
        ValueError
            For unpaired outcomes or any refusal of ``segment_arrays``.

        Examples
        --------
        Wing score beside the strike scores::

            wings = DecisionRegionScores(context).wing_score(curve, outcomes)
        """
        import numpy as np
        lower, upper, density, counts = self.segment_arrays()
        integrals = curve._segment_integrals(lower, upper, self._outcomes(y))
        value = (density * integrals).sum(1)
        value[counts == 0] = np.nan
        return {"decision_wing_twcrps": value, "decision_wing_segment_count": counts}


class _CDFMLPEncoder:
    def __init__(self, config):
        if set(config) != {"kind"}:
            raise ValueError("unknown MLP encoder settings")

    def build(self, owner, features):
        return MixtureMLPCDF._build_module(owner, features)


class _CDFSequenceEncoder(ABC):
    """Sequence-plus-context encoder feeding the owner's mixture head(s).

    ``sequence_indices`` lists the steps oldest to newest, each a list of the
    same width (the per-step channels); ``context_indices`` are plain columns
    joined after the sequence summary. Together they partition the model
    inputs (positions within ``feature_indices`` when it is set). A member
    names its extra settings in ``_SETTINGS``, validates them in
    ``_settings_ok`` and builds the torch module in ``_module``.
    """

    NAME = ""
    _SETTINGS = ()

    def __init__(self, config):
        if set(config) != {"kind", "sequence_indices", "context_indices", *self._SETTINGS}:
            raise ValueError(f"invalid {self.NAME} encoder settings")
        sequence, context = config["sequence_indices"], config["context_indices"]
        if (not isinstance(sequence, list) or not sequence
                or any(not isinstance(row, list) or not row for row in sequence)
                or len({len(row) for row in sequence}) != 1
                or not isinstance(context, list)):
            raise ValueError(f"invalid {self.NAME} sequence/context indices")
        flat = [v for row in sequence for v in row] + context
        if (any(type(v) is not int or v < 0 for v in flat)
                or len(set(flat)) != len(flat)
                or not self._settings_ok(config)):
            raise ValueError(f"invalid {self.NAME} dimensions or duplicate indices")
        self.config = config

    @abstractmethod
    def _settings_ok(self, config):
        """Return whether the member's own settings are valid."""

    @abstractmethod
    def _module(self, owner, sequence, context):
        """Return the torch module, before it is moved to the owner's device."""

    @staticmethod
    def _register_indices(module, sequence, context):
        """Hold the gather indices as long buffers, outside the state dict, moved with the module."""
        import torch
        for name, indices in (("sequence_index", sequence), ("context_index", context)):
            module.register_buffer(
                name, torch.tensor(indices, dtype=torch.long), persistent=False)

    def build(self, owner, features):
        config = self.config
        sequence, context = config["sequence_indices"], config["context_indices"]
        flat = [v for row in sequence for v in row] + context
        if set(flat) != set(range(features)):
            raise ValueError(f"{self.NAME} indices must partition the {features} model input "
                             "features (positions within feature_indices when set)")
        return self._module(owner, sequence, context).to(owner.device)


class _CDFRecurrentEncoder(_CDFSequenceEncoder):
    """Recurrent encoder: the last step's hidden state joins the context.

    ``CELL`` names the ``torch.nn`` recurrent class; ``hidden_size`` and
    ``num_layers`` are its width and depth.
    """

    CELL = ""
    _SETTINGS = ("hidden_size", "num_layers")

    def _settings_ok(self, config):
        return all(type(config[k]) is int and config[k] >= 1 for k in self._SETTINGS)

    def _module(self, owner, sequence, context):
        import torch
        config, cell = self.config, getattr(torch.nn, self.CELL)

        class Module(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.rnn = cell(len(sequence[0]), config["hidden_size"],
                                config["num_layers"], batch_first=True)
                self.head = MixtureMLPCDF._build_module(
                    owner, config["hidden_size"] + len(context))
                _CDFSequenceEncoder._register_indices(self, sequence, context)

            def forward(self, x):
                sequence_output, _ = self.rnn(x[:, self.sequence_index])
                return self.head(torch.cat(
                    [sequence_output[:, -1], x[:, self.context_index]], dim=1))
        return Module()


class _CDFGRUEncoder(_CDFRecurrentEncoder):
    NAME = CELL = "GRU"


class _CDFLSTMEncoder(_CDFRecurrentEncoder):
    NAME = CELL = "LSTM"


class _CDFCNNEncoder(_CDFSequenceEncoder):
    """Causal dilated 1-D convolution over the steps, pooled, joined with context.

    ``channels`` filters per layer, one layer per entry of ``dilations``, each
    left-padded by ``(kernel_size - 1) * dilation`` so a step sees only itself
    and older steps; the owner's ``activation`` follows every layer.
    ``pooling`` ``last`` keeps the newest step (receptive field
    ``1 + (kernel_size - 1) * sum(dilations)`` steps), ``mean`` averages all.
    """

    NAME = "CNN"
    _SETTINGS = ("channels", "kernel_size", "dilations", "pooling")
    _POOLING = {"last": lambda h: h[:, :, -1], "mean": lambda h: h.mean(-1)}

    def _settings_ok(self, config):
        dilations = config["dilations"]
        return (all(type(config[k]) is int and config[k] >= 1 for k in ("channels", "kernel_size"))
                and isinstance(dilations, list) and bool(dilations)
                and all(type(d) is int and d >= 1 for d in dilations)
                and isinstance(config["pooling"], str) and config["pooling"] in self._POOLING)

    def _module(self, owner, sequence, context):
        import torch
        config = self.config
        kernel, dilations = config["kernel_size"], config["dilations"]
        widths = [len(sequence[0])] + [config["channels"]]*len(dilations)
        pool, activation = self._POOLING[config["pooling"]], owner._activation()

        class Module(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.convs = torch.nn.ModuleList(
                    torch.nn.Conv1d(a, b, kernel, dilation=d)
                    for a, b, d in zip(widths, widths[1:], dilations))
                self.activation = activation()
                self.head = MixtureMLPCDF._build_module(owner, widths[-1] + len(context))
                _CDFSequenceEncoder._register_indices(self, sequence, context)

            def forward(self, x):
                h = x[:, self.sequence_index].transpose(1, 2)
                for conv, d in zip(self.convs, dilations):
                    h = self.activation(conv(torch.nn.functional.pad(h, ((kernel-1)*d, 0))))
                return self.head(torch.cat([pool(h), x[:, self.context_index]], dim=1))
        return Module()




class _CDFExternalEncoder(_CDFSequenceEncoder):
    """A public library adapter feeding the existing common mixture head."""

    NAME = "external"
    _SETTINGS = ("adapter",)

    def _settings_ok(self, config):
        from dskit.pipeline.libs.torch_ts import SequenceEncoderAdapter
        spec = config["adapter"]
        if (not isinstance(spec, dict) or set(spec) != {"class", "params"}
                or not isinstance(spec["class"], str) or ":" not in spec["class"]
                or not isinstance(spec["params"], dict)):
            return False
        module, name = spec["class"].split(":")
        cls = getattr(importlib.import_module(module), name)
        if not isinstance(cls, type) or not issubclass(cls, SequenceEncoderAdapter):
            return False
        self.adapter = cls(**spec["params"])
        return True

    def _module(self, owner, sequence, context):
        import torch
        encoder = self.adapter.build_module(len(sequence), len(sequence[0]))
        width = self.adapter.output_width(len(sequence[0]))
        head = MixtureMLPCDF._build_module(owner, width + len(context))

        class Module(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.encoder, self.head = encoder, head
                _CDFSequenceEncoder._register_indices(self, sequence, context)

            def forward(self, x):
                h = self.encoder(x[:, self.sequence_index])
                if h.ndim != 2 or h.shape != (len(x), width):
                    raise ValueError("external encoder violated row/width contract")
                return self.head(torch.cat([h, x[:, self.context_index]], dim=1))
        return Module()


class _MixtureFamily(ABC):
    """Torch-side location-scale mixture family: density, CDF and exact CRPS.

    A family names the standard distribution of every mixture component; the
    loss terms depend only on this interface, so a new family is a subclass.
    """

    KIND = ""
    _KEYS = frozenset({"kind"})
    #: A component's variance divided by its squared scale.
    variance_factor = 1.
    #: Whether ``standard_log_cdf`` runs on the MPS device (a family built on an op MPS lacks says no).
    log_cdf_runs_on_mps = True

    def __init__(self, config):
        if (not isinstance(config, dict) or set(config) != self._KEYS
                or config["kind"] != self.KIND):
            raise ValueError("invalid CDF family settings")

    @abstractmethod
    def standard_cdf(self, t):
        """Return the standard component CDF."""

    @abstractmethod
    def standard_log_cdf(self, t):
        """Return the log of the standard component CDF."""

    @abstractmethod
    def standard_log_pdf(self, t):
        """Return the log of the standard component density."""

    @abstractmethod
    def abs_error(self, c, mu, sigma):
        """Return ``E|X - c|`` for a component ``X`` with location and scale."""

    @abstractmethod
    def pair_distance(self, mu, sigma):
        """Return the (rows, K, K) matrix of ``E|X_i - X_j|``."""

    @abstractmethod
    def curve(self, weights, means, scales):
        """Return the numpy curve of the same family."""

    def log_density(self, y, mu, sigma):
        """Return each component's log density at ``y``."""
        return self.standard_log_pdf((y-mu)/sigma) - sigma.log()

    def mixture_cdf(self, z, logw, mu, sigma):
        """Evaluate each row's mixture CDF at ``z`` of shape (rows, ...)."""
        # One term per component over the full z layout, summed in order. Putting z's long axis
        # last and the few components outside it is 3x faster on a GPU than a trailing K axis.
        shape = (z.shape[0],) + (1,)*(z.dim()-1)
        weights = logw.exp()
        total = None
        for k in range(mu.shape[1]):
            term = weights[:, k].reshape(shape) * self.standard_cdf(
                (z - mu[:, k].reshape(shape)) / sigma[:, k].reshape(shape))
            total = term if total is None else total + term
        return total

    def crps(self, y, logw, mu, sigma):
        """Return the exact mixture CRPS: ``E|X - y| - E|X - X'| / 2``."""
        w = logw.exp()
        first = (w*self.abs_error(y, mu, sigma)).sum(1)
        pairs = w.unsqueeze(2)*w.unsqueeze(1)*self.pair_distance(mu, sigma)
        return first - .5*pairs.sum((1, 2))


class _GaussianFamily(_MixtureFamily):
    """Gaussian components; the legacy NLL and decision expressions, unchanged."""

    KIND = "gaussian"
    #: ``torch.special.log_ndtr`` has no MPS kernel: it raises NotImplementedError there.
    log_cdf_runs_on_mps = False

    def standard_cdf(self, t):
        import torch
        return torch.special.ndtr(t)

    def standard_log_cdf(self, t):
        import torch
        return torch.special.log_ndtr(t)

    def standard_log_pdf(self, t):
        import math
        return -.5*t**2 - .5*math.log(2*math.pi)

    def log_density(self, y, mu, sigma):
        import math
        return -.5*((y-mu)/sigma)**2 - sigma.log() - .5*math.log(2*math.pi)

    @staticmethod
    def _folded_mean(m, v):
        """Return ``E|N(m, v)|`` (Grimit et al. 2006)."""
        import math
        import torch
        s = v.sqrt()
        r = m/s
        return 2*s*torch.exp(-.5*r*r)/math.sqrt(2*math.pi) + m*(2*torch.special.ndtr(r)-1)

    def abs_error(self, c, mu, sigma):
        return self._folded_mean(c-mu, sigma**2)

    def pair_distance(self, mu, sigma):
        return self._folded_mean(mu.unsqueeze(2)-mu.unsqueeze(1),
                                 sigma.unsqueeze(2)**2+sigma.unsqueeze(1)**2)

    def curve(self, weights, means, scales):
        return MixtureCurve(weights, means, scales)


class _StudentFamily(_MixtureFamily):
    """Student components with fixed integer degrees of freedom ``>= 3``.

    The CDF is the exact finite series of Abramowitz and Stegun 26.7.3-4; the
    lower tail uses the positive remainder series so it keeps relative accuracy.
    """

    KIND = "student"
    _KEYS = frozenset({"kind", "degrees"})

    def __init__(self, config):
        import math
        super().__init__(config)
        nu = config["degrees"]
        if type(nu) is not int or nu < 3:
            raise ValueError("invalid CDF family settings")
        self.degrees = nu
        self.variance_factor = nu/(nu-2)
        self._head = nu//2
        ratio = ((lambda k: (2*k-1)/(2*k)) if nu % 2 == 0
                 else (lambda k: 2*k/(2*k+1)))
        self._coefficients = [1.]
        for k in range(1, self._head+_STUDENT_TAIL_TERMS):
            self._coefficients.append(self._coefficients[-1]*ratio(k))
        self._log_norm = (math.lgamma((nu+1)/2) - math.lgamma(nu/2)
                          - .5*math.log(nu*math.pi))
        # E|X - X'| / scale for one component: 4 sqrt(nu) B(1/2, nu-1/2)
        # / ((nu-1) B(1/2, nu/2)^2), with exactly one Gamma(1/2) in the numerator.
        self._self_distance = 4*math.sqrt(nu)*math.exp(
            math.lgamma(.5) + math.lgamma(nu-.5) - math.lgamma(nu)
            - 2*(math.lgamma(.5) + math.lgamma(nu/2) - math.lgamma((nu+1)/2)))/(nu-1)
        self._tail_mass = math.exp(math.lgamma((nu+1)/2) - math.lgamma(nu/2))/math.sqrt(math.pi)

    @staticmethod
    def _horner(coefficients, x):
        """Evaluate ``sum_j coefficients[j] * x**j`` by Horner's rule."""
        import torch
        result = torch.full_like(x, coefficients[-1])
        for coefficient in reversed(coefficients[:-1]):
            result = result*x + coefficient
        return result

    def _series(self, t):
        import math
        import torch
        nu = self.degrees
        r = torch.rsqrt(nu + t*t)
        s2 = nu*r*r
        c = t*r
        head = self._horner(self._coefficients[:self._head], s2)
        tail = s2**self._head*self._horner(self._coefficients[self._head:], s2)
        if nu % 2 == 0:
            direct, lower = .5*(1+c*head), .5*(-c)*tail
        else:
            scale = math.sqrt(nu)*r
            direct = .5*(1 + (2/math.pi)*(torch.atan(t/math.sqrt(nu)) + c*scale*head))
            lower = (1/math.pi)*(-c)*scale*tail
        return torch.where((t < 0) & (s2 < .5), lower, direct)

    def standard_cdf(self, t):
        import torch
        if torch.is_grad_enabled() and t.requires_grad:
            # The series is long; recompute it in backward instead of storing it.
            from torch.utils.checkpoint import checkpoint
            return checkpoint(self._series, t, use_reentrant=False)
        return self._series(t)

    def standard_log_cdf(self, t):
        import torch
        return self.standard_cdf(t).clamp_min(torch.finfo(t.dtype).tiny).log()

    def standard_log_pdf(self, t):
        import torch
        return self._log_norm - (self.degrees+1)/2*torch.log1p(t*t/self.degrees)

    def abs_error(self, c, mu, sigma):
        import torch
        a = (c-mu)/sigma
        nu = self.degrees
        return sigma*(a*(2*self.standard_cdf(a)-1)
                      + 2*torch.exp(self.standard_log_pdf(a))*(nu+a*a)/(nu-1))

    def pair_distance(self, mu, sigma):
        """Cross pairs by Gauss-Legendre over the narrower component's density."""
        import math
        import torch
        nu = self.degrees
        x, g = _gauss_legendre(_QUADRATURE_NODES)
        phi = torch.as_tensor(x*math.pi/2, dtype=mu.dtype, device=mu.device)
        omega = (self._tail_mass*torch.as_tensor(g*math.pi/2, dtype=mu.dtype, device=mu.device)
                 * torch.cos(phi)**(nu-1))
        u = math.sqrt(nu)*torch.tan(phi)
        mi, mj = mu.unsqueeze(2), mu.unsqueeze(1)
        si, sj = sigma.unsqueeze(2), sigma.unsqueeze(1)
        narrow = si <= sj
        near, near_scale = torch.where(narrow, mi, mj), torch.where(narrow, si, sj)
        far, far_scale = torch.where(narrow, mj, mi), torch.where(narrow, sj, si)
        points = near.unsqueeze(-1) + near_scale.unsqueeze(-1)*u
        cross = (omega*self.abs_error(points, far.unsqueeze(-1), far_scale.unsqueeze(-1))).sum(-1)
        same = torch.eye(mu.shape[1], dtype=torch.bool, device=mu.device)
        return torch.where(same, self._self_distance*si.expand_as(cross), cross)

    def curve(self, weights, means, scales):
        return StudentMixtureCurve(weights, means, scales, self.degrees)


class _CDFLossTerm(ABC):
    """One strategy in the composite Torch CDF loss, built with its family.

    ``scope`` is ``global`` (every row) or ``local`` (rows with decision
    structure); ``context_keys`` names the context arrays ``values`` reads.
    Every context also carries ``weights``, which fixes the row count.
    """

    scope = ""
    context_keys = ()
    #: The context sources a local term may read when ``context_sources`` routes it (ADR-0335 R2):
    #: ``fixed`` is the study's tail intervals, ``declared`` the row's own listed context. A global
    #: term reads no routed context.
    allowed_sources = ()

    def __init__(self, family):
        self.family = family

    def eligible(self, context):
        """Return the rows the term scores; global terms score every row."""
        import torch
        weights = context["weights"]
        return torch.ones(len(weights), dtype=torch.bool, device=weights.device)

    def population_count(self, context):
        """Count eligible rows in the full training context, for minibatch scaling."""
        return self.eligible(context).sum()

    def mps_problem(self):
        """Return why this term cannot train on the MPS device, or ``None`` when it can."""
        return None

    @abstractmethod
    def values(self, y, logw, mu, sigma, context):
        """Return per-row (values, eligible) for one minibatch."""


class _CDFNLL(_CDFLossTerm):
    scope = "global"

    def values(self, y, logw, mu, sigma, context):
        import torch
        logp = self.family.log_density(y, mu, sigma)
        return -torch.logsumexp(logw+logp, dim=1), self.eligible(context)


class _CDFCRPS(_CDFLossTerm):
    scope = "global"

    def values(self, y, logw, mu, sigma, context):
        logw, mu, sigma = (a.to(y.dtype) for a in (logw, mu, sigma))
        return self.family.crps(y, logw, mu, sigma), self.eligible(context)


class _CDFDecisionBrier(_CDFLossTerm):
    scope = "local"
    context_keys = ("thresholds", "weights")
    allowed_sources = ("declared",)

    def eligible(self, context):
        return context["weights"].sum(1) > 0

    def values(self, y, logw, mu, sigma, context):
        thresholds, weights = context["thresholds"], context["weights"]
        z = (thresholds[:, None, :]-mu[:, :, None])/sigma[:, :, None]
        p = (logw.exp()[:, :, None]*self.family.standard_cdf(z)).sum(1)
        truth = (y <= thresholds).to(p.dtype)
        return ((p-truth)**2*weights).sum(1), self.eligible(context)


class _CDFDecisionLog(_CDFDecisionBrier):
    def mps_problem(self):
        if self.family.log_cdf_runs_on_mps:
            return None
        return (f"decision_log with the {self.family.KIND} family is not supported on MPS: "
                "torch.special.log_ndtr is not implemented for the MPS device")

    def values(self, y, logw, mu, sigma, context):
        import torch
        thresholds, weights = context["thresholds"], context["weights"]
        z = (thresholds[:, None, :]-mu[:, :, None])/sigma[:, :, None]
        logp = torch.logsumexp(logw[:, :, None]+self.family.standard_log_cdf(z), dim=1)
        logq = torch.logsumexp(logw[:, :, None]+self.family.standard_log_cdf(-z), dim=1)
        return (-(torch.where(y <= thresholds, logp, logq)*weights).sum(1),
                self.eligible(context))


class _CDFWingTwCRPS(_CDFLossTerm):
    """Threshold-weighted CRPS over the condor wings, indicator weight.

    Per row ``sum_s d_s * int_{lo_s}^{hi_s} (F(z) - 1{y <= z})**2 dz``. Each
    segment is cut at the clamped outcome and at the component means (which do
    not carry gradient: the integrand is continuous across a cut), with
    ``_QUADRATURE_NODES`` Gauss-Legendre points per sub-piece. Zero-width
    sub-pieces, which are most of them, are never evaluated.
    """

    scope = "local"
    context_keys = ("lower", "upper", "density")
    allowed_sources = ("declared",)

    def eligible(self, context):
        return context["density"].sum(1) > 0

    def _segment_weights(self, density):
        """Return each segment's weight: its normalized wing density."""
        return density

    def values(self, y, logw, mu, sigma, context):
        import torch
        logw, mu, sigma = (a.to(y.dtype) for a in (logw, mu, sigma))
        lower, upper, density = (context[k].to(y.dtype) for k in self.context_keys)
        density = self._segment_weights(density)
        nodes, weights = _quadrature_tensors(y.dtype, y.device)
        cut = torch.minimum(torch.maximum(y, lower), upper)
        kinks = torch.minimum(torch.maximum(mu.detach()[:, None, :], lower.unsqueeze(-1)),
                              upper.unsqueeze(-1))
        # One sorted edge list per segment: its ends, the clamped outcome and the component
        # means (which carry no gradient: the integrand is continuous across a cut).
        edges = torch.sort(torch.cat(
            [lower.unsqueeze(-1), cut.unsqueeze(-1), kinks, upper.unsqueeze(-1)], -1), -1).values
        low, high = edges[..., :-1], edges[..., 1:]
        # Dense over every (row, segment, sub-piece): a zero-width piece weighs
        # (high-low)/2 = 0, so evaluating it adds exactly nothing, and no data-dependent
        # shape (a host sync per step) is needed.
        z = ((low+high)/2).unsqueeze(-1) + ((high-low)/2).unsqueeze(-1)*nodes
        f = self.family.mixture_cdf(z, logw, mu, sigma)
        # Left of the outcome the error is F, right of it F - 1.
        gap = (f-(low >= cut.unsqueeze(-1)).to(y.dtype).unsqueeze(-1))**2
        piece = (high-low)/2*(gap*weights).sum(-1)
        return (density[:, :, None]*piece).sum((1, 2)), self.eligible(context)


class _CDFTailCRPS(_CDFWingTwCRPS):
    """Unit-weight twCRPS over the same intervals: the study's ``tail_crps``.

    Per row ``sum_s int_{lo_s}^{hi_s} (F(z) - 1{y <= z})**2 dz`` over each
    record's merged wing segments, by the wing term's exact quadrature (the
    wing term weights a segment by its normalized density instead). With no
    study ``decision_context`` every record's intervals are the study's
    ``tail_intervals``, so this is the per-row ``tail_crps`` metric (which
    integrates each declared interval: the two differ only where intervals
    overlap), and ``crps`` plus ``w`` times this term trains on the study's
    ``weighted_crps`` at ``tail_weight = w`` (ADR-0236).
    """

    allowed_sources = ("fixed",)

    def _segment_weights(self, density):
        """Return one per unit length on every non-empty segment."""
        return (density > 0).to(density.dtype)


class _CompositeLossCDF:
    """The composite proper-score objective over a mixture family (ADR-0236).

    The loss is ``sum_g w_g * mean_over_all_rows(g) + sum_l w_l *
    mean_over_eligible_rows(l)`` over the configured ``losses`` terms, with
    the component family's exact scores. ``TorchCDF`` (a network) and
    ``BoostedTorchCDF`` (a booster) both inherit it, so the two minimize ONE
    loss. The class it is mixed into supplies ``curve``, ``device`` and
    ``batch_size``, and calls ``_set_composite`` from its constructor.
    """

    _FAMILIES = {_GaussianFamily.KIND: _GaussianFamily,
                 _StudentFamily.KIND: _StudentFamily}
    _DEFAULT_FAMILY = _GaussianFamily.KIND
    _LOSSES = {"nll": _CDFNLL, "crps": _CDFCRPS, "decision_brier": _CDFDecisionBrier,
               "decision_log": _CDFDecisionLog, "wing_twcrps": _CDFWingTwCRPS,
               "tail_crps": _CDFTailCRPS}
    _WING_KEYS = _CDFWingTwCRPS.context_keys
    #: The per-fit population-scale cache; ``None`` (no caching) outside a fit.
    _normalization_cache = None
    #: Where a term reads its context (ADR-0335 R2), by source name: the key prefix of that
    #: source's arrays in the one flat context. ``declared`` is the attached context, unprefixed;
    #: ``fixed`` is built in-process from ``fixed_intervals`` for the same rows.
    _CONTEXT_SOURCES = {"declared": "", "fixed": "fixed:"}
    #: The per-term routing; ``None`` (the default) means every term reads the declared context.
    context_sources = None
    #: The fixed source's wings; ``None`` unless a term reads the fixed source.
    fixed_intervals = None

    @staticmethod
    def _scopes_ok(scopes):
        """Say whether a loss list's set of term scopes is acceptable: here exactly both."""
        return scopes == {"global", "local"}

    @classmethod
    def loss_sources(cls, kind):
        """Return the context sources the loss term ``kind`` may read under ``context_sources``.

        A local term names its one source (``fixed`` or ``declared``); a global term, and a kind the
        composite does not know (which it refuses itself), names none.
        """
        return cls._LOSSES[kind].allowed_sources if kind in cls._LOSSES else ()

    @classmethod
    def listed_losses(cls):
        """Return, sorted, the loss kinds that read only the row's declared (listed) context."""
        return tuple(sorted(kind for kind in cls._LOSSES if cls.loss_sources(kind) == ("declared",)))

    def _set_composite(self, losses, family):
        """Validate and bind the loss terms and the component family."""
        import copy
        import math
        if family is not None and (not isinstance(family, dict)
                                   or family.get("kind") not in self._FAMILIES):
            raise ValueError("unknown CDF family")
        if (not isinstance(losses, list) or not losses
                or any(not isinstance(term, dict) or set(term) != {"kind", "weight"}
                       or term["kind"] not in self._LOSSES
                       or type(term["weight"]) not in (int, float)
                       or not math.isfinite(term["weight"]) or term["weight"] <= 0
                       for term in losses)
                or len({term["kind"] for term in losses}) != len(losses)
                or not self._scopes_ok({self._LOSSES[term["kind"]].scope for term in losses})):
            raise ValueError("invalid composite loss terms")
        self.loss_config = copy.deepcopy(losses)
        self.family_config = copy.deepcopy(family)
        self.family = self._FAMILIES[
            self._DEFAULT_FAMILY if family is None else family["kind"]](
            self.family_config or {"kind": self._DEFAULT_FAMILY})
        self._terms = [self._LOSSES[term["kind"]](self.family) for term in losses]

    def _set_context_sources(self, sources, intervals):
        """Validate and bind the per-term context routing (ADR-0335 R2), after ``_set_composite``.

        ``sources`` absent keeps every term on the one attached context, as before. Set, it names
        every local term exactly once, each ``fixed`` or ``declared``; ``intervals`` (the fixed
        source's wings) are required exactly when a term reads ``fixed``.
        """
        import copy
        if sources is None:
            if intervals is not None:
                raise ValueError("fixed_intervals are read only through context_sources")
            return
        local = {t["kind"] for t in self.loss_config if self._LOSSES[t["kind"]].scope == "local"}
        if (not isinstance(sources, dict) or set(sources) != local
                or any(not isinstance(v, str) or v not in self._CONTEXT_SOURCES
                       for v in sources.values())):
            raise ValueError("context_sources must route every local loss term, and only those, to "
                             f"one of {sorted(self._CONTEXT_SOURCES)}")
        for kind, source in sources.items():
            allowed = self._LOSSES[kind].allowed_sources
            if source not in allowed:
                raise ValueError(f"context_sources routes {kind} to {source!r}, but that term reads "
                                 f"{' or '.join(allowed)} (ADR-0335 R2)")
        if ("fixed" in sources.values()) != (intervals is not None):
            raise ValueError("fixed_intervals are required exactly when a context_sources term reads fixed")
        if intervals is not None:
            try:
                if not len(DecisionRegionScores._checked_intervals(intervals)):
                    raise ValueError("no interval")
                DecisionRegionScores(DecisionRegionScores.fixed_wing_records(
                    [("fixed_intervals",)], intervals)).segment_arrays()
            except (ValueError, TypeError) as error:
                raise ValueError(f"invalid fixed_intervals: {error}") from None
        self.context_sources = copy.deepcopy(sources)
        self.fixed_intervals = copy.deepcopy(intervals)

    def _term_sources(self):
        """Return each configured term's context source name, in ``loss_config`` order."""
        sources = self.context_sources or {}
        return [sources.get(t["kind"], "declared") for t in self.loss_config]

    def _view(self, context, source):
        """Return one source's arrays of a flat context under their plain names (declared: itself)."""
        prefix = self._CONTEXT_SOURCES[source]
        if not prefix:
            return context
        return {key[len(prefix):]: value for key, value in context.items() if key.startswith(prefix)}

    def _context_scorers(self, scorer):
        """Return ``(source, scorer)`` for every source the terms can read; the declared one always."""
        found = [("declared", scorer)]
        if self.fixed_intervals is not None:
            found.append(("fixed", DecisionRegionScores(
                DecisionRegionScores.fixed_wing_records(scorer.identities, self.fixed_intervals))))
        return found

    def _refuse_mps_ops(self):
        """Refuse, at construction, a loss term whose torch ops the MPS device lacks.

        Called by an estimator whose device is MPS (explicit or resolved from ``"auto"``), so the
        failure is a refusal up front, never a NotImplementedError inside a fit that a queue would
        record as that cell's permanent skip.
        """
        for term in self._terms:
            problem = term.mps_problem()
            if problem:
                raise ValueError(problem)

    def _curve(self, weights, means, scales):
        return self.family.curve(weights, means, scales)

    def _context_arrays(self, scorer):
        """Return the numpy context arrays the configured terms read, refusing early.

        One flat mapping: the declared source's arrays under their plain names and every other
        source's under its prefix. A source's wing arrays are built only when a term reading
        that source needs them.
        """
        arrays = {}
        for source, owner in self._context_scorers(scorer):
            found = dict(zip(("thresholds", "weights"), owner.arrays()))
            keys = {k for term, read in zip(self._terms, self._term_sources()) if read == source
                    for k in term.context_keys}
            if set(self._WING_KEYS) & keys:
                found.update(zip(self._WING_KEYS, owner.segment_arrays()))
            prefix = self._CONTEXT_SOURCES[source]
            arrays.update({prefix+key: value for key, value in found.items()})
        return arrays

    def fit_decision_context(self, fit_context, cal_context):
        """Validate and attach entry-known inventories without using outcomes."""
        self._fit_context = DecisionRegionScores(fit_context)
        self._context_arrays(self._fit_context)
        self._cal_context = DecisionRegionScores(cal_context)
        self._context_arrays(self._cal_context)
        return self

    def fit(self, x, y, cal_x, cal_y):
        """Fit as the host estimator does, then drop the attached fit-time contexts.

        The inventories (one record per training and calibration row, ~0.9 kB
        each) are read only while fitting; a pooled study keeps every fold's
        fitted model, so holding them grew memory with folds x candidates
        (ADR-0236 amendment 2). A refit attaches them again first.

        Parameters
        ----------
        x, y, cal_x, cal_y : array-like
            As the host estimator's ``fit``.

        Returns
        -------
        self
            The fitted estimator.
        """
        self._normalization_cache = {}
        try:
            return super().fit(x, y, cal_x, cal_y)
        finally:
            self._fit_context = self._cal_context = None
            self._normalization_cache = None

    def _wide_dtype(self):
        """Return the training compute dtype: float64, or float32 on MPS, which has no float64."""
        import torch
        return torch.float32 if _is_mps(self.device) else torch.float64

    def _target_tensor(self, y):
        import torch
        return torch.tensor(y[:, None], dtype=self._wide_dtype(), device=self.device)

    def _context_tensor(self, value):
        """Return one context array on the device: unchanged, except MPS narrows floats to float32."""
        import numpy as np
        import torch
        if _is_mps(self.device) and np.issubdtype(np.asarray(value).dtype, np.floating):
            return torch.as_tensor(value, dtype=torch.float32, device=self.device)
        return torch.as_tensor(value, device=self.device)

    def _context_tensors(self, scorer, x, kind, rows):
        """Return one row set's context as tensors, refusing an unattached or empty one."""
        if scorer is None or len(scorer.inventory) != len(x):
            raise ValueError(f"identity-keyed {kind} context was not attached")
        context = {key: self._context_tensor(value) for key, value
                   in self._context_arrays(scorer).items()}
        for term_config, term, source in zip(self.loss_config, self._terms, self._term_sources()):
            if not term.population_count(self._view(context, source)) > 0:
                raise ValueError(f"no eligible {rows} rows for {term_config['kind']}")
        return context

    def _training_context(self, x):
        return self._context_tensors(getattr(self, "_fit_context", None), x,
                                     "decision", "training")

    def _monitor_context(self, cal_x):
        return self._context_tensors(getattr(self, "_cal_context", None), cal_x,
                                     "calibration", "calibration")

    def _normalizations(self, context):
        """Return each term's full-population scale for a context.

        Uniform minibatches estimate the full-population objective, including
        batches with no locally eligible observations. The count depends only on
        the immutable full context, so while a fit has armed ``_normalization_cache``
        it is counted once per context (held by identity, so its id cannot be
        reused); outside a fit, every call counts afresh and keeps nothing.
        """
        cache = self._normalization_cache
        if cache is None:
            return self._population_scales(context)
        held = cache.get(id(context))
        if held is None or held[0] is not context:
            held = cache[id(context)] = (context, self._population_scales(context))
        return held[1]

    def _population_scales(self, context):
        """Count each term's eligible rows in a full context: rows over the count."""
        rows = len(context["weights"])
        return [rows/term.population_count(self._view(context, source))
                for term, source in zip(self._terms, self._term_sources())]

    def _objective_loss(self, y, logw, mu, sigma, indices, context):
        import torch
        local = {key: value[indices] for key, value in context.items()}
        total = mu.sum()*0.
        for term_config, term, normalization, source in zip(
                self.loss_config, self._terms, self._normalizations(context), self._term_sources()):
            values, eligible = term.values(y, logw, mu, sigma, self._view(local, source))
            # A mask, not values[eligible]: boolean indexing syncs the host every step.
            masked = torch.where(eligible, values, torch.zeros_like(values))
            total = total + term_config["weight"]*masked.sum()/len(y)*normalization
        return total

    def loss_report(self, x, y, context):
        """Measure final ensemble losses, counts and local errors in eval mode."""
        import numpy as np
        import torch
        scorer = DecisionRegionScores(context)
        counts = scorer.arrays()[2]
        y = np.asarray(y, dtype=float)
        if (y.ndim != 1 or len(counts) != len(y) or len(x) != len(y)
                or not np.isfinite(y).all()):
            raise ValueError("loss report outcomes, features and context must be paired")
        arrays = self._context_arrays(scorer)
        curve = self.curve(x)
        total, terms = 0., {}
        # CPU float64 evaluation is bounded by the same configured mini-batch.
        for term_config, term, source in zip(self.loss_config, self._terms, self._term_sources()):
            sums, n = 0., 0
            for start in range(0, len(y), self.batch_size):
                sl = slice(start, start+self.batch_size)
                args = [torch.as_tensor(a[sl], dtype=torch.float64) for a in
                        (y[:, None], np.log(curve.weights), curve.means, curve.scales)]
                batch = {key: torch.as_tensor(a[sl], dtype=torch.float64)
                         for key, a in arrays.items()}
                values, eligible = term.values(*args, self._view(batch, source))
                sums += values[eligible].sum().item()
                n += int(eligible.sum())
            mean = sums/n if n else None
            terms[term_config["kind"]] = {"mean": mean, "n": n,
                                          "weight": term_config["weight"]}
            if mean is not None:
                total += term_config["weight"]*mean
        return {"composite": total if all(t["n"] for t in terms.values()) else None,
                "terms": terms, "n": len(y), "eligible_n": int((counts > 0).sum()),
                "threshold_n": int(counts.sum())}


#: The component-family kinds ``mixture_family`` builds.
MIXTURE_FAMILY_KINDS = tuple(_CompositeLossCDF._FAMILIES)


def mixture_family(config):
    """Build a torch-side mixture component family from its configuration.

    Parameters
    ----------
    config : dict
        ``{"kind": "gaussian"}`` or ``{"kind": "student", "degrees": k}`` with
        integer ``k >= 3``; the kinds are ``MIXTURE_FAMILY_KINDS``.

    Returns
    -------
    _MixtureFamily
        The family: exact ``standard_cdf``, ``log_density``, ``mixture_cdf``
        and ``crps`` on torch tensors.

    Raises
    ------
    ValueError
        For a non-dict, an unknown kind, or invalid family settings.

    Examples
    --------
    A Student-5 family::

        family = mixture_family({"kind": "student", "degrees": 5})
    """
    if not isinstance(config, dict) or config.get("kind") not in _CompositeLossCDF._FAMILIES:
        raise ValueError("unknown CDF family")
    return _CompositeLossCDF._FAMILIES[config["kind"]](config)


class MixtureLossSpec(_CompositeLossCDF):
    """The composite mixture loss as a standalone callable, for any torch head.

    It is ``_CompositeLossCDF``'s objective with no estimator around it: the
    same terms, the same family and the same weighting rule (``loss`` calls
    ``_objective_loss``), but global-only lists are allowed (``TorchCDF``
    still requires one global and one local term). Only ``nll``, ``crps`` and
    ``tail_crps`` are offered: the decision terms read per-row context a bare
    head does not have. ``tail_crps`` integrates ``tail_intervals``, the same
    wings for every row, in the units of the targets.

    Parameters
    ----------
    losses : list of dict
        Unique ``{"kind", "weight"}`` terms, weight above zero, kinds from
        ``nll``, ``crps``, ``tail_crps`` (at least one term).
    family : dict or None
        As ``mixture_family``; absent means Gaussian components.
    tail_intervals : list of [low, high] or None
        Required exactly when ``tail_crps`` is a term: finite, ``low < high``,
        and not overlapping (touching is fine).

    Examples
    --------
    CRPS plus a tail term over two wings, Student components::

        spec = MixtureLossSpec(
            losses=[{"kind": "crps", "weight": 1.0}, {"kind": "tail_crps", "weight": 1.0}],
            family={"kind": "student", "degrees": 5},
            tail_intervals=[[-6.0, -2.0], [2.0, 6.0]])
        value = spec.loss(y, logw, mu, sigma)
    """

    _LOSSES = {kind: _CompositeLossCDF._LOSSES[kind] for kind in ("nll", "crps", "tail_crps")}

    @staticmethod
    def _scopes_ok(scopes):
        """Say whether every term is global or local (the wing term): any nonempty subset."""
        return bool(scopes) and scopes <= {"global", "local"}

    def __init__(self, losses, family=None, tail_intervals=None):
        self._set_composite(losses, family)
        wings = any(term["kind"] == "tail_crps" for term in self.loss_config)
        intervals = (DecisionRegionScores._checked_intervals(tail_intervals)
                     if tail_intervals is not None else None)
        if wings != (intervals is not None and len(intervals) > 0):
            raise ValueError("tail_intervals are required exactly when tail_crps is a term")
        if wings and DecisionRegionScores.overlapping(intervals):
            raise ValueError("tail_crps over overlapping tail_intervals is not their metric")
        self.tail_intervals = None if intervals is None else intervals.tolist()

    def _context(self, rows, like):
        """Return the constant per-row wing context, in ``like``'s dtype and device."""
        import torch
        if not self.tail_intervals:
            return {"weights": torch.ones(rows, 1, dtype=like.dtype, device=like.device)}
        pairs = torch.as_tensor(self.tail_intervals, dtype=like.dtype, device=like.device)
        lower, upper = (pairs[:, i].expand(rows, -1) for i in (0, 1))
        return {"weights": torch.ones(rows, 1, dtype=like.dtype, device=like.device),
                "lower": lower, "upper": upper, "density": torch.ones_like(lower)}

    def loss(self, y, logw, mu, sigma):
        """Return the scalar composite loss over every row, as ``_objective_loss`` computes it.

        Parameters
        ----------
        y : torch.Tensor
            Targets, ``(rows,)`` or ``(rows, 1)``.
        logw, mu, sigma : torch.Tensor
            ``(rows, K)`` log-weights, means and positive scales (see
            ``mixture_parts``); ``y``'s dtype is the compute dtype of the
            quadrature terms.

        Returns
        -------
        torch.Tensor
            A 0-d tensor that carries gradient to ``logw``, ``mu`` and ``sigma``.

        Raises
        ------
        ValueError
            When the shapes do not pair ``rows`` targets with ``(rows, K)`` parts.
        """
        import torch
        target = y[:, None] if y.dim() == 1 else y
        if (target.dim() != 2 or target.shape[1] != 1 or logw.dim() != 2
                or not logw.shape == mu.shape == sigma.shape
                or logw.shape[0] != target.shape[0]):
            raise ValueError("loss needs targets (rows,) and parts (rows, K)")
        rows = target.shape[0]
        return self._objective_loss(target, logw, mu, sigma, torch.arange(rows, device=y.device),
                                    self._context(rows, target))


class _CDFLocation:
    """Where a ``TorchCDF``'s component means come from: the network's own outputs (free location)."""

    @staticmethod
    def _output_layer(module):
        """Return the mixture head's final linear layer (the encoder's ``head``, or the plain MLP itself)."""
        return getattr(module, "head", module)[-1]

    def attach(self, owner, module):
        """Add any parameter the location needs to a freshly built module; return the module."""
        return module

    def means(self, owner, model, mu):
        """Return the ``(rows, K)`` component means given the network's decoded ones."""
        return mu


class _CDFBiasLocation(_CDFLocation):
    """``fixed_location`` with one head: the output layer's own mean biases, the same for every input."""

    def means(self, owner, model, mu):
        k = owner.components
        return self._output_layer(model).bias[k:2*k][None, :].expand(len(mu), -1)


class _CDFSharedLocation(_CDFLocation):
    """``fixed_location`` with per-task heads (ADR-0335 R1): ONE trainable mean vector for every head.

    Each head sets only its mixture weights and scales. The shared means start from the values
    head 0's mean-bias slice holds after the layer's standard initialisation (a copy, no random
    draw), and are their own parameter, never that slice.
    """

    #: The shared means' name in the module and its state dict.
    NAME = "shared_means"

    def attach(self, owner, module):
        import torch
        k = owner.components
        start = self._output_layer(module).bias.detach()[k:2*k].clone()
        module.register_parameter(self.NAME, torch.nn.Parameter(start))
        return module

    def means(self, owner, model, mu):
        return getattr(model, self.NAME)[None, :].expand(len(mu), -1)


class TorchCDF(_CompositeLossCDF, MixtureMLPCDF):
    """Configurable encoder, family and composite proper scores for scalar CDFs.

    The loss is ``_CompositeLossCDF``'s: ``sum_g w_g * mean_over_all_rows(g) +
    sum_l w_l * mean_over_eligible_rows(l)``: a global term (``nll`` or
    ``crps``) models every date, a local term scores the dates that have
    decision structure and never dilutes its weight on dates without it
    (minibatches are rescaled by the full-training eligible fraction).

    Parameters
    ----------
    encoder : dict
        kind=mlp; kind=gru or kind=lstm with explicit oldest-to-newest
        sequence_indices, disjoint context_indices, hidden_size and num_layers;
        or kind=cnn with the same indices plus channels, kernel_size,
        dilations (one causal layer each) and pooling (``last`` or ``mean``).
    losses : list of dict
        Unique ``{"kind", "weight"}`` terms, weight above zero, at least one
        global (``nll``, ``crps``) and one local (``decision_brier``,
        ``decision_log``, ``wing_twcrps``, ``tail_crps``). ``wing_twcrps`` is
        the indicator-weighted CRPS over the condor wings, read from each
        record's ``intervals`` with normalized density; ``tail_crps`` is the
        same integral at unit weight, the study's ``tail_crps`` metric.
    family : dict or None
        Absent means Gaussian components. ``{"kind": "student", "degrees": k}``
        with integer ``k >= 3`` selects Student components; ``{"kind":
        "gaussian"}`` names the default explicitly.
    fixed_location : bool
        True: the component means do not depend on the input; the network sets only weights
        and scales. With one head they are the output layer's mean biases; with
        ``head_features`` they are one shared trainable vector, identical for every head
        (ADR-0335 R1), started from head 0's mean biases after initialisation.
    context_sources : dict or None
        Absent: every term reads the one attached decision context. Set (ADR-0335 R2): every
        local term, and only those, mapped to ``"declared"`` (the attached context) or
        ``"fixed"`` (the same rows' fixed wings from ``fixed_intervals``, built by
        ``DecisionRegionScores.fixed_wing_records``), such as ``{"tail_crps": "fixed",
        "decision_brier": "declared"}``.
    fixed_intervals : list of [low, high] or None
        The fixed source's wings, required exactly when a term reads ``"fixed"``.
    settings : dict
        Existing mixture training and output-head settings. ``feature_indices``
        (the base class's one rule; absent = every column) picks the encoder's
        input columns, and sequence indices are then positions WITHIN that
        subset. ``head_features`` (one-hot task positions, which must be
        excluded from ``feature_indices``) gives one mixture head per task over
        the shared encoder. The legacy left-tail penalty is refused.

    Examples
    --------
    A plain encoder, a global CRPS term and the wing term, Student components::

        model = TorchCDF(encoder={"kind": "mlp"},
                         family={"kind": "student", "degrees": 5},
                         losses=[{"kind": "crps", "weight": 1.0},
                                 {"kind": "wing_twcrps", "weight": 0.5}],
                         device="cpu")
    """

    _ENCODERS = {"mlp": _CDFMLPEncoder, "gru": _CDFGRUEncoder, "lstm": _CDFLSTMEncoder,
                 "cnn": _CDFCNNEncoder, "external": _CDFExternalEncoder}

    def __init__(self, encoder, losses, family=None, fixed_location=False, context_sources=None,
                 fixed_intervals=None, **settings):
        import copy
        super().__init__(**settings)
        if type(fixed_location) is not bool:
            raise ValueError("fixed_location must be a bool")
        self.fixed_location = fixed_location
        self._location = (_CDFLocation() if not fixed_location else
                          _CDFSharedLocation() if self.head_features else _CDFBiasLocation())
        if self.left_cdf_weight:
            raise ValueError("TorchCDF refuses left_cdf_weight: it trains on composite losses")
        self._refuse_head_inputs()
        if not isinstance(encoder, dict) or encoder.get("kind") not in self._ENCODERS:
            raise ValueError("unknown CDF encoder")
        self._set_composite(losses, family)
        self._set_context_sources(context_sources, fixed_intervals)
        if _is_mps(self.device):
            self._refuse_mps_ops()
        self.encoder_config = copy.deepcopy(encoder)
        self.encoder = self._ENCODERS[encoder["kind"]](self.encoder_config)

    @classmethod
    def _check_checkpoint_support(cls):
        if cls is not TorchCDF:
            raise ValueError("checkpoint serialization unsupported for "+cls.__name__)

    def _checkpoint_settings(self):
        return {**self._equivalence_settings(), "encoder": self.encoder_config,
                "losses": self.loss_config}

    def _forward(self, model, x, heads):
        """Decode the mixture; ``fixed_location`` replaces the means by input-free ones.

        The network then sets only weights and scales: component means do not depend on the input.
        With one head they are the output layer's own mean biases; with per-task heads, one shared
        parameter (``_CDFSharedLocation``), identical for every head.
        """
        logw, mu, sigma = super()._forward(model, x, heads)
        return logw, self._location.means(self, model, mu), sigma

    def validate_encoder(self, features):
        """Check a sequence encoder; MLP has no sequence and is refused."""
        if not {"sequence_indices", "context_indices"} <= set(self.encoder_config):
            raise ValueError("validation requires an explicit sequence encoder layout")
        import torch
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(271)
            module = self._build_module(features).eval()
            x = torch.randn(3, features, device=self.device, requires_grad=True)
            out = module(x)
            for actual in (module(x), torch.cat([module(x[i:i+1]) for i in range(3)])):
                torch.testing.assert_close(out, actual, atol=1e-5, rtol=1e-5)
            module.train()
            module(x).square().sum().backward()
            if not torch.isfinite(out).all() or not torch.isfinite(x.grad).all():
                raise ValueError("nonfinite adapter output/gradient")
            sequence = [i for row in self.encoder_config["sequence_indices"] for i in row]
            context = self.encoder_config["context_indices"]
            if x.grad[:, sequence[:max(1, len(sequence)//4)]].abs().sum() == 0:
                raise ValueError("old sequence inputs have no gradient")
            if context and x.grad[:, context].abs().sum() == 0:
                raise ValueError("context inputs have no gradient")

    def _equivalence_settings(self):
        settings = super()._equivalence_settings()
        if self.family_config is not None:
            settings["family"] = self.family_config
        if self.fixed_location:
            settings["fixed_location"] = True
        if self.context_sources is not None:
            settings["context_sources"] = self.context_sources
        if self.fixed_intervals is not None:
            settings["fixed_intervals"] = self.fixed_intervals
        return settings

    def _build_module(self, features):
        return self._location.attach(self, self.encoder.build(self, features))

    def _research_state(self):
        import torch
        state = {"encoder": self.encoder_config, "losses": self.loss_config,
                 "training_composite_by_seed": self.losses,
                 "epochs_run_by_seed": [len(losses) for losses in self.losses],
                 "stopped_by_patience": self.patience is not None,
                 "peak_cuda_allocated_bytes": (torch.cuda.max_memory_allocated(self.device)
                                               if self.device.startswith("cuda") else 0)}
        if self._was_auto():
            # Only an "auto" request records its outcome; explicit-device documents keep their bytes.
            state["device"] = {"requested": AUTO_DEVICE, "resolved": self.device,
                               "fitted_on": self.fit_device}
        if self.family_config is not None:
            state["family"] = self.family_config
        if self.head_features:
            state["head_features"] = list(self.head_features)
        if self.context_sources is not None:
            state["context_sources"] = self.context_sources
            if self.fixed_intervals is not None:
                state["fixed_intervals"] = self.fixed_intervals
        if self.patience is not None:
            state.update(patience=self.patience, best_epoch_by_seed=self.best_epochs,
                         monitor_loss_by_seed=self.monitor_losses)
        return state


class BoostedTorchCDF(_CompositeLossCDF, _MixtureParameterCDF):
    """LightGBM boosting of the mixture parameters on TorchCDF's composite loss.

    One booster with ``3 * components`` outputs per row (LightGBM's
    multi-output custom objective, ``num_class = 3 * components``) learns the
    raw logits, means and scales that TorchCDF's transform maps to the
    mixture, so its curve is the same type and the study scores it the same
    way. Each round the custom objective returns, by torch autograd, the
    gradient of the composite loss summed over rows (the same ``losses`` and
    ``family`` as TorchCDF) and, with ``hessian="exact"``, its EXACT Hessian
    diagonal: rows are independent, so one second backward pass per output
    column yields every row's own second derivatives. Mixture losses are not
    convex, so a diagonal entry can be zero or negative; it is floored at
    ``hessian_floor`` before LightGBM's Newton leaf step. ``hessian="constant"``
    returns unit Hessians instead: first-order boosting of the same loss (a
    leaf moves by ``learning_rate`` times its mean negative gradient, before
    ``lambda_l2``), several times cheaper per round because the second
    backward passes dominate the exact cost.

    Rounds start from one constant row: equal weights, means at the
    ``components`` midpoint quantiles of the training outcomes and a common
    scale that makes the mixture variance equal theirs. Declared task heads
    (``head_features``) collapse to ONE integer column that LightGBM splits as
    a native categorical, the booster's per-task analogue of TorchCDF's heads.

    Parameters
    ----------
    losses, family : list of dict, dict or None
        TorchCDF's composite terms and component family, same validation.
    components : int
        Mixture components (>= 1).
    n_estimators : int
        Boosting rounds: exactly this many without ``patience``, else the ceiling.
    num_leaves, min_data_in_leaf : int
        Leaves per tree (>= 2) and training rows per leaf (>= 1).
    learning_rate, feature_fraction, lambda_l2 : float
        Shrinkage (> 0), column fraction per tree in (0, 1], L2 leaf penalty (>= 0).
    seed, num_threads : int
        LightGBM seed (>= 0) and threads (>= 1). LightGBM runs deterministic
        and column-wise; a result is pinned for one thread count.
    hessian : str
        ``exact`` (default, the floored second-derivative diagonal) or
        ``constant`` (unit Hessians, first-order steps).
    hessian_floor : float
        Positive floor on the exact Hessian diagonal (unused by ``constant``).
    min_scale : float
        Positive component-scale floor of the parameter transform.
    batch_size : int
        Rows per torch loss evaluation; memory only, rows are independent.
    device : str
        ``cpu`` or ``cuda[:n]`` for the torch loss; LightGBM runs on CPU.
    deterministic : bool
        Torch deterministic algorithms for the loss (CUDA also needs
        ``CUBLAS_WORKSPACE_CONFIG`` set before launch).
    patience : int or None
        As MixtureMLPCDF's: absent trains ``n_estimators`` rounds; an integer
        scores the composite on the calibration rows after every round, keeps
        the best round and stops after ``patience`` rounds without a strict
        improvement; reaching ``n_estimators`` first raises.
    head_features, feature_indices : list of int or None
        One-hot task positions (excluded from ``feature_indices``) and the
        plain input columns (absent = every column, only without heads).
    max_bin : int
        Histogram bins per plain column (>= 2, LightGBM's default 255). The
        task column always gets one bin per training task; binning reads
        every training row (no sampling).

    Examples
    --------
    The weighted CRPS at unit tail weight, early-stopped on calibration rows::

        model = BoostedTorchCDF(losses=[{"kind": "crps", "weight": 1.0},
                                        {"kind": "tail_crps", "weight": 1.0}],
                                components=3, n_estimators=400, patience=20)
    """

    #: Each ``hessian`` mode and the derivative order its objective computes.
    _HESSIAN_ORDERS = {"exact": 2, "constant": 1}

    def __init__(self, losses, family=None, components=3, n_estimators=500, num_leaves=15,
                 min_data_in_leaf=100, learning_rate=.05, feature_fraction=1., lambda_l2=1.,
                 seed=0, num_threads=1, hessian_floor=1e-6, min_scale=_MIN_SCALE,
                 batch_size=4096, device="cpu", deterministic=False, patience=None,
                 head_features=None, feature_indices=None, max_bin=255, hessian="exact"):
        counts = ((n_estimators, 1), (num_leaves, 2), (min_data_in_leaf, 1),
                  (seed, 0), (num_threads, 1), (max_bin, 2))
        rates = (feature_fraction, lambda_l2, hessian_floor)
        if (any(type(v) is not int or v < low for v, low in counts)
                or not self._shared_settings_ok(components, batch_size, learning_rate, min_scale,
                                                deterministic)
                or not all(self._finite(v) for v in rates)
                or hessian_floor <= 0 or lambda_l2 < 0
                or not 0 < feature_fraction <= 1
                or not isinstance(device, str)
                or not (device == "cpu" or device.startswith("cuda"))
                or not isinstance(hessian, str) or hessian not in self._HESSIAN_ORDERS):
            raise ValueError("invalid boosted CDF parameters")
        self.hessian = hessian
        self.patience = self._checked_patience(patience)
        self.head_features = self._checked_heads(head_features)
        self.feature_indices = self._checked_indices(feature_indices)
        self._refuse_head_inputs()
        self._set_composite(losses, family)
        self.components, self.n_estimators, self.num_leaves = components, n_estimators, num_leaves
        self.min_data_in_leaf, self.learning_rate = min_data_in_leaf, float(learning_rate)
        self.feature_fraction, self.lambda_l2 = float(feature_fraction), float(lambda_l2)
        self.seed, self.num_threads = seed, num_threads
        self.hessian_floor, self.min_scale = float(hessian_floor), float(min_scale)
        self.batch_size, self.device, self.deterministic = batch_size, device, deterministic
        self.max_bin = max_bin

    def _booster_params(self):
        """Return LightGBM's parameters: the knobs plus the forced custom-objective ones."""
        return {"objective": "none", "num_class": 3*self.components, "metric": "None",
                "num_leaves": self.num_leaves, "min_data_in_leaf": self.min_data_in_leaf,
                "learning_rate": self.learning_rate, "feature_fraction": self.feature_fraction,
                "lambda_l2": self.lambda_l2, "seed": self.seed, "num_threads": self.num_threads,
                "deterministic": True, "force_col_wise": True, "verbosity": -1}

    def _design(self, x, heads):
        """Return the booster input: the plain columns, then the task code under heads."""
        import numpy as np
        features = np.asarray(self._features(x), dtype=float)
        return np.column_stack([features, heads]) if self.head_features else features

    def _dataset_params(self, design):
        """Return the parameters every dataset of a fit on ``design`` shares.

        A dataset's construction (binning, the ``min_data_in_leaf`` feature
        pre-filter) reads only its own parameters, never the booster's. Binning
        samples every row (plus the task reference's one missing-task row), and
        all datasets carry the same values, so none overrides its reference.
        """
        rows = len(design) + bool(self.head_features)
        params = {**self._booster_params(), "bin_construct_sample_cnt": rows}
        if not self.head_features:
            return {**params, "max_bin": self.max_bin}
        tasks = len(self.head_features)+1  # every task plus the missing-value bin
        return {**params, "max_bin_by_feature": [self.max_bin]*(design.shape[1]-1) + [
            max(self.max_bin, tasks)]}

    def _task_bins(self, design, params):
        """Return a binning reference that gives every training task its own bin.

        LightGBM bins a categorical column into a missing-value bin plus at
        most ``min(distinct values, max_bin)`` categories, dropping the rarest
        once the rest cover 99% of the rows; with no missing value present the
        rarest task would silently share the unseen bin. One extra row with a
        missing task code lifts that cap. A task with fewer rows than LightGBM's
        ``min_data_in_bin`` (default 3) is still dropped, and refused here. A
        column LightGBM pre-filters as unsplittable (zero bins: one task, or
        no split ``min_data_in_leaf`` allows) loses nothing and is accepted.
        """
        import lightgbm
        import numpy as np
        missing = design[:1].copy()
        missing[0, -1] = np.nan
        binning = lightgbm.Dataset(
            np.vstack([design, missing]), categorical_feature=[design.shape[1]-1],
            free_raw_data=False, params=params).construct()
        bins = binning.feature_num_bin(design.shape[1]-1)
        if bins and bins != len(self.seen_heads)+1:
            raise ValueError(
                f"LightGBM binned {bins-1} of {len(self.seen_heads)} training tasks: every "
                "task needs at least min_data_in_bin (default 3) training rows")
        return binning

    def _dataset(self, design, y, reference, params):
        """Return a LightGBM dataset starting every row at the constant start."""
        import lightgbm
        import numpy as np
        return lightgbm.Dataset(
            design, label=y, init_score=np.tile(self.start, (len(design), 1)),
            categorical_feature=[design.shape[1]-1] if self.head_features else "auto",
            reference=reference, free_raw_data=False, params=params)

    def _moment_start(self, y):
        """Return the constant raw start row: quantile means, variance-matched scale."""
        import numpy as np
        k = self.components
        means = np.quantile(y, (np.arange(k)+.5)/k)
        scale = np.sqrt(max(y.var()-means.var(), 0.)/self.family.variance_factor)
        if not scale > self.min_scale:
            raise ValueError(f"training outcomes too concentrated: the start scale {scale:.4g} "
                             f"does not exceed min_scale {self.min_scale}")
        return np.concatenate([np.zeros(k), means,
                               np.full(k, np.log(np.expm1(scale-self.min_scale)))])

    @staticmethod
    def _derivatives(loss, theta, order):
        """Return the gradient and, at ``order`` 2, the exact Hessian diagonal (else None)."""
        import torch
        (gradient,) = torch.autograd.grad(loss, theta, create_graph=order == 2)
        if order < 2:
            return gradient.detach().cpu().numpy(), None
        diagonal = []
        for j in range(theta.shape[1]):
            column = gradient[:, j].sum()
            second = (torch.autograd.grad(column, theta, retain_graph=True, allow_unused=True)[0]
                      if column.requires_grad else None)
            diagonal.append(torch.zeros_like(theta[:, j]) if second is None else second[:, j])
        return (gradient.detach().cpu().numpy(),
                torch.stack(diagonal, 1).detach().cpu().numpy())

    def _raw_composite(self, raw, y, context, order):
        """Return the composite summed over rows at raw outputs, with derivatives to ``order``.

        Parameters
        ----------
        raw : ndarray
            (rows, 3 * components) raw outputs, start included.
        y : Tensor
            The rows' outcomes, from ``_target_tensor``.
        context : dict
            The rows' full context tensors (training or calibration).
        order : int
            0: the value only; 1: also the gradient; 2: also the exact Hessian
            diagonal.

        Returns
        -------
        tuple
            ``(total, gradient, hessian)``: rows times the composite mean, and
            arrays shaped like ``raw`` (None beyond ``order``).
        """
        import numpy as np
        import torch
        raw = np.asarray(raw, dtype=float)
        total, gradients, hessians = 0., [], []
        for start in range(0, len(raw), self.batch_size):
            stop = min(start+self.batch_size, len(raw))
            ix = torch.arange(start, stop, device=self.device)
            theta = torch.tensor(raw[start:stop], dtype=torch.float64, device=self.device,
                                 requires_grad=order > 0)
            with torch.set_grad_enabled(order > 0):
                logw, mu, sigma = self._parts(theta)
                # A chunk's composite times its rows is its exact share of the sum.
                loss = self._objective_loss(y[ix], logw, mu, sigma, ix, context)*(stop-start)
            total += loss.item()
            if order:
                gradient, hessian = self._derivatives(loss, theta, order)
                gradients.append(gradient)
                hessians.append(hessian)
        return (total, np.concatenate(gradients) if order else None,
                np.concatenate(hessians) if order == 2 else None)

    def _boosting_step(self, preds, y, context):
        """Return one round's (grad, hess) for ``hessian`` and record the training composite."""
        import numpy as np
        total, gradient, hessian = self._raw_composite(
            preds, y, context, self._HESSIAN_ORDERS[self.hessian])
        hessian = np.ones_like(gradient) if hessian is None else np.maximum(
            hessian, self.hessian_floor)
        if not (np.isfinite(gradient).all() and np.isfinite(hessian).all()):
            raise ValueError("nonfinite boosted CDF gradient")
        self.losses.append(total/len(gradient))
        return gradient, hessian

    def _monitor_round(self, booster, monitor):
        """Return the composite mean on the calibration rows after this round."""
        (result,) = booster.eval_valid(feval=lambda preds, _: (
            "composite", self._raw_composite(preds, *monitor, 0)[0]/len(preds), False))
        return result[2]

    def _boost(self, booster, target, context):
        """Run one round; return True once LightGBM can add no further split."""
        import lightgbm
        try:
            return booster.update(fobj=lambda preds, _: self._boosting_step(
                preds, target, context))
        except lightgbm.basic.LightGBMError as err:
            raise ValueError(f"LightGBM refused the boosted CDF fit (no usable feature, or "
                             f"too few rows for min_data_in_leaf): {err}") from err

    def _fit(self, x, y, cal_x, cal_y):
        import lightgbm
        import numpy as np
        self._validate_x(cal_x)
        self._features(cal_x)
        y = np.asarray(y, dtype=float)
        heads = self._heads(x)
        self.seen_heads = set(heads)
        target, context = self._target_tensor(y), self._training_context(x)
        self.start = self._moment_start(y)
        design = self._design(x, heads)
        params = self._dataset_params(design)
        reference = self._task_bins(design, params) if self.head_features else None
        train = self._dataset(design, y, reference, params)
        booster = lightgbm.Booster(params=self._booster_params(), train_set=train)
        stop = monitor = None
        if self.patience is not None:
            cal_heads = self._heads(cal_x)
            if not set(cal_heads).issubset(self.seen_heads):
                raise ValueError("unseen head in the calibration rows")
            cal_y = np.asarray(cal_y, dtype=float)
            booster.add_valid(self._dataset(self._design(cal_x, cal_heads), cal_y, train,
                                            params), "calibration")
            monitor = (self._target_tensor(cal_y), self._monitor_context(cal_x))
            stop = _RoundPatienceStop(self.patience)
        self.losses, self.no_split_left, self.patience_exhausted = [], False, False
        for _ in range(self.n_estimators):
            if self._boost(booster, target, context):
                # LightGBM keeps no tree from a round with no split left, and the
                # monitored loss can no longer change: drop the round and stop.
                self.losses.pop()
                self.no_split_left = True
                break
            if stop is not None and stop.exhausted(self._monitor_round(booster, monitor), None):
                self.patience_exhausted = True
                break
        else:
            if stop is not None:
                raise ValueError(
                    f"patience {self.patience} was not exhausted within n_estimators "
                    f"{self.n_estimators}: the monitored loss may still be improving; "
                    "raise n_estimators, the ceiling")
        self.rounds = (stop.best_epoch if stop is not None and stop.history
                       else booster.current_iteration())
        self.monitor_losses = [] if stop is None else stop.history
        self.booster_text = booster.model_to_string(num_iteration=self.rounds)
        self.booster = lightgbm.Booster(model_str=self.booster_text)
        return self

    def curve(self, x):
        """Map the booster's raw outputs plus the start to the family's mixture.

        Parameters
        ----------
        x : array-like
            Feature rows, task columns included when heads are declared.

        Returns
        -------
        MixtureCurve or StudentMixtureCurve
            One mixture per row, ``components`` terms.
        """
        import numpy as np
        import torch
        heads = self._heads(x)
        if not set(heads).issubset(self.seen_heads):
            raise ValueError("unseen head requested")
        raw = self.booster.predict(self._design(x, heads), raw_score=True)
        raw = np.asarray(raw, dtype=float).reshape(len(heads), -1) + self.start
        with torch.no_grad():
            logw, mu, sigma = self._parts(torch.as_tensor(raw, dtype=torch.float64))
        return self._curve(logw.exp().numpy(), mu.numpy(), sigma.numpy())

    def _equivalence_settings(self):
        """Return the settings the equivalence digest covers."""
        settings = {"components": self.components, "losses": self.loss_config,
                    "n_estimators": self.n_estimators, "num_leaves": self.num_leaves,
                    "min_data_in_leaf": self.min_data_in_leaf,
                    "learning_rate": self.learning_rate,
                    "feature_fraction": self.feature_fraction, "lambda_l2": self.lambda_l2,
                    "seed": self.seed, "num_threads": self.num_threads,
                    "hessian": self.hessian, "hessian_floor": self.hessian_floor,
                    "min_scale": self.min_scale, "max_bin": self.max_bin,
                    "batch_size": self.batch_size, "device": self.device,
                    "deterministic": self.deterministic, "head_features": self.head_features}
        optional = {"family": self.family_config, "feature_indices": self.feature_indices,
                    "patience": self.patience}
        settings.update({k: v for k, v in optional.items() if v is not None})
        return settings

    def _equivalence_state(self):
        """Digest the settings, the constant start and the fitted text model."""
        import numpy as np
        digest = hashlib.sha256()
        digest.update(json.dumps(self._equivalence_settings(), sort_keys=True).encode())
        digest.update(np.asarray(self.start, dtype="<f8").tobytes())
        digest.update(self.booster_text.encode())
        return digest.hexdigest()

    def _research_state(self):
        # training_composite_by_round[r] is the composite ENTERING round r+1
        # (its objective call); monitor_loss_by_round[r] is scored AFTER it.
        state = {"losses": self.loss_config, "training_composite_by_round": self.losses,
                 "rounds_run": len(self.losses), "best_round": self.rounds,
                 "stopped_by_patience": self.patience_exhausted,
                 "no_split_left": self.no_split_left,
                 "start": [float(v) for v in self.start]}
        if self.family_config is not None:
            state["family"] = self.family_config
        if self.head_features:
            state["head_features"] = list(self.head_features)
        if self.patience is not None:
            state.update(patience=self.patience, monitor_loss_by_round=self.monitor_losses)
        return state


class DecisionWeightedMixtureMLPCDF(MixtureMLPCDF):
    """Mixture MLP with global NLL plus proper entry-strike CDF scoring.

    Actual entry-chain strikes receive a put/call-balanced Brier term. A fixed
    symmetric grid receives a smaller Brier term, while negative log likelihood
    remains the globally strict proper score. Region weights inspect no outcome.
    """

    def __init__(self, decision_weight=1., global_cdf_weight=.25,
                 global_thresholds=(-4., -3., -2., -1., 0., 1., 2., 3., 4.),
                 **settings):
        import math

        super().__init__(**settings)
        if (any(isinstance(v, bool) or not math.isfinite(v) or v < 0
                       for v in (decision_weight, global_cdf_weight))
                or decision_weight == global_cdf_weight == 0
                or not isinstance(global_thresholds, (list, tuple))
                or len(global_thresholds) < 2
                or any(not math.isfinite(v) for v in global_thresholds)
                or any(a >= b for a, b in zip(global_thresholds,
                                               global_thresholds[1:]))):
            raise ValueError("invalid decision-weighted MLP parameters")
        self.decision_weight = float(decision_weight)
        self.global_cdf_weight = float(global_cdf_weight)
        self.global_thresholds = tuple(float(v) for v in global_thresholds)

    def fit_decision_context(self, fit_context, cal_context):
        self._fit_decisions = _decision_threshold_inventory(fit_context)
        _decision_threshold_inventory(cal_context)
        return self

    @staticmethod
    def _cdf_brier(y, logw, mu, sigma, thresholds, weights):
        import math
        import torch

        z = ((thresholds[:, None, :]-mu[:, :, None])
             /(sigma[:, :, None]*math.sqrt(2.)))
        cdf = (logw.exp()[:, :, None]*(.5*(1.+torch.erf(z)))).sum(1)
        observed = (y <= thresholds).to(cdf.dtype)
        return ((cdf-observed).square()*weights).sum(1).mean()

    def _training_context(self, x):
        import numpy as np
        import torch

        if not hasattr(self, "_fit_decisions") or len(self._fit_decisions) != len(x):
            raise ValueError("identity-keyed decision context was not attached")
        inventory = self._fit_decisions
        width = max(1, max(len(values) for values, _ in inventory))
        thresholds = np.zeros((len(inventory), width), dtype="float32")
        weights = np.zeros_like(thresholds)
        for row, (values, mass) in enumerate(inventory):
            thresholds[row, :len(values)] = values
            weights[row, :len(mass)] = mass
        return (torch.tensor(thresholds, device=self.device),
                torch.tensor(weights, device=self.device),
                torch.tensor(self.global_thresholds, dtype=torch.float32,
                             device=self.device))

    def _extra_training_loss(self, y, logw, mu, sigma, indices, context):
        import torch

        thresholds, weights, global_thresholds = context
        loss = torch.zeros((), dtype=mu.dtype, device=mu.device)
        if self.decision_weight:
            loss = loss + self.decision_weight*self._cdf_brier(
                y, logw, mu, sigma, thresholds[indices], weights[indices])
        if self.global_cdf_weight:
            grid = global_thresholds[None, :].expand(len(y), -1)
            mass = torch.full_like(grid, 1./grid.shape[1])
            loss = loss + self.global_cdf_weight*self._cdf_brier(
                y, logw, mu, sigma, grid, mass)
        return loss

    def _research_state(self):
        return {"objective": "nll_plus_decision_and_global_cdf_brier",
                "decision_weight": self.decision_weight,
                "global_cdf_weight": self.global_cdf_weight,
                "strike_weighting": "deduplicated_put_call_balanced"}


class StudentMixtureMLPCDF(MixtureMLPCDF):
    """Student likelihood and CDF with the same fixed degrees and scale.

    Parameters
    ----------
    degrees : float
        Finite, above two; scale is not standard deviation.
    **settings : dict
        MixtureMLPCDF settings, including optional task heads.

    On a non-finite training step this estimator raises torch's own ``ValueError``
    (the Student distribution validates its arguments) rather than the base
    class's "nonfinite mixture likelihood"; both are ``ValueError``.

    Examples
    --------
    A single heavy-tailed component::

        model = StudentMixtureMLPCDF(degrees=5, components=1)
    """

    def __init__(self, degrees, **settings):
        self.degrees = StudentMixtureCurve([[1]], [[0]], [[1]], degrees).degrees
        super().__init__(**settings)

    def _logp(self, y, mu, sigma):
        from torch.distributions import StudentT
        return StudentT(self.degrees, mu, sigma).log_prob(y)

    def _curve(self, weights, means, scales):
        return StudentMixtureCurve(weights, means, scales, self.degrees)


class SetMixtureCDF(MixtureMLPCDF):
    """Permutation-invariant raw-contract encoder with a mixture-density head."""

    def __init__(self, nodes, node_features, tensor_indices, mask_indices,
                 context_indices, pooling="deepsets", attention_heads=2, **settings):
        positions = [*tensor_indices, *mask_indices, *context_indices]
        if (type(nodes) is not int or type(node_features) is not int
                or min(nodes, node_features) < 1
                or len(tensor_indices) != nodes*node_features
                or len(mask_indices) != nodes or not context_indices
                or any(type(v) is not int or v < 0 for v in positions)
                or len(set(positions)) != len(positions)
                or pooling not in ("deepsets", "attention")
                or type(attention_heads) is not int or attention_heads < 1):
            raise ValueError("invalid set encoder contract")
        self.nodes, self.node_features = nodes, node_features
        self.tensor_indices = tuple(tensor_indices)
        self.mask_indices = tuple(mask_indices)
        self.context_indices = tuple(context_indices)
        self.pooling, self.attention_heads = pooling, attention_heads
        settings.pop("feature_indices", None)
        settings.pop("head_features", None)
        if settings.get("patience") is not None:
            raise ValueError("SetMixtureCDF trains its own loop: patience is unsupported")
        if (settings.get("max_parameters") is not None
                or settings.get("mask_constant_features", False) is not False
                or settings.get("training_telemetry", False) is not False):
            raise ValueError("mixture-loop controls are unsupported by SetMixtureCDF")
        super().__init__(feature_indices=None, head_features=None, **settings)

    def parameter_count(self, features):
        """Refuse the dense-loop counter: this encoder builds a different module."""
        raise ValueError("mixture-loop parameter counting is unsupported by SetMixtureCDF")

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if x.ndim != 2 or max((*self.tensor_indices, *self.mask_indices,
                               *self.context_indices)) >= x.shape[1]:
            raise ValueError("set encoder indices outside input")
        masks = x[:, self.mask_indices]
        nodes = x[:, self.tensor_indices].reshape(len(x), self.nodes, self.node_features)
        if (not np.isin(masks, [0, 1]).all()
                or np.isinf(x[:, self.context_indices]).any()
                or not np.isfinite(nodes[masks == 1]).all()):
            raise ValueError("invalid set mask, active node or context")

    def _arrays_for_torch(self, x, fit=False):
        import numpy as np
        from sklearn.preprocessing import StandardScaler
        x = np.asarray(x, dtype=float)
        masks = x[:, self.mask_indices].astype(float)
        nodes = x[:, self.tensor_indices].reshape(len(x), self.nodes, self.node_features)
        if fit:
            self.node_scaler = StandardScaler().fit(nodes[masks == 1])
            self.context_scaler = StandardScaler().fit(x[:, self.context_indices])
        flat = self.node_scaler.transform(nodes.reshape(-1, self.node_features)).reshape(nodes.shape)
        flat = np.where(masks[:, :, None] == 1, flat, 0.)
        context = self.context_scaler.transform(x[:, self.context_indices])
        return flat, masks, context

    def _build_set_module(self):
        import torch
        width, components = self.hidden[0], self.components
        if self.pooling == "attention" and width % self.attention_heads:
            raise ValueError("attention width must be divisible by attention heads")

        class Module(torch.nn.Module):
            def __init__(module):
                super().__init__()
                module.embed = torch.nn.Sequential(
                    torch.nn.Linear(self.node_features, width), torch.nn.SiLU(),
                    torch.nn.Linear(width, width))
                module.attention = (torch.nn.TransformerEncoder(
                    torch.nn.TransformerEncoderLayer(
                        width, self.attention_heads, 2*width, dropout=self.dropout,
                        activation="gelu", batch_first=True), 1)
                    if self.pooling == "attention" else None)
                layers, size = [], width+len(self.context_indices)
                for hidden in self.hidden[1:]:
                    layers.extend([torch.nn.Linear(size, hidden), torch.nn.SiLU()])
                    size = hidden
                layers.append(torch.nn.Linear(size, 3*components))
                module.head = torch.nn.Sequential(*layers)

            def forward(module, nodes, masks, context):
                encoded = module.embed(nodes)
                if module.attention is not None:
                    safe = masks.clone()
                    empty = safe.sum(1) == 0
                    safe[empty, 0] = 1
                    encoded = module.attention(encoded, src_key_padding_mask=safe == 0)
                    encoded[empty] = 0
                pooled = ((encoded*masks[:, :, None]).sum(1)
                          / masks.sum(1, keepdim=True).clamp_min(1))
                return module.head(torch.cat([pooled, context], dim=1))
        return Module().to(self.device)

    def fit(self, x, y, cal_x, cal_y):
        with self._deterministic_context():
            return self._fit_set(x, y, cal_x, cal_y)

    def _fit_set(self, x, y, cal_x, cal_y):
        import torch
        self._validate_x(x); self._validate_x(cal_x)
        nodes, masks, context = self._arrays_for_torch(x, fit=True)
        tensors = [torch.tensor(v, dtype=torch.float32, device=self.device)
                   for v in (nodes, masks, context)]
        yy = torch.tensor(y[:, None], dtype=torch.float32, device=self.device)
        self.models, self.losses = [], []
        for seed in self.seeds:
            torch.manual_seed(seed)
            model = self._build_set_module()
            optimizer = torch.optim.AdamW(model.parameters(), lr=self.learning_rate,
                                          weight_decay=self.weight_decay)
            losses = []
            for _ in range(self.epochs):
                order = torch.randperm(len(yy), device=self.device); total = 0.
                for start in range(0, len(yy), self.batch_size):
                    ix = order[start:start+self.batch_size]
                    logw, mu, sigma = self._parts(model(*(value[ix] for value in tensors)))
                    loss = -torch.logsumexp(logw+self._logp(yy[ix], mu, sigma), dim=1).mean()
                    if not torch.isfinite(loss):
                        raise ValueError("nonfinite set likelihood")
                    optimizer.zero_grad(); loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 5.); optimizer.step()
                    total += loss.item()*len(ix)
                losses.append(total/len(yy))
            model.eval(); self.models.append(model); self.losses.append(losses)
        return self

    def curve(self, x):
        import numpy as np
        import torch
        self._validate_x(x)
        values = [torch.tensor(v, dtype=torch.float32, device=self.device)
                  for v in self._arrays_for_torch(x)]
        weights, means, scales = [], [], []
        with torch.no_grad():
            for model in self.models:
                logw, mu, sigma = self._parts(model(*values))
                weights.append(logw.exp().cpu().numpy()/len(self.models))
                means.append(mu.cpu().numpy()); scales.append(sigma.cpu().numpy())
        return MixtureCurve(np.concatenate(weights, 1), np.concatenate(means, 1),
                            np.concatenate(scales, 1))


class SplineFlowCDF(CDFEstimator):
    """Conditional one-dimensional rational-quadratic normalizing spline."""

    def __init__(self, probabilities, hidden=32, bins=8, epochs=20,
                 batch_size=1024, learning_rate=.001, weight_decay=.01,
                 tail_bound=8., tail_width=2., seed=829, device="cuda",
                 deterministic=False, feature_indices=None):
        import math
        if (len(probabilities) < 3 or probabilities[0] <= 0 or probabilities[-1] >= 1
                or any(a >= b for a, b in zip(probabilities, probabilities[1:]))
                or any(type(v) is not int or v < 1 for v in
                       (hidden, bins, epochs, batch_size))
                or any(not math.isfinite(v) or v <= 0 for v in
                       (learning_rate, tail_bound, tail_width))
                or not math.isfinite(weight_decay) or weight_decay < 0
                or type(seed) is not int or seed < 0 or type(deterministic) is not bool
                or (feature_indices is not None and
                    (not feature_indices or len(set(feature_indices)) != len(feature_indices)
                     or any(type(v) is not int or v < 0 for v in feature_indices)))):
            raise ValueError("invalid spline-flow parameters")
        self.probabilities = tuple(float(p) for p in probabilities)
        self.hidden, self.bins, self.epochs, self.batch_size = hidden, bins, epochs, batch_size
        self.learning_rate, self.weight_decay = learning_rate, weight_decay
        self.tail_bound, self.tail_width = tail_bound, tail_width
        self.seed, self.device, self.deterministic = seed, device, deterministic
        self.feature_indices = None if feature_indices is None else tuple(feature_indices)

    def _validate_x(self, x):
        import numpy as np
        x = np.asarray(x)
        if (x.ndim != 2 or np.isinf(x).any()
                or (self.feature_indices is not None
                    and max(self.feature_indices) >= x.shape[1])):
            raise ValueError("spline-flow features must be finite")

    def _features(self, x):
        import numpy as np
        x = np.asarray(x)
        return x if self.feature_indices is None else x[:, self.feature_indices]

    def fit(self, x, y, cal_x, cal_y):
        import numpy as np
        import torch
        from sklearn.preprocessing import StandardScaler
        from nflows.distributions.normal import StandardNormal
        from nflows.flows.base import Flow
        from nflows.transforms.autoregressive import MaskedPiecewiseRationalQuadraticAutoregressiveTransform
        self._validate_x(x); self._validate_x(cal_x)
        if self.device.startswith("cuda") and not torch.cuda.is_available():
            raise ValueError("declared CUDA spline flow is unavailable")
        features = self._features(x)
        self.scaler = StandardScaler().fit(features)
        self.y_mean, self.y_scale = float(np.mean(y)), float(np.std(y))
        if not np.isfinite(self.y_scale) or self.y_scale <= 0:
            raise ValueError("spline-flow target has zero scale")
        xx = torch.tensor(self.scaler.transform(features), dtype=torch.float32, device=self.device)
        yy = torch.tensor(((np.asarray(y)-self.y_mean)/self.y_scale)[:, None],
                          dtype=torch.float32, device=self.device)
        torch.manual_seed(self.seed)
        transform = MaskedPiecewiseRationalQuadraticAutoregressiveTransform(
            features=1, hidden_features=self.hidden, context_features=features.shape[1],
            num_bins=self.bins, tails="linear", tail_bound=self.tail_bound,
            num_blocks=2, use_residual_blocks=True, random_mask=False)
        self.model = Flow(transform, StandardNormal([1])).to(self.device)
        optimizer = torch.optim.AdamW(self.model.parameters(), lr=self.learning_rate,
                                      weight_decay=self.weight_decay)
        self.losses = []
        old = torch.are_deterministic_algorithms_enabled()
        if self.deterministic:
            torch.use_deterministic_algorithms(True)
        try:
            for _ in range(self.epochs):
                order = torch.randperm(len(xx), device=self.device); total = 0.
                for start in range(0, len(xx), self.batch_size):
                    ix = order[start:start+self.batch_size]
                    loss = -self.model.log_prob(yy[ix], context=xx[ix]).mean()
                    if not torch.isfinite(loss):
                        raise ValueError("nonfinite spline-flow likelihood")
                    optimizer.zero_grad(); loss.backward()
                    torch.nn.utils.clip_grad_norm_(self.model.parameters(), 5.); optimizer.step()
                    total += loss.item()*len(ix)
                self.losses.append(total/len(xx))
        finally:
            if self.deterministic:
                torch.use_deterministic_algorithms(old)
        self.model.eval()
        return self

    def curve(self, x):
        import numpy as np
        import torch
        from scipy.special import ndtri
        self._validate_x(x)
        context = torch.tensor(self.scaler.transform(self._features(x)), dtype=torch.float32,
                               device=self.device)
        p = np.asarray(self.probabilities)
        z = torch.tensor(np.tile(ndtri(p), len(x))[:, None], dtype=torch.float32,
                         device=self.device)
        repeated = context.repeat_interleave(len(p), dim=0)
        with torch.no_grad():
            q, _ = self.model._transform.inverse(z, context=repeated)
        q = q.cpu().numpy().reshape(len(x), len(p))*self.y_scale+self.y_mean
        q = np.maximum.accumulate(q, axis=1)
        values = np.column_stack([q[:, 0]-self.tail_width, q, q[:, -1]+self.tail_width])
        return GridCurve(values, [0., *self.probabilities, 1.])


class EmpiricalMLPBlendCDF(CDFEstimator):
    """Conservative convex blend of conditioned empirical and mixture MLP CDFs.

    Parameters
    ----------
    mlp_weight : float
        MLP weight in the closed unit interval.
    condition_indices : list of int
        Exact-horizon and group-identity columns for the empirical constituent.
    reference_index, knots : int
        Standardization column and empirical quantile resolution.
    mlp : dict
        Exact constructor parameters for MixtureMLPCDF.

    Examples
    --------
    Prefer the empirical constituent::

        model = EmpiricalMLPBlendCDF(.25, [0, 2, 3], 1, 401,
                                     {"device": "cpu"})
    """

    def __init__(self, mlp_weight, condition_indices, reference_index, knots, mlp):
        import math
        if (isinstance(mlp_weight, bool) or not math.isfinite(mlp_weight)
                or not 0 <= mlp_weight <= 1 or not isinstance(mlp, dict)):
            raise ValueError("invalid empirical-MLP blend parameters")
        if (not isinstance(condition_indices, (list, tuple)) or not condition_indices
                or any(type(value) is not int or value < 0 for value in condition_indices)
                or len(set(condition_indices)) != len(condition_indices)):
            raise ValueError("invalid empirical condition indices")
        self.mlp_weight = float(mlp_weight)
        self.condition_indices = tuple(condition_indices)
        self.reference_index, self.knots = reference_index, knots
        self.mlp_settings = dict(mlp)
        self.empirical = HorizonEmpiricalCDF(condition_indices[0], reference_index, knots,
                                              condition_indices=condition_indices)
        self.mlp = MixtureMLPCDF(**self.mlp_settings)

    def _validate_x(self, x):
        self.empirical._validate_x(x)
        self.mlp._validate_x(x)

    def fit(self, x, y, cal_x, cal_y):
        """Fit both constituents on the same training rows."""
        self.empirical.fit(x, y, cal_x, cal_y)
        self.mlp.fit(x, y, cal_x, cal_y)
        return self

    def curve(self, x):
        """Return the exact configured convex CDF."""
        return ConvexCurve(self.empirical.curve(x), self.mlp.curve(x), self.mlp_weight)

    def _equivalence_state(self):
        """Delegate endpoint identity to the fitted MLP constituent."""
        return self.mlp._equivalence_state()


class AdaptiveEmpiricalMLPBlendCDF(EmpiricalMLPBlendCDF):
    """Calibration-only logistic gate between frozen empirical and MLP CDFs.

    The bounded-grid objective gives each declared reporting cell equal weight.
    Gate imputation and scaling are learned from training features only.
    """

    consumes_calibration_labels = True

    def __init__(self, lower_weight, upper_weight, condition_indices, cell_indices,
                 reference_index, knots, gate_indices, grid_bounds, grid_points,
                 l2, max_iter, tolerance, mlp):
        import math
        if (isinstance(lower_weight, bool) or isinstance(upper_weight, bool)
                or not math.isfinite(lower_weight) or not math.isfinite(upper_weight)
                or not 0 <= lower_weight < upper_weight <= 1
                or not isinstance(cell_indices, (list, tuple)) or not cell_indices
                or any(type(v) is not int or v < 0 for v in cell_indices)
                or len(set(cell_indices)) != len(cell_indices)
                or not isinstance(gate_indices, (list, tuple)) or not gate_indices
                or any(type(v) is not int or v < 0 for v in gate_indices)
                or len(set(gate_indices)) != len(gate_indices)
                or not isinstance(grid_bounds, (list, tuple)) or len(grid_bounds) != 2
                or any(isinstance(v, bool) or not math.isfinite(v) for v in grid_bounds)
                or grid_bounds[0] >= grid_bounds[1]
                or type(grid_points) is not int or grid_points < 2
                or isinstance(l2, bool) or not math.isfinite(l2) or l2 < 0
                or type(max_iter) is not int or max_iter <= 0
                or isinstance(tolerance, bool) or not math.isfinite(tolerance)
                or tolerance <= 0):
            raise ValueError("invalid adaptive blend gate parameters")
        super().__init__(lower_weight, condition_indices, reference_index, knots, mlp)
        self.cell_indices = tuple(cell_indices)
        self.lower_weight, self.upper_weight = float(lower_weight), float(upper_weight)
        self.gate_indices = tuple(gate_indices)
        self.grid_bounds = tuple(float(v) for v in grid_bounds)
        self.grid_points = grid_points
        self.l2, self.max_iter, self.tolerance = float(l2), max_iter, float(tolerance)
        metadata = set(self.cell_indices) - set(self.condition_indices[1:])
        if (not metadata or metadata & (set(self.condition_indices) | {self.reference_index}
                                      | set(self.gate_indices))
                or self.mlp.feature_indices is None
                or metadata & set(self.mlp.feature_indices)):
            raise ValueError("cell metadata must be excluded from model and gate inputs")

    def _validate_x(self, x):
        import numpy as np
        super()._validate_x(x)
        x = np.asarray(x)
        if max((*self.gate_indices, *self.cell_indices)) >= x.shape[1]:
            raise ValueError("gate or cell indices outside input")
        if not np.isfinite(x[:, self.cell_indices]).all():
            raise ValueError("reporting cell metadata must be finite")
        if len(self.condition_indices) > 1:
            ids = x[:, self.condition_indices[1:]]
            if (not np.isfinite(ids).all() or not np.isin(ids, [0, 1]).all()
                    or not (ids.sum(1) == 1).all()):
                raise ValueError("index identities must be finite one-hot")

    def _gate_features(self, x):
        import numpy as np
        x = np.asarray(x, dtype=float)[:, self.gate_indices]
        if np.isinf(x).any():
            raise ValueError("infinite gate feature")
        filled = np.where(np.isnan(x), self.gate_fill, x)
        return (filled - self.gate_mean) / self.gate_scale

    def fit(self, x, y, cal_x, cal_y):
        """Fit frozen endpoints on training and the logistic gate on calibration."""
        import numpy as np
        from scipy.optimize import minimize
        from scipy.special import expit

        self._validate_x(x)
        self._validate_x(cal_x)
        cal_y = np.asarray(cal_y, dtype=float)
        if cal_y.shape != (len(cal_x),) or not np.isfinite(cal_y).all() or not len(cal_y):
            raise ValueError("invalid calibration labels")
        super().fit(x, y, cal_x, cal_y)
        raw = np.asarray(x, dtype=float)[:, self.gate_indices]
        if np.isinf(raw).any():
            raise ValueError("infinite gate feature")
        self.gate_fill = np.array([np.median(v[np.isfinite(v)]) if np.isfinite(v).any()
                                   else 0. for v in raw.T])
        training = np.where(np.isnan(raw), self.gate_fill, raw)
        self.gate_mean = training.mean(0)
        self.gate_scale = training.std(0)
        self.gate_scale[self.gate_scale == 0] = 1.
        features = self._gate_features(cal_x)
        nodes = np.linspace(*self.grid_bounds, self.grid_points)
        empirical = self.empirical.curve(cal_x).cdf(nodes)
        difference = self.mlp.curve(cal_x).cdf(nodes) - empirical
        target = (cal_y[:, None] <= nodes[None, :]).astype(float)
        _, cell = np.unique(np.asarray(cal_x)[:, self.cell_indices],
                            axis=0, return_inverse=True)
        counts = np.bincount(cell)
        row_weight = 1. / (len(counts) * counts[cell])
        self.calibration_row_weights = row_weight.copy()
        span = self.upper_weight - self.lower_weight

        def objective(parameters):
            sigmoid = expit(parameters[0] + features @ parameters[1:])
            weight = self.lower_weight + span * sigmoid
            residual = empirical + weight[:, None] * difference - target
            loss = np.dot(row_weight, np.mean(residual**2, axis=1))
            loss += self.l2 * np.dot(parameters[1:], parameters[1:])
            row_gradient = (2 * row_weight * np.mean(residual * difference, axis=1)
                            * span * sigmoid * (1 - sigmoid))
            gradient = np.r_[row_gradient.sum(), features.T @ row_gradient
                             + 2 * self.l2 * parameters[1:]]
            return loss, gradient

        result = minimize(objective, np.zeros(features.shape[1] + 1), jac=True,
                          method="L-BFGS-B", options={"maxiter": self.max_iter,
                                                        "ftol": self.tolerance})
        if (not result.success or not np.isfinite(result.x).all()
                or not np.isfinite(result.fun)):
            raise ValueError(f"adaptive blend gate failed: {result.message}")
        self.gate_parameters = result.x
        self.gate_result = {"success": bool(result.success), "iterations": int(result.nit),
                            "objective": float(result.fun)}
        return self

    def curve(self, x):
        """Return row-wise bounded convex forecasts from the fitted gate."""
        from scipy.special import expit
        self._validate_x(x)
        features = self._gate_features(x)
        weight = self.lower_weight + (self.upper_weight - self.lower_weight) * expit(
            self.gate_parameters[0] + features @ self.gate_parameters[1:])
        return ConvexCurve(self.empirical.curve(x), self.mlp.curve(x), weight)


class _SplitPlan(ABC):
    """How a study carves its bands: one subclass per config grammar.

    ``column`` names the score column that carries the split id. The study
    asks the plan for every split-shaped fact (ids, bands, the rows a split
    evaluates), so a new grammar is a subclass, never a branch in the study.

    Task admission (ADR-0236 amendment, owner option B) is every grammar's,
    once a study declares ``min_task_fit_rows`` (``admits``): a group WAITS in
    a split while its fit band holds fewer rows, and sits the split out: its
    fit, calibration and evaluation rows are dropped for every model alike
    (a head fitted on a few rows would never be scored). ``min_task_cal_rows``
    (optional beside it, ADR-0236 amendment 3) also makes a group wait while
    its calibration band holds fewer rows: a per-group fit that early-stops on
    its own calibration rows cannot fit without them. An admitted group
    with no evaluation row has nothing to score in that split. Undeclared,
    the study keeps its old rule: every group needs rows in every band of
    every split.
    """

    column = ""
    #: The three band names, in ``bands`` order, as the admission ledger counts them.
    BANDS = ("fit", "calibration", "evaluation")

    def __init__(self, config):
        self.date, self.end, self.group = config["date"], config["end"], config["group"]
        self.admits = "min_task_fit_rows" in config
        self.min_task_fit_rows = config.get("min_task_fit_rows", _DEFAULT_MIN_TASK_FIT_ROWS)
        if type(self.min_task_fit_rows) is not int or self.min_task_fit_rows < 1:
            raise ValueError("min_task_fit_rows must be an integer >= 1")
        self.min_task_cal_rows = config.get("min_task_cal_rows", 0)
        if "min_task_cal_rows" in config and (
                not self.admits or type(self.min_task_cal_rows) is not int
                or self.min_task_cal_rows < 1):
            raise ValueError("min_task_cal_rows must be an integer >= 1, declared beside "
                             "min_task_fit_rows")

    @abstractmethod
    def ids(self):
        """Return the split ids one run fits, oldest first."""

    @abstractmethod
    def bands(self, frame, split, calendar):
        """Return the (fit, calibration, evaluation) rows of one split of ``frame``."""

    @abstractmethod
    def evaluation(self, frame, split):
        """Return the evaluation rows of one split of ``frame``, before admission."""

    def band_counts(self, frame, split, calendar):
        """Return each group's row count in each band of one split.

        Parameters
        ----------
        frame : DataFrame
            The run's rows; only the group, date and end columns are read.
        split : int
            One split id.
        calendar : list or None
            The run's calendar (see :meth:`calendar`).

        Returns
        -------
        DataFrame
            One row per group of ``frame`` (zeros where it has no row in the
            split), one int column per :attr:`BANDS` name, sorted by group.
        """
        import pandas as pd
        narrow = frame[list(dict.fromkeys([self.group, self.date, self.end]))]
        counts = pd.DataFrame({name: band[self.group].value_counts() for name, band in
                               zip(self.BANDS, self.bands(narrow, split, calendar))},
                              columns=list(self.BANDS))
        groups = sorted(pd.unique(narrow[self.group]))
        return counts.reindex(groups).fillna(0).astype(int)

    def waiting(self, counts):
        """Return the groups of :meth:`band_counts` whose fit or calibration band is below its minimum."""
        return set(counts.index[(counts["fit"] < self.min_task_fit_rows)
                                | (counts["calibration"] < self.min_task_cal_rows)])

    def evaluated(self, counts):
        """Return the groups a split scores: admitted, with an evaluation row (the one rule)."""
        return set(counts.index[counts["evaluation"] > 0]) - self.waiting(counts)

    def admission(self, counts, split):
        """Return the ledger rows of the groups one split does not evaluate.

        Parameters
        ----------
        counts : DataFrame
            :meth:`band_counts` of the split.
        split : int
            The split id the rows name.

        Returns
        -------
        list of dict
            Per group of the frame, in group order: ``reason`` (``waiting``: fit
            band below ``min_task_fit_rows`` or calibration band below
            ``min_task_cal_rows``, every band's rows dropped, none
            when it has no row in the split; ``no_evaluation_rows``: admitted,
            nothing to score), the three band counts and the rows dropped from
            each.
        """
        rows, waiting, evaluated = [], self.waiting(counts), self.evaluated(counts)
        for group, n in counts.iterrows():
            if group in evaluated:
                continue
            dropped = group in waiting
            rows.append({"group": group, self.column: split,
                         "reason": "waiting" if dropped else "no_evaluation_rows",
                         **{f"{band}_rows": int(n[band]) for band in self.BANDS},
                         **{f"dropped_{band}_rows": int(n[band]) if dropped else 0
                            for band in self.BANDS}})
        return rows

    def expected(self, frame, ids):
        """Return the rows the splits ``ids`` evaluate: every admitted group's evaluation rows."""
        import pandas as pd
        calendar, parts = self.calendar(frame), []
        for split in ids:
            rows = self.evaluation(frame, split)
            scored = self.evaluated(self.band_counts(frame, split, calendar))
            parts.append(rows[rows[self.group].isin(scored)])
        return pd.concat(parts)

    @abstractmethod
    def assigned(self, dates):
        """Return the split id each evaluation date belongs to."""

    @abstractmethod
    def stage(self, ids):
        """Return the config keys that make a study fit exactly the splits ``ids``."""

    def calendar(self, frame):
        """Return the run's date calendar, for grammars that count dates."""
        return None

    def lock(self, frame):
        """Refuse rows the grammar forbids reading; the default forbids none."""


class _YearPlan(_SplitPlan):
    """Calendar years: the evaluation year, the year before it as calibration."""

    column = "year"

    def __init__(self, config):
        super().__init__(config)
        self.years, self.development_end = config["years"], config["development_end"]

    def ids(self):
        return list(self.years)

    def bands(self, frame, split, calendar):
        return ChronologicalCDFStudy._split_validated(frame, split, self.date, self.end)

    def evaluation(self, frame, split):
        return ChronologicalCDFStudy._split_validated(frame, split, self.date, self.end)[2]

    def assigned(self, dates):
        return dates.str[:4].astype(int)

    def stage(self, ids):
        return {"years": ids}


class _FoldPlan(_SplitPlan):
    """Count-sized folds from a pinned ``rolling-origin-plan`` table (ADR-0223).

    Each fold evaluates on its validation dates, calibrates on the last
    ``cal_n`` calendar dates of its train window and fits on the earlier ones;
    labels are purged with ``kinds_split.label_reaches``. Warm-up rows whose
    label reaches ``scored_start`` are dropped (ADR-0222's seam), so selection
    never sees a label that settles inside scored evidence.
    """

    column = "fold"
    #: The fold roles ``rolling-origin-plan`` writes; a test pins them to its constants.
    ROLES = ("warmup", "scored")
    _SPEC_KEYS = {"path", "sha256", "holdout_start", "cal_n", "roles", "notes"}
    _EDGES = ("train_start", "train_end", "val_start", "val_end")

    def __init__(self, config):
        super().__init__(config)
        self.spec = spec = config["fold_table"]
        self._check_spec(spec)
        self.cal_n, self.holdout = spec["cal_n"], spec["holdout_start"]
        rows = self._read(spec)
        self._check_folds(rows)
        self.folds = {row["fold"]: row for row in rows}
        ids = sorted(self.folds)
        self.warmup_ids = [i for i in ids if self.folds[i]["role"] == "warmup"]
        self.scored_ids = [i for i in ids if self.folds[i]["role"] == "scored"]
        self.scored_start = self.folds[self.scored_ids[0]]["val_start"]
        self.development_end = max(self.warmup_ids, default=0)

    def _check_spec(self, spec):
        """Refuse a malformed ``fold_table`` block by name."""
        if (not isinstance(spec, dict) or set(spec)-self._SPEC_KEYS
                or (self._SPEC_KEYS-{"notes"})-set(spec)):
            raise ValueError("invalid fold_table: needs exactly path, sha256, "
                             "holdout_start, cal_n, roles (and optional notes)")
        sha, roles, problems = spec["sha256"], spec["roles"], []
        if not isinstance(spec["path"], str) or not spec["path"]:
            problems.append("path must be a nonempty string")
        if not (isinstance(sha, str) and len(sha) == 64
                and all(ch in "0123456789abcdef" for ch in sha)):
            problems.append("sha256 must be 64 lowercase hex digits")
        if date_problem(spec["holdout_start"]):
            problems.append("holdout_start must be an ISO date")
        if type(spec["cal_n"]) is not int or spec["cal_n"] < 1:
            problems.append("cal_n must be an integer >= 1")
        if (not isinstance(roles, list) or not roles or len(set(roles)) != len(roles)
                or not set(roles) <= set(self.ROLES)):
            problems.append(f"roles must be a nonempty list of unique roles from {self.ROLES}")
        if problems:
            raise ValueError("invalid fold_table: " + "; ".join(problems))

    @staticmethod
    def _read(spec):
        """Return the table's rows, refusing a file that is not the pinned one."""
        raw = Path(spec["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError(f"fold table sha256 mismatch: {spec['path']} is not the pinned file")
        return [json.loads(line) for line in raw.decode().splitlines() if line]

    def _check_folds(self, rows):
        """Refuse rows that are not plan folds, reach the holdout or misorder the roles."""
        for row in rows:
            if (not isinstance(row, dict) or type(row.get("fold")) is not int
                    or row.get("role") not in self.ROLES
                    or any(date_problem(row.get(edge)) for edge in self._EDGES)
                    or not row["train_start"] <= row["train_end"] < row["val_start"]
                    <= row["val_end"]):
                raise ValueError(f"fold table row is not a rolling-origin-plan fold: {row!r}")
            if label_reaches(row["val_end"], self.holdout):
                raise ValueError(f"fold {row['fold']} validates through {row['val_end']}, on or "
                                 f"after holdout_start {self.holdout}")
        roles = [row["role"] for row in sorted(rows, key=lambda row: row["fold"])]
        if (len({row["fold"] for row in rows}) != len(rows) or "scored" not in roles
                or roles != sorted(roles, key=self.ROLES.index)):
            raise ValueError("fold table needs unique folds, a scored fold and every "
                             "warmup fold before it")

    def ids(self):
        return [i for i in sorted(self.folds) if self.folds[i]["role"] in self.spec["roles"]]

    def calendar(self, frame):
        return sorted(frame[self.date].unique())

    def evaluation(self, frame, split):
        """Return a fold's evaluation rows, warm-up ones cut at the scored seam."""
        fold, date = self.folds[split], frame[self.date]
        rows = (date >= fold["val_start"]) & (date <= fold["val_end"])
        if fold["role"] == "warmup":
            rows &= ~label_reaches(frame[self.end], self.scored_start)
        return frame[rows]

    def bands(self, frame, split, calendar):
        fold = self.folds[split]
        days = [d for d in calendar if fold["train_start"] <= d <= fold["train_end"]]
        start = (days[-self.cal_n:] or [fold["train_start"]])[0]
        date, end = frame[self.date], frame[self.end]
        train = (date >= fold["train_start"]) & (date <= fold["train_end"])
        return (frame[train & (date < start) & ~label_reaches(end, start)],
                frame[train & (date >= start) & ~label_reaches(end, fold["val_start"])],
                self.evaluation(frame, split))

    def assigned(self, dates):
        import pandas as pd
        result = pd.Series(0, index=dates.index)
        for number, fold in self.folds.items():
            result[(dates >= fold["val_start"]) & (dates <= fold["val_end"])] = number
        return result

    def stage(self, ids):
        roles = {self.folds[i]["role"] for i in ids}
        return {"fold_table": {**self.spec, "roles": [r for r in self.ROLES if r in roles]}}

    def lock(self, frame):
        for field in (self.date, self.end):
            late = label_reaches(frame[field], self.holdout)
            if late.any():
                raise ValueError(
                    f"{field} {frame.loc[late, field].min()} is on or after holdout_start "
                    f"{self.holdout}: the holdout is locked and is never read")


class ChronologicalCDFStudy:
    """JSON-driven paired research, with purged training/calibration/year splits.

    Parameters
    ----------
    config : dict
        Fields, features, named estimator imports, integration resolutions and
        output directory, and ONE split grammar: ``years`` with
        ``development_end`` (calendar years), or ``fold_table`` (``path``,
        ``sha256``, ``holdout_start``, ``cal_n``, ``roles``: the pinned
        ``rolling-origin-plan`` folds of ADR-0223, whose ``roles`` pick the
        folds this run fits). Unknown top-level keys refuse.

    Examples
    --------
    Run on an already constructed, provenance-pinned panel::

        study = ChronologicalCDFStudy(config)
        result = study.run(panel)
    """

    KEYS = {"features", "group", "date", "end", "horizon", "target", "reference",
            "models", "years", "output", "samples", "tail_intervals", "tail_points",
            "calibration_knots", "development_end", "bootstrap", "reference_model",
            "comparison_references", "identity", "series_identity", "tail_probabilities",
            "decision_context", "frozen_variants", "promotion_guard", "decision_acceptance",
            "wing_metrics", "fold_table", "tail_weight", "min_task_fit_rows",
            "min_task_cal_rows", "notes"}
    #: The per-row ``crps + tail_weight * tail_crps`` column, scored (and the
    #: development selection and paired intervals extended to it) only when
    #: ``tail_weight`` is declared (ADR-0236).
    WEIGHTED_METRIC = "weighted_crps"
    #: The task-admission ledger every run writes beside ``counts.json`` (ADR-0236 amendment).
    ADMISSION_FILE = "admission.json"
    #: The environment variable naming how many processes fit groups at once (ADR-0236
    #: amendment 3); unset means 1, the in-process loop. A machine's width, never a
    #: document's (ADR-0093): a graded knob would move the study identity when tuned.
    GROUP_WORKERS_ENV = "DSKIT_GROUP_WORKERS"

    def __init__(self, config):
        unknown = set(config)-self.KEYS
        optional = {"notes", "tail_probabilities", "decision_context",
                    "frozen_variants", "promotion_guard", "decision_acceptance",
                    "wing_metrics", "fold_table", "tail_weight", "min_task_fit_rows",
                    "min_task_cal_rows"}
        folds = "fold_table" in config
        year_keys = {"years", "development_end"}
        missing = self.KEYS-optional-set(config)-(year_keys if folds else set())
        if unknown or missing:
            raise ValueError(f"unknown keys {unknown}; missing keys {missing}")
        if folds and year_keys & set(config):
            raise ValueError(f"fold_table replaces {sorted(year_keys & set(config))}: "
                             "declare exactly one of years or fold_table")
        if "wing_metrics" in config and (type(config["wing_metrics"]) is not bool
                                         or (config["wing_metrics"]
                                             and not config.get("decision_context"))):
            raise ValueError("wing metrics must be a bool and need a decision context")
        if "tail_weight" in config:
            import math
            weight = config["tail_weight"]
            if type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0:
                raise ValueError("tail_weight must be a finite number above zero")
            self._pin_tail_weight(config)
        for spec in config["models"].values():
            if (set(spec)-{"class", "params", "calibrate", "pooled", "equivalence", "notes"}
                    or not {"class", "params", "calibrate"}.issubset(spec)
                    or type(self._pooled(spec)) is not bool
                    or ("equivalence" in spec and (not isinstance(spec["equivalence"], str)
                                                   or not spec["equivalence"]))):
                raise ValueError("invalid model specification keys or pooled flag")
            if spec["calibrate"] and self._consumes_calibration(spec):
                raise ValueError("estimator consumes calibration labels; second map refused")
        frozen = config.get("frozen_variants")
        if (frozen is not None
                and (set(frozen) != set(config["models"])
                     or any(value not in ("raw", "calibrated")
                            for value in frozen.values()))):
            raise ValueError("invalid frozen variants")
        guard = config.get("promotion_guard")
        guard_keys = {"reference", "candidate", "local_metric", "blocks",
                      "min_lower_bound", "noninferiority_pct", "coverage_targets",
                      "max_coverage_deviation_increase", "authority"}
        if guard is not None:
            import math
            if (set(guard) != guard_keys
                    or guard["reference"] not in config["models"]
                    or guard["candidate"] not in config["models"]
                    or guard["reference"] == guard["candidate"]
                    or guard["local_metric"] != "decision_strike_brier"
                    or not isinstance(guard["blocks"], list) or not guard["blocks"]
                    or any(type(v) is not int or v not in config["bootstrap"]["blocks"]
                           for v in guard["blocks"])
                    or len(set(guard["blocks"])) != len(guard["blocks"])
                    or isinstance(guard["min_lower_bound"], bool)
                    or not math.isfinite(guard["min_lower_bound"])
                    or set(guard["noninferiority_pct"]) != {
                        "crps", "tail_crps", "lower_tail_quantile_score",
                        "upper_tail_quantile_score"}
                    or any(isinstance(v, bool) or not math.isfinite(v) or v < 0
                           for v in guard["noninferiority_pct"].values())
                    or guard["coverage_targets"] != {"below_05": .05, "above_95": .05}
                    or isinstance(guard["max_coverage_deviation_increase"], bool)
                    or not math.isfinite(guard["max_coverage_deviation_increase"])
                    or guard["max_coverage_deviation_increase"] < 0
                    or guard["authority"] != "descriptive_only"):
                raise ValueError("invalid descriptive promotion guard")
        acceptance = config.get("decision_acceptance")
        if acceptance is not None:
            import math
            if (set(acceptance) != {"blocks", "min_lower_bound", "max_bias_increase"}
                    or not config.get("decision_context")
                    or config.get("promotion_guard") is not None
                    or not acceptance["blocks"]
                    or not set(acceptance["blocks"]).issubset(config["bootstrap"]["blocks"])
                    or any(type(acceptance[k]) not in (int, float)
                           or not math.isfinite(acceptance[k])
                           for k in ("min_lower_bound", "max_bias_increase"))
                    or acceptance["max_bias_increase"] < 0):
                raise ValueError("invalid decision-only acceptance guard")
        self.config = config
        self.plan = (_FoldPlan if folds else _YearPlan)(config)

    def to_obj(self):
        """Return the JSON configuration for the canonical identity owner."""
        return self.config

    @staticmethod
    def _estimator(spec):
        """Return the estimator class a model spec names."""
        module, cls = spec["class"].split(":")
        return getattr(importlib.import_module(module), cls)

    @staticmethod
    def _pooled(spec):
        """Say whether a model spec fits once over every group (``pooled``, default False)."""
        return spec.get("pooled", False)

    @classmethod
    def _consumes_calibration(cls, spec):
        """Say whether a model's fit reads its calibration rows' labels (a monitor or a map)."""
        return bool(getattr(cls._estimator(spec), "consumes_calibration_labels", False)
                    or spec["params"].get("patience") is not None)

    def _reads_group_calibration(self, spec):
        """Say whether a model needs the group's own calibration rows in a split.

        A calibrated variant maps through them, and a per-group (unpooled) fit is
        handed them unless its class declares ``ignores_calibration_rows``; a
        pooled fit monitors on the pooled calibration slice, never one group's.
        """
        return spec["calibrate"] or not (
            self._pooled(spec)
            or getattr(self._estimator(spec), "ignores_calibration_rows", False))

    def _admission(self, frame, calendar):
        """Return each split's band counts and write the run's admission ledger."""
        counts = {split: self.plan.band_counts(frame, split, calendar) for split in self.plan.ids()}
        rows = [row for split, n in counts.items() for row in self.plan.admission(n, split)]
        # The calibration floor is recorded only when declared, so older ledgers do not move.
        floor = self.plan.min_task_cal_rows
        ledger = {"min_task_fit_rows": self.plan.min_task_fit_rows,
                  **({"min_task_cal_rows": floor} if floor else {}),
                  "split": self.plan.column,
                  "not_evaluated": rows,
                  "dropped_rows": {band: sum(r[f"dropped_{band}_rows"] for r in rows)
                                   for band in self.plan.BANDS}}
        (Path(self.config["output"])/self.ADMISSION_FILE).write_text(
            json.dumps(ledger, indent=2, default=int))
        return counts

    @staticmethod
    def _transform(imputer, band, features):
        """Impute a band's features; an empty band gives an empty matrix, not a refusal."""
        import numpy as np
        if band.empty:
            return np.empty((0, len(features)))
        return imputer.transform(band[features])

    @staticmethod
    def _pin_tail_weight(config):
        """Refuse a model that trains on ``tail_crps`` but not on this study's ``weighted_crps``.

        Parameters
        ----------
        config : dict
            A study configuration declaring ``tail_weight``.

        Raises
        ------
        ValueError
            When a model's ``losses`` hold ``tail_crps`` and are not exactly
            ``crps`` and ``tail_crps`` at weights in the ratio 1 : ``tail_weight``
            (any common scale is the same objective), or when a
            ``decision_context`` is declared: its wings, not ``tail_intervals``,
            would then be the loss's intervals; or when ``tail_intervals``
            overlap (the loss integrates their union, the metric each one).
        """
        import math
        weight = config["tail_weight"]
        for name, spec in config["models"].items():
            params = spec.get("params") if isinstance(spec, dict) else None
            losses = params.get("losses") if isinstance(params, dict) else None
            if not isinstance(losses, list):
                continue
            terms = {t.get("kind"): t.get("weight") for t in losses if isinstance(t, dict)}
            if "tail_crps" not in terms:
                continue
            if config.get("decision_context"):
                raise ValueError(f"{name} trains on tail_crps under a decision_context: its "
                                 "wings, not tail_intervals, would be integrated")
            if DecisionRegionScores.overlapping(config["tail_intervals"]):
                raise ValueError(f"{name} trains on tail_crps over overlapping tail_intervals: "
                                 "the loss integrates their union, tail_crps each interval")
            if (set(terms) != {"crps", "tail_crps"}
                    or any(type(terms[k]) not in (int, float) for k in terms)
                    or not math.isclose(terms["tail_crps"], weight*terms["crps"], rel_tol=1e-9)):
                raise ValueError(f"{name} trains on tail_crps but not on exactly crps + "
                                 f"tail_weight ({weight}) x tail_crps, the weighted_crps "
                                 "this study scores")

    def decision_context_rows(self, frame):
        """Return identity-bound fixed-tail or caller-supplied training context."""
        return self._decision_context_rows(frame)

    def _decision_context_rows(self, frame):
        """Return context only after binding every record to its frame identity.

        No ``decision_context`` declared: every row gets the configured ``tail_intervals`` as
        its wing intervals and their distinct endpoints, equally weighted, as its strike
        inventory (the loss requires the two together), so the composite loss (one global and
        one local term) trains on fixed wings of the normalized return. Declared: each cell of
        that column is a record or its JSON text, bound to its row's identity.
        """
        field = self.config.get("decision_context")
        if field is None:
            return DecisionRegionScores.fixed_wing_records(
                frame[self.config["identity"]].itertuples(index=False, name=None),
                self.config["tail_intervals"])
        if not field or field not in frame:
            raise ValueError("decision-aware model lacks frozen context")
        # A cell is a record, or its JSON text (a flat column a bounded parquet reader can carry).
        context = [json.loads(cell) if isinstance(cell, str) else cell
                   for cell in frame[field].tolist()]
        expected = [tuple(row) for row in frame[self.config["identity"]].itertuples(
            index=False, name=None)]
        if len(context) != len(expected) or any(
                not isinstance(record, dict)
                or tuple(record.get("identity", ())) != identity
                for record, identity in zip(context, expected)):
            raise ValueError("decision context and forecast identity mismatch")
        return context

    def _validate_decision_scores(self, scores):
        import numpy as np
        if "decision_strike_brier" not in scores:
            if self.config.get("decision_context"):
                raise ValueError("decision scores missing")
            return
        keys = self.config["identity"]
        owners = DecisionRegionScores.METRIC_COUNTS
        counted = [metric for metric in owners if metric in scores]
        columns = sorted({owners[metric] for metric in counted})
        reference = None
        for _, rows in scores.groupby(["model", "variant"]):
            if rows.duplicated(keys).any():
                raise ValueError("duplicate decision score identity")
            rows = rows.sort_values(keys).reset_index(drop=True)
            if any(column not in rows for column in columns):
                raise ValueError("decision observation counts missing")
            for column in columns:
                counts = rows[column]
                if (not np.isfinite(counts).all() or (counts < 0).any()
                        or (counts != counts.astype(int)).any()):
                    raise ValueError("invalid decision counts")
            for metric in counted:
                eligible, values = rows[owners[metric]] > 0, rows[metric]
                if (not np.isfinite(values[eligible]).all()
                        or not values[~eligible].isna().all()):
                    raise ValueError("decision score eligibility mismatch")
            shape = rows[keys + columns]
            if reference is not None and not shape.equals(reference):
                raise ValueError("unpaired decision eligibility or identities")
            reference = shape

    def _equal_cell_skill(self, band, candidate, reference):
        """Return percent skill of per-row scores, equal-weighting group/horizon cells."""
        c = self.config
        paired = band[[c["group"], c["horizon"]]].copy()
        paired["candidate"], paired["reference"] = candidate, reference
        means = paired.groupby([c["group"], c["horizon"]])[["candidate", "reference"]].mean().dropna()
        return (float(100*(1-(means.candidate/means.reference).mean()))
                if len(means) and (means.reference > 0).all() else None)

    #: The flat per-fold loss table written beside ``counts.json`` (one row per
    #: group, fold and trained model), and the research-state fields it carries.
    FOLD_LOSSES_FILE = "fold_losses.csv"
    LOSS_STATE_FIELDS = ("epochs_run_by_seed", "best_epoch_by_seed", "stopped_by_patience",
                         "patience", "rounds_run", "best_round")
    LOSS_SUFFIX, STATE_SUFFIX = "_losses", "_research_state"

    @classmethod
    def _loss_rows(cls, counts, column):
        """Flatten counts.json into one row per (group, fold, model) with band-prefixed losses."""
        rows = []
        for entry in counts:
            for key in entry:
                if not key.endswith(cls.LOSS_SUFFIX):
                    continue
                name = key[:-len(cls.LOSS_SUFFIX)]
                row = {"group": entry["group"], column: entry[column], "model": name}
                for band, report in entry[key].items():
                    for field, value in report.items():
                        if field == "terms":
                            row.update({f"{band}_{kind}": term["mean"]
                                        for kind, term in value.items()})
                        elif value is None or isinstance(value, (int, float, bool)):
                            row[f"{band}_{field}"] = value
                state = entry.get(name+cls.STATE_SUFFIX, {})
                row.update({f: state[f] for f in cls.LOSS_STATE_FIELDS if f in state})
                rows.append(row)
        return rows

    def _loss_telemetry(self, model, imputer, baseline, baseline_imputer, fit, cal, val):
        import numpy as np
        c = self.config
        result = {}
        for label, band in (("training", fit), ("calibration", cal), ("validation", val)):
            if band.empty:  # an admitted group's calibration band may be (ADR-0236 amendment)
                result[label] = {"n": 0, "scope": "reported_group_slice", "dates": 0}
                continue
            bx = imputer.transform(band[c["features"]])
            by = (band[c["target"]]/band[c["reference"]]).to_numpy()
            context = self._decision_context_rows(band)
            report = model.loss_report(bx, by, context)
            scorer = DecisionRegionScores(context)
            curve = model.curve(bx)
            baseline_curve = baseline.curve(baseline_imputer.transform(band[c["features"]]))
            candidate = scorer.score(curve, by)["decision_strike_brier"]
            reference = scorer.score(baseline_curve, by)["decision_strike_brier"]
            report["decision_skill_pct"] = self._equal_cell_skill(band, candidate, reference)
            report["decision_brier"] = float(np.nanmean(candidate)) if report["eligible_n"] else None
            report["reference_decision_brier"] = float(np.nanmean(reference)) if report["eligible_n"] else None
            if c.get("wing_metrics"):
                key = DecisionRegionScores.WING_METRICS[0]
                wing = scorer.wing_score(curve, by)[key]
                wing_reference = scorer.wing_score(baseline_curve, by)[key]
                # A row with strikes but no wing is NaN here, so "any row scored" is the wing test.
                report["wing_twcrps"] = float(np.nanmean(wing)) if np.isfinite(wing).any() else None
                report["reference_wing_twcrps"] = (
                    float(np.nanmean(wing_reference)) if np.isfinite(wing_reference).any() else None)
                report["wing_twcrps_skill_pct"] = self._equal_cell_skill(
                    band, wing, wing_reference)
            report["scope"] = "reported_group_slice"
            report["dates"] = int(band[c["date"]].nunique())
            report["eligible_dates"] = int(band.loc[np.isfinite(candidate), c["date"]].nunique())
            report["excluded_n"] = report["n"]-report["eligible_n"]
            result[label] = report
        return result

    def summarize(self, scores, selected_variants=None):
        """Select calibration on development only; report paired later scores.

        Parameters
        ----------
        scores : DataFrame
            Output of run, including development and research-validation years.
        selected_variants : dict or None
            Optional variants frozen by a prior development-only HPO stage.

        Returns
        -------
        dict
            Selected variants, rankings, grids and paired date-block uncertainty.
            All files are evidence, never a promotion or trading gate.
        """
        import numpy as np
        import pandas as pd

        c = self.config
        if c.get("decision_acceptance"):
            self._validate_decision_scores(scores)
        output = Path(c["output"])
        cells = [c["group"], c["horizon"]]
        split = self.plan.column
        dev = scores[scores[split] <= self.plan.development_end]
        later = scores[scores[split] > self.plan.development_end]
        weighted = [self.WEIGHTED_METRIC] if "tail_weight" in c else []
        if weighted and self.WEIGHTED_METRIC not in scores:
            raise ValueError("tail_weight is declared but the scores carry no weighted_crps")
        selection_metric = ("decision_strike_brier"
                            if "decision_strike_brier" in dev else (weighted or ["crps"])[0])
        dev_means = dev.groupby(cells+["model", "variant"])[selection_metric].mean().unstack(["model", "variant"])
        # Equal-cell relative score uses a fixed raw horizon-empirical reference.
        baseline = c["reference_model"]
        base = dev_means[(baseline, "raw")]
        dev_rel = dev_means.div(base, axis=0).mean()
        crps_means = dev.groupby(cells+["model", "variant"])["crps"].mean().unstack(
            ["model", "variant"])
        dev_crps_rel = crps_means.div(
            crps_means[(baseline, "raw")], axis=0).mean()
        selected = {name: min(("raw", "calibrated"), key=lambda v: dev_rel[(name, v)])
                    for name in c["models"]}
        selected[baseline] = "raw"
        if selected_variants is None and c.get("frozen_variants") is not None:
            selected_variants = c["frozen_variants"]
        if selected_variants is not None:
            if set(selected_variants) != set(c["models"]) or any(v not in ("raw", "calibrated") for v in selected_variants.values()):
                raise ValueError("invalid frozen variants")
            selected = selected_variants
        picked = pd.concat([later[(later.model == name) & (later.variant == variant)]
                            for name, variant in selected.items()])
        metrics = ["crps", "tail_crps", *weighted, "lower_tail_quantile_score",
                   "upper_tail_quantile_score", "raw_return_crps", "strike_brier", "condor_loss_mse",
                   "condor_loss_bias", "below_05", "above_95", "payoff_quadrature_gap"]
        if "decision_strike_brier" in scores:
            metrics.insert(0, "decision_strike_brier")
            if "decision_bias" in scores:
                metrics.append("decision_bias")
            metrics[1:1] = [m for m in DecisionRegionScores.WING_METRICS if m in scores]
        metrics.extend(name for name in scores.columns
                       if (name.startswith("below_") or name.startswith("above_"))
                       and name not in metrics)
        metrics = [m for m in metrics if m in scores]
        records, grids, yearly_grids = [], [], []
        keys = c["identity"]
        for metric in metrics:
            mean = picked.groupby(cells+["model"])[metric].mean().unstack("model")
            ratio = mean.div(mean[baseline], axis=0)
            if metric not in ("decision_bias", "condor_loss_bias", "below_05", "above_95", "payoff_quadrature_gap"):
                for model in c["models"]:
                    r = (100*(1-ratio[model])).rename("skill").reset_index()
                    r["metric"], r["model"] = metric, model
                    n = picked[picked.model == model].dropna(subset=[metric]).groupby(cells).size().rename("n").reset_index()
                    grids.append(r.merge(n, on=cells, validate="one_to_one"))
            for model in c["models"]:
                f = picked[picked.model == model]
                total_n = len(f)
                f = f.dropna(subset=[metric])
                records.append({"model": model, "variant": selected[model], "metric": metric,
                                "n": len(f), "total_n": total_n, "excluded_n": total_n-len(f),
                                "threshold_n": (int(f[DecisionRegionScores.METRIC_COUNTS[metric]].sum())
                                                if metric in DecisionRegionScores.METRIC_COUNTS
                                                and DecisionRegionScores.METRIC_COUNTS[metric] in f
                                                else None),
                                "dates": f[c["date"]].nunique(),
                                "expiry_series": f[c["series_identity"]].drop_duplicates().shape[0],
                                "mean": float(f[metric].mean()),
                                "equal_cell_skill": (float(100*(1-ratio[model].mean()))
                    if metric in (*DecisionRegionScores.PROPER_METRICS, "crps", "tail_crps",
                                  self.WEIGHTED_METRIC, "raw_return_crps", "strike_brier",
                                  "condor_loss_mse")
                                                     and np.isfinite(ratio[model].mean()) else None)})
            if metric not in ("decision_bias", "condor_loss_bias", "below_05", "above_95",
                              "payoff_quadrature_gap"):
                annual = picked.groupby([c["group"], split, "model"])[metric].mean().unstack("model")
                annual_ratio = annual.div(annual[baseline], axis=0)
                for model in c["models"]:
                    row = (100*(1-annual_ratio[model])).rename("skill").reset_index()
                    row["metric"], row["model"] = metric, model
                    n = (picked[picked.model == model].dropna(subset=[metric])
                         .groupby([c["group"], split]).size().rename("n").reset_index())
                    yearly_grids.append(row.merge(n, on=[c["group"], split],
                                                  validate="one_to_one"))
        intervals = []
        # Same entry date carries ALL indexes/horizons together. Sum within cell;
        # paired denominators cancel in each cell's candidate/reference ratio.
        interval_metrics = ["crps", *weighted]+[m for m in DecisionRegionScores.PROPER_METRICS
                                                if m in picked]
        for interval_metric in interval_metrics:
          for reference in c["comparison_references"]:
            base_rows = picked[picked.model == reference].set_index(keys)[interval_metric].dropna()
            for model in c["models"]:
                model_rows = picked[picked.model == model].set_index(keys)
                compare = model_rows[interval_metric].dropna()
                if not compare.index.is_unique or not base_rows.index.is_unique or set(compare.index) != set(base_rows.index):
                    raise ValueError("comparison rows are not exactly paired")
                pair = pd.concat([compare.rename("candidate"), base_rows.rename("reference")], axis=1)
                for field in (c["group"], c["date"], c["horizon"]):
                    if field not in keys:
                        pair[field] = model_rows[field]
                pair = pair.reset_index()
                a = pair.pivot_table(index=c["date"], columns=cells, values="candidate", aggfunc="sum").fillna(0).to_numpy()
                b = pair.pivot_table(index=c["date"], columns=cells, values="reference", aggfunc="sum").fillna(0).to_numpy()
                for width in c["bootstrap"]["blocks"]:
                    rng = np.random.default_rng(c["bootstrap"]["seed"])
                    replicates = []
                    for _ in range(c["bootstrap"]["replicates"]):
                        start = rng.integers(0, len(a), size=int(np.ceil(len(a)/width)))
                        idx = ((start[:, None]+np.arange(width)) % len(a)).ravel()[:len(a)]
                        denom = b[idx].sum(0)
                        supported = denom > 0
                        if not supported.any():
                            raise ValueError("bootstrap cell lacks observations")
                        # A date-block resample can legitimately omit every row
                        # from a sparse exact-day cell. Recompute the statistic
                        # on represented cells, as groupby does on the sample;
                        # structural absence is not a zero-valued observation.
                        replicates.append(100*(1-np.mean(
                            a[idx].sum(0)[supported]/denom[supported])))
                    lo, hi = np.quantile(replicates, [.025, .975])
                    intervals.append({"metric": interval_metric, "model": model, "reference": reference, "block_dates": width,
                                      "n": len(pair), "dates": len(a),
                                      "lo": float(lo), "hi": float(hi),
                                      "point": float(100*(1-np.mean(a.sum(0)/b.sum(0))))})
        guard_result = None
        if c.get("promotion_guard") is not None:
            guard = c["promotion_guard"]
            candidate, reference = guard["candidate"], guard["reference"]
            local_checks = []
            for width in guard["blocks"]:
                matches = [row for row in intervals
                           if row["metric"] == guard["local_metric"]
                           and row["model"] == candidate
                           and row["reference"] == reference
                           and row["block_dates"] == width]
                if len(matches) != 1:
                    raise ValueError("promotion guard lacks unique local interval")
                row = matches[0]
                local_checks.append({"block_dates": width, "lo": row["lo"],
                                     "threshold": guard["min_lower_bound"],
                                     "passed": row["lo"] > guard["min_lower_bound"]})
            noninferiority = []
            for metric, margin in guard["noninferiority_pct"].items():
                mean = picked.groupby(cells+["model"])[metric].mean().unstack("model")
                skill = float(100*(1-(mean[candidate]/mean[reference]).mean()))
                noninferiority.append({"metric": metric, "skill": skill,
                                       "minimum": -float(margin),
                                       "passed": skill >= -float(margin)})
            coverage = []
            for metric, target in guard["coverage_targets"].items():
                mean = picked.groupby(cells+["model"])[metric].mean().unstack("model")
                candidate_deviation = float((mean[candidate]-target).abs().mean())
                reference_deviation = float((mean[reference]-target).abs().mean())
                increase = candidate_deviation-reference_deviation
                coverage.append({"metric": metric,
                                 "candidate_abs_deviation": candidate_deviation,
                                 "reference_abs_deviation": reference_deviation,
                                 "increase": increase,
                                 "maximum": guard["max_coverage_deviation_increase"],
                                 "passed": increase <= guard["max_coverage_deviation_increase"]})
            passed = all(row["passed"] for row in
                         [*local_checks, *noninferiority, *coverage])
            guard_result = {"candidate": candidate, "reference": reference,
                            "authority": guard["authority"], "passed": passed,
                            "local_intervals": local_checks,
                            "noninferiority": noninferiority,
                            "coverage": coverage}
        decision_acceptance = {}
        if c.get("decision_acceptance"):
            rule = c["decision_acceptance"]
            means = picked.groupby(cells+["model"]).decision_bias.mean().unstack("model")
            for model in c["models"]:
                if model == baseline:
                    continue
                local = [row for row in intervals if row["metric"] == "decision_strike_brier"
                         and row["model"] == model and row["reference"] == baseline
                         and row["block_dates"] in rule["blocks"]]
                if len(local) != len(rule["blocks"]) or means[[model, baseline]].isna().any().any():
                    raise ValueError("incomplete decision acceptance evidence")
                increase = float(means[model].abs().mean()-means[baseline].abs().mean())
                decision_acceptance[model] = {
                    "passed": bool(all(row["lo"] > rule["min_lower_bound"] for row in local)
                                   and increase <= rule["max_bias_increase"]),
                    "bias_abs_increase": increase, "intervals": local,
                    "authority": "descriptive_only", "rule": rule}
        summary = {"decision_acceptance": decision_acceptance,
                   "selected_variants_from_development": selected,
                   "selection_metric": selection_metric,
                   "promotion_status": ("descriptive_only_no_promotion" if guard_result is None
                                        else ("descriptive_guard_pass_no_promotion"
                                              if guard_result["passed"] else
                                              "descriptive_guard_failed_no_promotion")),
                   "promotion_reason": ("global and tail noninferiority are reported but not a preregistered gate"
                                        if guard_result is None else
                                        "historical inspected data have descriptive authority only"),
                   "promotion_guard": guard_result,
                   "decision_eligible_rows_by_model": (
                       picked.dropna(subset=["decision_strike_brier"])
                       .groupby("model").size().to_dict()
                       if "decision_strike_brier" in picked else {}),
                   "development_relative_primary": {f"{k[0]}:{k[1]}": float(v) for k, v in dev_rel.items()},
                   "development_relative_crps": {f"{k[0]}:{k[1]}": float(v)
                                                 for k, v in dev_crps_rel.items()},
                   "metrics": records, "paired_block_intervals": intervals,
                   "limits": "Pointwise research intervals, not multiplicity-adjusted selection guarantees; historical evaluation already inspected."}
        (output/"comparison.json").write_text(json.dumps(summary, indent=2, allow_nan=False))
        pd.concat(grids, ignore_index=True).to_csv(output/"skill_by_exact_day.csv", index=False)
        pd.concat(yearly_grids, ignore_index=True).to_csv(
            output/f"skill_by_index_{split}.csv", index=False)
        picked.groupby([c["group"], "model"])[metrics].mean().to_csv(output/"metrics_by_index.csv")
        later.groupby(["model", "variant"])[metrics].mean().to_csv(output/"raw_vs_calibrated.csv")
        return summary

    @staticmethod
    def split(frame, year, date_field, end_field):
        """Carve disjoint bands and purge unsettled labels at BOTH boundaries.

        Parameters
        ----------
        frame : DataFrame
            ISO date fields; end is when the outcome is known.
        year : int
            Evaluation year; preceding calendar year is calibration.
        date_field, end_field : str
            Entry and outcome-availability columns.

        Returns
        -------
        tuple of DataFrame
            Training, calibration, evaluation rows.
        """
        _validate_temporal_frame(frame, date_field, end_field)
        return ChronologicalCDFStudy._split_validated(frame, year, date_field, end_field)

    @staticmethod
    def _split_validated(frame, year, date_field, end_field):
        """Split a frame whose temporal columns were already validated."""
        c, v, stop = f"{year-1}-01-01", f"{year}-01-01", f"{year+1}-01-01"
        date, end = frame[date_field], frame[end_field]
        return (frame[(date < c) & (end < c)],
                frame[(date >= c) & (date < v) & (end < v)],
                frame[(date >= v) & (date < stop)])

    @staticmethod
    def scores(curve, y, samples, intervals, points, tail_probabilities=None):
        """Score a curve with midpoint-quantile CRPS and tail CDF quadrature.

        Parameters
        ----------
        curve : curve
            Rowwise distribution forecasts.
        y : ndarray
            Standardized outcomes.
        samples, points : int
            Quantile and per-interval integration resolution.
        intervals : list
            Predeclared standardized tail ranges, common to every model.

        Returns
        -------
        tuple
            Metric arrays and quantile draws; draw count is not an observation count.
        """
        import numpy as np

        p = (np.arange(samples)+.5)/samples
        q = curve.quantile(p)
        crps = np.mean(abs(q-y[:, None]), axis=1) - q @ (2*np.arange(samples)-samples+1)/(samples*samples)
        tail = np.zeros(len(y))
        for a, b in intervals:
            grid = a+(np.arange(points)+.5)*(b-a)/points
            error = curve.cdf(grid)-(y[:, None] <= grid)
            tail += np.mean(error**2, axis=1)*(b-a)
        residual = y[:, None]-q
        pinball = (p[None, :]-(residual < 0))*residual
        lower = p <= .1
        upper = p >= .9
        pit = curve.cdf(y[:, None])[:, 0]
        result = {"crps": crps, "tail_crps": tail, "pit": pit,
                  "lower_tail_quantile_score": 2*np.mean(pinball[:, lower], axis=1),
                  "upper_tail_quantile_score": 2*np.mean(pinball[:, upper], axis=1)}
        levels = [.05, .95] if tail_probabilities is None else tail_probabilities
        names = {.01: "01", .025: "025", .05: "05", .1: "10",
                 .9: "90", .95: "95", .975: "975", .99: "99"}
        if (not isinstance(levels, (list, tuple)) or not levels
                or any(level not in names for level in levels)):
            raise ValueError("unsupported tail probability")
        for level in levels:
            prefix = "below" if level < .5 else "above"
            result[f"{prefix}_{names[level]}"] = ((pit < level) if level < .5
                                                   else (pit > level)).astype(float)
        return result, q

    def run(self, frame, diagnostic=None, label=None):
        """Fit paired splits (years or fold-table folds); retain scores, counts, curves.

        Groups are fitted one after another in this process or, when the environment
        variable :attr:`GROUP_WORKERS_ENV` names a width above 1, in that many spawned
        processes (ADR-0236 amendment 3), each fitting one group's splits and models.
        Outputs are gathered in group order, so every file equals the one-process run's
        on the same device and thread count (``counts.json``'s timings aside). Each group's completion prints one
        ``[ticker-done]`` line (point skill on its own rows; the summary is canonical).

        Parameters
        ----------
        frame : DataFrame
            Complete labels, causal features and metadata.
        diagnostic : callable or None
            Optional domain diagnostic(frame, curve, draws) returning row metrics;
            pickled to the group workers when there are any.
        label : str or None
            Names the run on the progress lines; None uses the output directory's name.

        Returns
        -------
        DataFrame
            All paired scores, also persisted in the declared new output directory.

        Raises
        ------
        ValueError
            For missing/empty bands or invalid labels/reference scales; with a fold
            table, a row dated or settling on or after ``holdout_start``; a malformed
            :attr:`GROUP_WORKERS_ENV`; a width above 1 with a pooled model (a pooled
            fit spans every group), refused before any output is written; an
            evaluated group's empty calibration band that a model reads, refused
            before any fit. A group's exception is re-raised as the group raised it,
            with a note naming the group (every group in flight, for a worker that
            died).
        FileExistsError
            If the output directory exists; no research evidence is overwritten.
        """
        import numpy as np
        import pandas as pd

        c = self.config
        workers = declared_width(None, self.GROUP_WORKERS_ENV)
        pooled = sorted(name for name, spec in c["models"].items() if self._pooled(spec))
        if workers > 1 and pooled:
            raise ValueError(f"{self.GROUP_WORKERS_ENV}={workers} fits each group in its own "
                             f"process, but {pooled} fit once over every group: run them with "
                             "one worker")
        _validate_temporal_frame(frame, c["date"], c["end"])
        self.plan.lock(frame)
        output = Path(c["output"])
        output.mkdir(parents=True, exist_ok=False)
        from dskit.pipeline.base import config_hash
        (output/"protocol.json").write_text(json.dumps({**c, "config_sha256": config_hash(self, exclude=())}, indent=2))
        frame.to_parquet(output/"input_panel.parquet", index=False)
        from importlib.metadata import version
        distributions = ["numpy", "pandas", "scipy", "scikit-learn", "torch", "lightgbm"]
        classes = {spec["class"].rsplit(":", 1)[-1] for spec in c["models"].values()}
        if "QuantileForestCDF" in classes:
            distributions.append("quantile-forest")
        if "NGBoostCDF" in classes:
            distributions.append("ngboost")
        if "CatBoostQuantileCDF" in classes:
            distributions.append("catboost")
        if "SplineFlowCDF" in classes:
            distributions.append("nflows")
        versions = {name: version(name) for name in distributions}
        import torch
        versions["cuda"] = torch.version.cuda
        versions["deterministic_algorithms"] = torch.are_deterministic_algorithms_enabled()
        versions["cudnn_deterministic"] = torch.backends.cudnn.deterministic
        (output/"versions.json").write_text(json.dumps(versions, indent=2))
        if ((frame[c["reference"]] <= 0).any()
                or not np.isfinite(frame[[c["target"], c["reference"]]]).all().all()
                or (frame[c["end"]] <= frame[c["date"]]).any()):
            raise ValueError("invalid target, reference or nonfuture outcome date")
        if frame[c["identity"]].isna().any().any() or frame.duplicated(c["identity"]).any():
            raise ValueError("missing or duplicate forecast identity")
        calendar = self.plan.calendar(frame)
        admitted = self._admission(frame, calendar)
        shared = _GroupRun(calendar, admitted,
                           {split: self.plan.evaluated(n) for split, n in admitted.items()},
                           diagnostic, frame if pooled else None)
        self._refuse_unread_calibration(shared)
        results, counts, equivalence = [], [], {}
        for parts, group_counts, records in self._group_outputs(
                frame, shared, workers, label or output.name):
            results.extend(parts)
            counts.extend(group_counts)
            self._merge_equivalence(equivalence, records)
        # Written once: rewriting both after every group made a run quadratic in its
        # groups x splits (ADR-0236 amendment 2); a stage that dies is rerun whole anyway.
        scores = pd.concat(results, ignore_index=True)
        scores.to_parquet(output/"scores.parquet", index=False)
        (output/"counts.json").write_text(json.dumps(counts, indent=2, default=int))
        loss_rows = self._loss_rows(counts, self.plan.column)
        if loss_rows:
            pd.DataFrame(loss_rows).to_csv(output/self.FOLD_LOSSES_FILE, index=False)
        evidence = [{self.plan.column: split, "population": population, "label": label,
                     "digest": record["digest"],
                     "members": sorted(set(record["members"])),
                     "status": ("verified" if len(set(record["members"])) >= 2 else "unverified")}
                    for (split, population, label), record in sorted(equivalence.items())]
        (output/"equivalence.json").write_text(json.dumps(evidence, indent=2))
        return scores

    def _refuse_unread_calibration(self, shared):
        """Refuse, before any fit, an evaluated group whose empty calibration band a model reads.

        An admitted group with no calibration row is scored, unless ``min_task_cal_rows``
        makes it wait; a model that reads that band (see :meth:`_reads_group_calibration`)
        cannot fit there, so the run stops here rather than hours into the fits.
        """
        if not self.plan.admits:
            return   # every band of every split must hold rows: _fit_group refuses
        readers = [n for n, s in self.config["models"].items() if self._reads_group_calibration(s)]
        empty = sorted((group, split) for split, n in shared.admitted.items()
                       for group in n.index[n["calibration"] == 0]
                       if group in shared.evaluated[split])
        if readers and empty:
            group, split = empty[0]
            raise ValueError(f"empty calibration band: {group} {split}, which {readers} read "
                             f"({len(empty)} group-split(s) in all; min_task_cal_rows makes "
                             "them wait)")

    def _group_outputs(self, frame, shared, workers, label):
        """Yield each fitted group's ``_fit_group`` output in group order, printing progress.

        At most ``2 * workers - 1`` groups are submitted and unfinished at once: one in
        process, so a failure surfaces before the next group is fitted, and a window
        beyond the width in a pool, so a worker never waits for the parent. A group no
        split scores is skipped (it has nothing to fit) unless the study keeps the
        every-band rule, whose refusal it must still raise.
        """
        import concurrent.futures as futures
        import itertools

        c = self.config
        scored = set().union(*shared.evaluated.values())
        names = {g for g in frame[c["group"]].unique() if g in scored or not self.plan.admits}
        pending = enumerate((g, rows) for g, rows in frame.groupby(c["group"]) if g in names)
        pool = self._group_pool(workers)
        running, ready, emitted, done = {}, {}, 0, 0
        try:
            while True:
                for index, (group, rows) in itertools.islice(pending, 2*workers-1-len(running)):
                    running[pool.submit(self._fit_group, group, rows, shared)] = index, group
                if not running:
                    return
                finished, _ = futures.wait(running, return_when=futures.FIRST_COMPLETED)
                for future in sorted(finished, key=lambda f: running[f][0]):
                    index, group = running.pop(future)
                    ready[index] = self._group_result(future, group, running)
                    done += 1
                    print(self._progress(label, group, ready[index][0], done, len(names)),
                          flush=True)
                while emitted in ready:
                    yield ready.pop(emitted)
                    emitted += 1
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    def _group_pool(self, workers):
        """Return the executor groups are fitted in: this process, or a spawn pool.

        Spawn, never fork: CUDA and OpenMP do not survive a fork. A worker takes this
        process's torch intra-op thread count, so its fits equal this process's.
        """
        import concurrent.futures as futures
        import multiprocessing

        import torch

        if workers == 1:
            return _InlineExecutor()
        return futures.ProcessPoolExecutor(
            workers, mp_context=multiprocessing.get_context("spawn"),
            initializer=self._init_group_worker, initargs=(torch.get_num_threads(),))

    @staticmethod
    def _group_result(future, group, running):
        """Return a finished group's output, or re-raise its error noting the group.

        A worker that died (killed, out of memory) breaks every unfinished future, so its
        note names every group then submitted and unfinished rather than guessing one.
        """
        import concurrent.futures as futures

        try:
            return future.result()
        except futures.process.BrokenProcessPool as err:
            others = sorted(str(g) for _, g in running.values())
            err.add_note(f"a group worker died; groups then unfinished: {[str(group), *others]}")
            raise
        except Exception as err:
            err.add_note(f"raised while fitting group {group!r}")
            raise

    @staticmethod
    def _init_group_worker(threads):
        """Give a group worker the parent's torch intra-op threads (equal results)."""
        import torch
        torch.set_num_threads(threads)

    def _progress(self, label, group, parts, done, total):
        """Return a finished group's live line: point skill per model on its own rows."""
        import pandas as pd
        c, reference = self.config, self.config["reference_model"]
        metric = self.WEIGHTED_METRIC if "tail_weight" in c else "crps"
        raw = pd.concat(parts)   # a fitted group scores every model in some split
        raw = raw[raw.variant == "raw"]
        means = raw.groupby("model")[metric].mean()
        skills = [f"{name}={100*(1-means[name]/means[reference]):.2f}"
                  for name in c["models"] if name != reference]
        n = int((raw.model == reference).sum())
        return " ".join(["[ticker-done]", label, str(group), f"n={n}", *skills,
                         f"[{done}/{total}]"])

    @staticmethod
    def _merge_equivalence(held, records):
        """Add equivalence records to ``held``, refusing a digest its peers disagree with."""
        for key, record in records.items():
            entry = held.setdefault(key, {"digest": record["digest"], "members": []})
            if entry["digest"] != record["digest"]:
                raise ValueError("equivalence state mismatch")
            entry["members"].extend(record["members"])

    def _fit_group(self, group, group_frame, shared):
        """Fit and score one group's splits and models.

        Parameters
        ----------
        group : object
            The group's key.
        group_frame : DataFrame
            Every row of the group.
        shared : _GroupRun
            The run's calendar, admission and diagnostic and, for a pooled model, the
            whole frame and the fits every group reuses.

        Returns
        -------
        tuple
            ``(parts, counts, equivalence)``: the group's score frames and ``counts.json``
            entries in split then model order, and its equivalence records keyed by
            ``(split, population, label)``.

        Raises
        ------
        ValueError
            As :meth:`run`, for this group.
        """
        import numpy as np
        from sklearn.impute import SimpleImputer

        c, output, calendar = self.config, Path(self.config["output"]), shared.calendar
        parts, counts, equivalence = [], [], {}
        for split in self.plan.ids():
            evaluated = group in shared.evaluated[split]
            if not (evaluated or self.plan.admits):
                raise ValueError(f"empty band: {group} {split}")
            if not evaluated:
                continue  # waiting, or nothing to score: in the admission ledger
            fit, cal, val = self.plan.bands(group_frame, split, calendar)
            if cal.empty and not self.plan.admits:
                raise ValueError(f"empty band: {group} {split}")
            if c.get("wing_metrics"):
                # Refuse malformed wing intervals before any model is fitted.
                for band in (fit, cal, val):
                    if len(band):
                        DecisionRegionScores(
                            self._decision_context_rows(band)).segment_arrays()
            count = {"group": group, self.plan.column: split}
            for name, band in [("fit", fit), ("cal", cal), ("val", val)]:
                count[name] = {"n": len(band), "dates": band[c["date"]].nunique(),
                               "ends": band[c["end"]].nunique(),
                               "expiry_series": band[c["series_identity"]].drop_duplicates().shape[0],
                               "first": band[c["date"]].min() if len(band) else None,
                               "last": band[c["date"]].max() if len(band) else None,
                               "latest_label": band[c["end"]].max() if len(band) else None}
            yc, yv = [(b[c["target"]]/b[c["reference"]]).to_numpy() for b in (cal, val)]
            model_items = sorted(c["models"].items(),
                                 key=lambda item: item[0] != c["reference_model"])
            for name, spec in model_items:
                start = time.monotonic()
                key = (split, name, json.dumps(spec, sort_keys=True))
                pooled = self._pooled(spec)
                new_fit = not (pooled and key in shared.pooled_cache)
                if new_fit:
                    if pooled:
                        model_fit, model_cal, _ = self.plan.bands(shared.frame, split, calendar)
                        # A waiting group sits the split out: a head fitted on a few
                        # rows is never scored (and LightGBM refuses a task under 3).
                        waiting = self.plan.waiting(shared.admitted[split])
                        model_fit = model_fit[~model_fit[c["group"]].isin(waiting)]
                        model_cal = model_cal[~model_cal[c["group"]].isin(waiting)]
                    else:
                        model_fit, model_cal = fit, cal
                    model = self._estimator(spec)(**spec["params"])
                    if pooled:
                        print(f"fit {name} {self.plan.column} {split} on {len(model_fit)} "
                              "pooled rows", flush=True)
                    for band in (model_fit, model_cal, val):
                        model._validate_x(band[c["features"]].to_numpy())
                    imputer = SimpleImputer(strategy="median", keep_empty_features=True)
                    x = imputer.fit_transform(model_fit[c["features"]])
                    if hasattr(model, "fit_decision_context"):
                        model.fit_decision_context(
                            self._decision_context_rows(model_fit),
                            self._decision_context_rows(model_cal))
                    model.fit(x, (model_fit[c["target"]]/model_fit[c["reference"]]).to_numpy(),
                              self._transform(imputer, model_cal, c["features"]),
                              (model_cal[c["target"]]/model_cal[c["reference"]]).to_numpy())
                    if hasattr(model, "fit_context"):
                        model.fit_context(model_cal, date_field=c["date"], end_field=c["end"])
                    label = spec.get("equivalence")
                    if label:
                        if not hasattr(model, "_equivalence_state"):
                            raise ValueError("equivalence model does not expose fitted state")
                        population = "pooled" if pooled else str(group)
                        self._merge_equivalence(equivalence, {(int(split), population, label): {
                            "digest": model._equivalence_state(), "members": [name]}})
                    fit_count = {"n": len(model_fit), "dates": model_fit[c["date"]].nunique(),
                                 "groups": model_fit.groupby(c["group"]).size().to_dict(),
                                 "latest_label": model_fit[c["end"]].max()}
                    # A pooled fit band is most of the panel: never hold it (or its
                    # imputed copy) through the per-group scoring that follows.
                    del model_fit, model_cal, x
                    if pooled:
                        shared.pooled_cache[key] = model, imputer, fit_count
                else:
                    model, imputer, fit_count = shared.pooled_cache[key]
                for band in (cal, val):
                    model._validate_x(band[c["features"]].to_numpy())
                xc, xv = [self._transform(imputer, b, c["features"]) for b in (cal, val)]
                # A pooled fit's per-group row map goes on the entry that fitted it only:
                # repeated on every group, counts.json grew with groups squared.
                count[name+"_fit"] = {**{k: v for k, v in fit_count.items()
                                         if new_fit or k != "groups"}, "new_fit": new_fit}
                if hasattr(model, "curve_decision_context"):
                    raw = model.curve_decision_context(
                        xv, self._decision_context_rows(val))
                else:
                    raw = (model.curve_context(
                    xv, val[c["date"]].to_numpy(), val[c["end"]].to_numpy(), yv)
                    if hasattr(model, "curve_context") else model.curve(xv))
                variants = {"raw": raw}
                if spec["calibrate"]:
                    calibration_curve = (model.curve_decision_context(
                        xc, self._decision_context_rows(cal))
                        if hasattr(model, "curve_decision_context")
                        else model.curve(xc))
                    pit = calibration_curve.cdf(yc[:, None])[:, 0]
                    variants["calibrated"] = CalibratedCurve(raw, pit, c["calibration_knots"])
                else:
                    variants["calibrated"] = raw
                for variant, curve in variants.items():
                    scored, draws = self.scores(
                        curve, yv, c["samples"], c["tail_intervals"], c["tail_points"],
                        c.get("tail_probabilities"))
                    columns = list(dict.fromkeys([*c["identity"], *c["series_identity"],
                                                  c["group"], c["date"], c["end"], c["horizon"]]))
                    part = val[columns].copy()
                    part[self.plan.column], part["model"], part["variant"] = split, name, variant
                    for metric, values in scored.items():
                        part[metric] = values
                    if "tail_weight" in c:
                        part[self.WEIGHTED_METRIC] = (
                            scored["crps"] + c["tail_weight"]*scored["tail_crps"])
                    part["raw_return_crps"] = part.crps.to_numpy()*val[c["reference"]].to_numpy()
                    if shared.diagnostic:
                        for metric, values in shared.diagnostic(val, curve, draws).items():
                            part[metric] = values
                    if c.get("decision_context"):
                        scorer = DecisionRegionScores(self._decision_context_rows(val))
                        for metric, values in scorer.score(curve, yv).items():
                            part[metric] = values
                        if c.get("wing_metrics"):
                            for metric, values in scorer.wing_score(curve, yv).items():
                                part[metric] = values
                    parts.append(part)
                    # Retain both exact grids/maps/mixtures and quadrature draws.
                    # This is numerical research evidence, not a serving artifact.
                    if split == max(self.plan.ids()):
                        np.savez_compressed(output/f"{group}-{name}-{variant}-curves.npz",
                                            draws=draws.astype("float32"),
                                            reference=val[c["reference"]].to_numpy(),
                                            identities=val[c["identity"]].astype(str).to_numpy(dtype=str),
                                            row_index=val.index.to_numpy(), **curve._arrays())
                count[name+"_seconds"] = time.monotonic()-start
                if hasattr(model, "_research_state"):
                    count[name+"_research_state"] = model._research_state()
                if name == c["reference_model"]:
                    reference_model, reference_imputer = model, imputer
                if isinstance(model, _CompositeLossCDF):
                    count[name+"_losses"] = self._loss_telemetry(
                        model, imputer, reference_model, reference_imputer, fit, cal, val)
                elif isinstance(model, MixtureMLPCDF):
                    count[name+"_training_nll_by_seed"] = [loss[-1] for loss in model.losses]
                print(group, split, name, round(count[name+"_seconds"], 2), flush=True)
            counts.append(count)
        return parts, counts, equivalence


class _InlineExecutor:
    """Run each submitted call at once, in this process: one group worker, today's loop.

    Its futures are already done when returned, so the group loop treats one worker
    exactly as it treats a process pool, and a pooled model keeps its shared cache.
    """

    @staticmethod
    def submit(fn, *args):
        """Return a done future holding ``fn(*args)``'s result or exception."""
        import concurrent.futures as futures

        future = futures.Future()
        try:
            future.set_result(fn(*args))
        except Exception as err:
            future.set_exception(err)
        return future

    @staticmethod
    def shutdown(wait=True, cancel_futures=False):
        """Do nothing: no process was started."""


class _GroupRun:
    """What every group of one ``ChronologicalCDFStudy.run`` shares, pickled to group workers.

    ``frame`` and ``pooled_cache`` serve pooled models only, which never run in a worker,
    so a worker's copy holds no panel: it is handed one group's rows per task.
    """

    def __init__(self, calendar, admitted, evaluated, diagnostic, frame):
        self.calendar, self.admitted, self.evaluated = calendar, admitted, evaluated
        self.diagnostic, self.frame, self.pooled_cache = diagnostic, frame, {}


class CDFHyperparameterStudy:
    """Bounded JSON inventory, development selection and frozen CDF evaluation.

    Parameters
    ----------
    config : dict
        A study plus experiment (axes, candidate specs, partitions, task mapping,
        exact cell sets, cutoff, resolutions and seeds). Data/diagnostic metadata
        can also be included; all are part of the canonical experiment identity.

    Examples
    --------
    Run one declared partition; every fit delegates to ChronologicalCDFStudy::

        study = CDFHyperparameterStudy(config)
        study.run(panel, stage="search", partition="separate", provenance=sources)
    """

    _KEYS = {"output", "development_years", "label_cutoff", "final_seeds", "screen_seed",
             "max_candidates", "candidates", "candidate_labels", "axes", "task_features",
             "resolutions", "expected_cells", "search_partitions", "evaluation_partitions"}
    _COMMON_KEYS = {"output", "development_years", "label_cutoff", "max_candidates",
                    "candidates", "task_features", "resolutions", "expected_cells",
                    "search_partitions", "evaluation_partitions"}
    #: The year-grammar keys a fold table derives (ADR-0223), refused beside one.
    _YEAR_KEYS = {"development_years", "label_cutoff", "evaluation_partitions"}

    def __init__(self, config):
        import copy
        import itertools
        from dskit.pipeline.kinds_search import CandidateInventory

        self.config = copy.deepcopy(config)
        if set(config)-{"study", "experiment", "data", "diagnostic", "notes"}:
            raise ValueError("unknown HPO document keys")
        self.base, self.experiment = self.config["study"], self.config["experiment"]
        c, e = self.base, self.experiment
        self.plan = ChronologicalCDFStudy(c).plan
        folds = "fold_table" in c
        if folds and self._YEAR_KEYS & set(e):
            raise ValueError(f"{sorted(self._YEAR_KEYS & set(e))} are derived from the fold table")
        self.grouped = "candidate_groups" in e
        required = ((self._COMMON_KEYS - (self._YEAR_KEYS if folds else set()))
                    | ({"candidate_groups"} if self.grouped else
                       {"final_seeds", "screen_seed", "candidate_labels", "axes"}))
        if set(e)-required-{"notes", "public_probes", "selection_guard", "selection_metric"} or required-set(e):
            raise ValueError("unknown or missing experiment keys")
        metric = e.get("selection_metric", "crps")
        proper = DecisionRegionScores.PROPER_METRICS
        weighted = ChronologicalCDFStudy.WEIGHTED_METRIC
        # A declared tail_weight IS the study's weighted metric: plain crps would
        # select on one score and report variants on another.
        if (metric not in ("crps", weighted, *proper)
                or (metric == weighted) != (metric not in proper and "tail_weight" in c)
                or (metric in proper and not c.get("decision_context"))
                or (metric in DecisionRegionScores.WING_METRICS and not c.get("wing_metrics"))):
            raise ValueError("invalid primary selection metric")
        guard = e.get("selection_guard")
        if metric in proper and guard is not None:
            guarded = [*guard.get("metrics", []), *guard.get("cell_improvement_metrics", []),
                       *guard.get("cell_noninferiority_metrics", [])]
            if any(name not in DecisionRegionScores.METRIC_COUNTS for name in guarded):
                raise ValueError("decision selection guards must apply at decision regions")

        if guard is not None:
            import math
            guard_keys = {"reference", "variant", "metrics", "target", "tolerance"}
            optional_guard_keys = {"cell_improvement_metrics", "cell_noninferiority_metrics"}
            metric_lists = ([guard.get(name, []) for name in optional_guard_keys]
                            if isinstance(guard, dict) else [None])
            if (not isinstance(guard, dict) or not guard_keys.issubset(guard)
                    or set(guard)-guard_keys-optional_guard_keys
                    or guard["reference"] not in c["models"]
                    or guard["variant"] not in ("raw", "calibrated")
                    or not isinstance(guard["metrics"], list) or not guard["metrics"]
                    or len(set(guard["metrics"])) != len(guard["metrics"])
                    or any(not isinstance(metric, str) or not metric for metric in guard["metrics"])
                    or any(not isinstance(values, list)
                           or len(set(values)) != len(values)
                           or any(not isinstance(metric, str) or not metric for metric in values)
                           for values in metric_lists)
                    or isinstance(guard["target"], bool) or not math.isfinite(guard["target"])
                    or isinstance(guard["tolerance"], bool)
                    or not math.isfinite(guard["tolerance"]) or guard["tolerance"] < 0):
                raise ValueError("invalid development selection guard")
        probes = e.get("public_probes", [])
        probe_keys = {"name", "checkpoint", "training_cutoff", "status", "reason"}
        if (not isinstance(probes, list) or len({p.get("name") for p in probes}) != len(probes)
                or any(set(p) != probe_keys or p["status"] != "descriptive_only"
                       or p["training_cutoff"] is not None or not p["reason"]
                       for p in probes)):
            raise ValueError("invalid public probe inventory")
        self.inventory = CandidateInventory({"candidate": list(e["candidates"])}, max_candidates=e["max_candidates"])
        parts = e["search_partitions"]
        if self.grouped:
            groups = e["candidate_groups"]
            flat = [name for names in groups.values() for name in names]
            if (set(parts) != set(groups) or parts != groups
                    or any(not isinstance(names, list) or not names for names in groups.values())
                    or len(flat) != len(set(flat)) or set(flat) != set(e["candidates"])):
                raise ValueError("candidate groups must exactly partition inventory")
        else:
            axes = e["axes"]
            if set(axes) != {"sharing", "family", "bundle"}:
                raise ValueError("candidate axes must declare sharing, family, bundle")
            expected = set(itertools.product(axes["sharing"], axes["family"], axes["bundle"]))
            labels = e["candidate_labels"]
            if set(labels) != set(e["candidates"]) or any(set(v) != set(axes) for v in labels.values()):
                raise ValueError("candidate label identity mismatch")
            actual = [(v["sharing"], v["family"], v["bundle"]) for v in labels.values()]
            if set(actual) != expected or len(actual) != len(expected):
                raise ValueError("candidate inventory is not the declared Cartesian product")
            if set(parts) != set(axes["sharing"]):
                raise ValueError("search partitions must match sharing groups")
            for sharing, names in parts.items():
                if len(names) != len(set(names)) or set(names) != {n for n, v in labels.items() if v["sharing"] == sharing}:
                    raise ValueError("search partition candidate mismatch")
        if set(c["models"]) & set(e["candidates"]):
            raise ValueError("control and candidate names overlap")
        if (not self.grouped and (not e["final_seeds"] or len(set(e["final_seeds"])) != len(e["final_seeds"])
                or any(type(s) is not int for s in [e["screen_seed"], *e["final_seeds"]]))):
            raise ValueError("invalid frozen seeds")
        mapping = e["task_features"]
        if not mapping or len(set(mapping.values())) != len(mapping) or not set(mapping.values()).issubset(c["features"]):
            raise ValueError("invalid task feature mapping")
        head_positions = [c["features"].index(v) for v in mapping.values()]
        for name, spec in e["candidates"].items():
            if not self.grouped:
                label, p = labels[name], spec["params"]
                cls = {"normal": "MixtureMLPCDF", "student": "StudentMixtureMLPCDF"}.get(label["family"])
                if (cls is None or spec["class"] != f"dskit.pipeline.libs.predictive_cdf:{cls}"
                        or label["sharing"] not in ("separate", "pooled", "heads")
                        or ChronologicalCDFStudy._pooled(spec) != (label["sharing"] != "separate")
                        or p.get("head_features", []) != (head_positions if label["sharing"] == "heads" else [])
                        or p.get("seeds") != [e["screen_seed"]]):
                    raise ValueError("candidate labels, class, heads or seed disagree")
            cls = spec["class"].rsplit(":", 1)[-1]
            ChronologicalCDFStudy({**c, "models": {name: spec}})
            ChronologicalCDFStudy._estimator(spec)(**spec["params"])
        if self.grouped:
            inventory_specs = {**c["models"], **e["candidates"]}
            labels = {}
            for name, spec in inventory_specs.items():
                if spec.get("equivalence"):
                    labels.setdefault(spec["equivalence"], []).append(
                        (name, ChronologicalCDFStudy._pooled(spec)))
            if any(len(members) < 2 or len({pooled for _, pooled in members}) != 1
                   for members in labels.values()):
                raise ValueError("equivalence group needs pooled-compatible peers")
        r = e["resolutions"]
        if (set(r) != {"screen_samples", "final_samples", "tail_points", "integration_points", "audit_samples", "audit_rows"}
                or any(type(r[k]) is not int or r[k] < 1 for k in r if k != "audit_samples")
                or r["final_samples"] != c["samples"] or r["tail_points"] != c["tail_points"]
                or not {r["screen_samples"], r["final_samples"]}.issubset(r["audit_samples"])
                or any(type(n) is not int or n < 1 for n in r["audit_samples"])
                or ("diagnostic" in config and r["integration_points"] != config["diagnostic"]["integration_points"])):
            raise ValueError("invalid or mixed scoring resolution")
        if folds:
            plan = self.plan
            if not plan.warmup_ids or sorted(c["fold_table"]["roles"]) != sorted(plan.ROLES):
                raise ValueError("selection needs warmup folds and a fold_table naming both roles")
            self.development, self.later, self.cutoff = (
                plan.warmup_ids, plan.scored_ids, plan.scored_start)
            self.partitions = {"development": self.development, "later": self.later}
        else:
            dev = e["development_years"]
            years = [y for values in e["evaluation_partitions"].values() for y in values]
            if (not dev or len(set(dev)) != len(dev) or any(type(y) is not int for y in years+dev)
                    or max(dev) != c["development_end"] or e["label_cutoff"] != f"{max(dev)+1}-01-01"
                    or e["evaluation_partitions"].get("development") != dev
                    or len(years) != len(set(years)) or set(years) != set(c["years"])):
                raise ValueError("development cutoff or evaluation year partition mismatch")
            self.development, self.cutoff = dev, e["label_cutoff"]
            self.later = [y for y in c["years"] if y > c["development_end"]]
            self.partitions = e["evaluation_partitions"]
        if set(e["expected_cells"]) != {"development", "evaluation"}:
            raise ValueError("expected cells must declare development and evaluation")
        self.output = Path(e["output"])

    def to_obj(self):
        """Return the full JSON experiment for the canonical identity owner."""
        return self.config

    def _dependency_versions(self):
        """Return versions of optional libraries selected by configured classes."""
        from importlib.metadata import version
        classes = {spec["class"].rsplit(":", 1)[-1]
                   for spec in [*self.base["models"].values(), *self.experiment["candidates"].values()]}
        names = []
        if "QuantileForestCDF" in classes:
            names.append("quantile-forest")
        if "NGBoostCDF" in classes:
            names.append("ngboost")
        if "CatBoostQuantileCDF" in classes:
            names.append("catboost")
        if "SplineFlowCDF" in classes:
            names.append("nflows")
        if "BoostedTorchCDF" in classes:
            names.append("lightgbm")
        return {name: version(name) for name in sorted(names)}

    @staticmethod
    def _file_hash(path):
        with Path(path).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def _frame_hash(self, frame, keys):
        import pandas as pd
        f = frame.sort_values(keys).reindex(sorted(frame.columns), axis=1)
        schema = value_hash({k: str(v) for k, v in f.dtypes.items()})
        field = self.base.get("decision_context")
        if field and field in f:
            f = f.copy()
            f[field] = f[field].map(lambda value: json.dumps(value, sort_keys=True, allow_nan=False))

        return hashlib.sha256(schema.encode()+pd.util.hash_pandas_object(f, index=False).values.tobytes()).hexdigest()

    @staticmethod
    def _write(path, value):
        from dskit.pipeline.node import atomic_write
        atomic_write(str(path), json.dumps(value, indent=2, allow_nan=False).encode())

    def _complete(self, path, identity, stage, partition, **extra):
        import resource
        files = {str(p.relative_to(path)): self._file_hash(p) for p in sorted(path.rglob("*")) if p.is_file()}
        self._write(path/"complete.json", {"identity": identity, "stage": stage, "partition": partition,
                                           "files": files,
                                           "resource": {
                                               "peak_rss_kib": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
                                               "stage_wall_seconds": time.monotonic()-self._stage_started,
                                           }, **extra})

    def _load(self, path, identity, stage, partition):
        record = json.loads((path/"complete.json").read_text())
        if record["identity"] != identity or record["stage"] != stage or record["partition"] != partition:
            raise ValueError("artifact identity/provenance mismatch")
        actual_files = {str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p != path/"complete.json"}
        if actual_files != set(record["files"]):
            raise ValueError("artifact file inventory mismatch")
        for name, digest in record["files"].items():
            if self._file_hash(path/name) != digest:
                raise ValueError("artifact hash mismatch")
        return record

    def _check_cells(self, frame, which):
        c = self.base
        expected = {(g, h) for g, horizons in self.experiment["expected_cells"][which].items() for h in horizons}
        actual = set(frame[[c["group"], c["horizon"]]].itertuples(index=False, name=None))
        if actual != expected:
            raise ValueError(f"{which} cell set mismatch: missing {expected-actual}, extra {actual-expected}")

    def _expected(self, frame, ids):
        return self.plan.expected(frame, ids)

    def _check_scores(self, scores, expected, models):
        import numpy as np
        c = self.base
        columns = list(dict.fromkeys([*c["identity"], c["group"], c["date"], c["end"], c["horizon"]]))
        want = expected[columns].sort_values(c["identity"]).reset_index(drop=True)
        if set(scores.model) != set(models) or set(scores.variant) != {"raw", "calibrated"}:
            raise ValueError("score model or variant inventory mismatch")
        if scores.duplicated([*c["identity"], "model", "variant"]).any():
            raise ValueError("duplicate score identity")
        decision_selection = (self.experiment.get("selection_metric")
                              in DecisionRegionScores.PROPER_METRICS)
        if decision_selection:
            ChronologicalCDFStudy(c)._validate_decision_scores(scores)
        numeric = scores.select_dtypes(include="number")
        if decision_selection:
            numeric = numeric.drop(columns=list(DecisionRegionScores.METRIC_COUNTS),
                                   errors="ignore")

        if not np.isfinite(numeric.to_numpy()).all():
            raise ValueError("nonfinite score; cells cannot be silently dropped")
        for name in models:
            for variant in ("raw", "calibrated"):
                rows = scores[(scores.model == name) & (scores.variant == variant)]
                got = rows[columns].sort_values(c["identity"]).reset_index(drop=True)
                if (not got.equals(want)
                        or not (rows[self.plan.column] == self.plan.assigned(rows[c["date"]])).all()):
                    raise ValueError("unpaired or substituted score identities/years")

    def _rank(self, scores):
        c = self.base
        metric = self.experiment.get("selection_metric", "crps")
        means = scores.groupby([c["group"], c["horizon"], "model", "variant"])[metric].mean().unstack(["model", "variant"])
        if means.isna().any().any() or (means[(c["reference_model"], "raw")] <= 0).any():
            raise ValueError("incomplete cells or nonpositive reference primary score")
        return means.div(means[(c["reference_model"], "raw")], axis=0).mean()

    def _guard(self, scores, candidates):
        """Return feasible model/variants and complete development guard evidence."""
        import numpy as np

        guard = self.experiment.get("selection_guard")
        if guard is None:
            return candidates, []
        c = self.base
        reference = scores[(scores.model == guard["reference"])
                           & (scores.variant == guard["variant"])]
        evidence, feasible = [], []
        for name, variant in candidates:
            candidate = scores[(scores.model == name) & (scores.variant == variant)]
            passed = True
            comparisons = []
            for metric in guard["metrics"]:
                if metric not in scores:
                    raise ValueError(f"selection guard metric absent: {metric}")
                left = candidate.groupby(c["group"])[metric].mean()
                right = reference.groupby(c["group"])[metric].mean()
                if (set(left.index) != set(right.index) or not np.isfinite(left).all()
                        or not np.isfinite(right).all()):
                    raise ValueError("selection guard group coverage mismatch")
                for group in sorted(left.index):
                    candidate_deviation = abs(float(left[group])-guard["target"])
                    reference_deviation = abs(float(right[group])-guard["target"])
                    ok = candidate_deviation <= reference_deviation + guard["tolerance"]
                    passed &= ok
                    comparisons.append({
                        "group": group, "metric": metric,
                        "candidate_mean": float(left[group]),
                        "reference_mean": float(right[group]),
                        "candidate_deviation": candidate_deviation,
                        "reference_deviation": reference_deviation,
                        "passed": bool(ok),
                    })
            for comparison, strict in (("cell_improvement_metrics", True),
                                       ("cell_noninferiority_metrics", False)):
                for metric in guard.get(comparison, []):
                    if metric not in scores:
                        raise ValueError(f"selection guard metric absent: {metric}")
                    keys = [c["group"], c["horizon"]]
                    left = candidate.groupby(keys)[metric].mean()
                    right = reference.groupby(keys)[metric].mean()
                    if (not left.index.equals(right.index) or not np.isfinite(left).all()
                            or not np.isfinite(right).all()):
                        raise ValueError("selection guard cell coverage mismatch")
                    candidate_mean, reference_mean = float(left.mean()), float(right.mean())
                    ok = (candidate_mean < reference_mean-guard["tolerance"] if strict
                          else candidate_mean <= reference_mean+guard["tolerance"])
                    passed &= ok
                    comparisons.append({
                        "comparison": ("cell_strict_improvement" if strict
                                       else "cell_noninferiority"),
                        "metric": metric,
                        "candidate_mean": candidate_mean,
                        "reference_mean": reference_mean,
                        "passed": bool(ok),
                    })
            evidence.append({"model": name, "variant": variant,
                             "feasible": bool(passed), "comparisons": comparisons})
            if passed:
                feasible.append((name, variant))
        if not feasible:
            raise ValueError("no candidate satisfies development selection guard")
        return feasible, evidence

    def _candidate_rows(self, partition, names, rank, evidence, chosen):
        """Return one row per searched candidate and variant, in declared order.

        Parameters
        ----------
        partition : str
            The search partition (candidate group) the names belong to.
        names : list of str
            Candidate names searched in the partition.
        rank : Series
            Mean reference-relative score per (model, variant); lower wins.
        evidence : list of dict
            Guard evidence rows (``model``, ``variant``, ``feasible``); empty
            when no guard is declared, so ``guard_pass`` is None.
        chosen : tuple of str
            The (name, variant) the partition selected.

        Returns
        -------
        list of dict
            Round-free rows; the caller's loop supplies any round number.
        """
        features = self.base["features"]
        passed = {(row["model"], row["variant"]): row["feasible"] for row in evidence}
        rows = []
        for name in names:
            indices = self.experiment["candidates"][name]["params"].get(
                "feature_indices") or list(range(len(features)))
            for variant in ("raw", "calibrated"):
                rows.append({
                    "partition": partition, "candidate": name, "variant": variant,
                    "n_features": len(indices),
                    "feature_names": [features[i] for i in indices],
                    "warmup_mean_skill": 100*(1-float(rank[(name, variant)])),
                    "guard_pass": passed.get((name, variant)),
                    "winner": (name, variant) == chosen})
        return rows

    @staticmethod
    def _write_rows(path, rows):
        from dskit.pipeline.node import atomic_write
        text = "".join(json.dumps(row, sort_keys=True, allow_nan=False)+"\n" for row in rows)
        atomic_write(str(path), text.encode())

    def _select(self, frame, identity):
        import copy
        import pandas as pd
        e, c = self.experiment, self.base
        expected = self._expected(frame, self.development)
        all_scores, controls, screen_specs, selected, variants = [], None, {}, {}, {}
        rankings, guard_evidence, candidate_rows = {}, {}, []
        for partition, names in e["search_partitions"].items():
            path = self.output/"search"/partition
            self._load(path, identity, "search", partition)
            scores = pd.read_parquet(path/"scores.parquet")
            self._check_scores(scores, expected, [*c["models"], *names])
            repeated = scores[scores.model.isin(c["models"])].sort_values(["model", "variant", *c["identity"]]).reset_index(drop=True)
            if controls is not None and not controls.equals(repeated):
                raise ValueError("repeated control scores disagree")
            controls = repeated
            rank = self._rank(scores)
            rankings.update({f"{n}:{v}": float(rank[(n, v)]) for n in names for v in ("raw", "calibrated")})
            eligible, evidence = self._guard(
                scores, [(n, v) for n in names for v in ("raw", "calibrated")])
            guard_evidence[partition] = evidence
            name, variant = min(eligible, key=lambda nv: rank[nv])
            candidate_rows.extend(self._candidate_rows(
                partition, names, rank, evidence, (name, variant)))
            screen_specs[name] = copy.deepcopy(e["candidates"][name])
            selected[name] = copy.deepcopy(screen_specs[name])
            if not self.grouped:
                selected[name]["params"]["seeds"] = list(e["final_seeds"])
            variants[name] = variant
            all_scores.append(scores[scores.model.isin(names)])
        rank = self._rank(controls)
        for name, spec in c["models"].items():
            selected[name] = copy.deepcopy(spec)
            variants[name] = min(("raw", "calibrated"), key=lambda v: rank[(name, v)])
        variants[c["reference_model"]] = "raw"
        payload = {"models": selected, "variants": variants, "ranking": rankings,
                   "selection_metric": e.get("selection_metric", "crps"),
                   "skill_pct": {key: 100*(1-value) for key, value in rankings.items()},
                   "selection_guard": self.experiment.get("selection_guard"),
                   "selection_guard_evidence": guard_evidence,
                   "screen_spec_hash": value_hash(screen_specs), "final_spec_hash": value_hash(selected),
                   "screen_specs": screen_specs, "expected_identity_hash": self._frame_hash(expected[c["identity"]], c["identity"]),
                   "n": len(expected), "cells": len(expected[[c["group"], c["horizon"]]].drop_duplicates())}
        path = self.output/"selection"
        path.mkdir(parents=True, exist_ok=False)
        self._write(path/"selected.json", payload)
        self._write_rows(path/"candidates.jsonl", candidate_rows)
        pd.concat([controls, *all_scores], ignore_index=True).to_parquet(path/"development_scores.parquet", index=False)
        self._complete(path, identity, "select", None)
        return payload

    def _selection(self, identity):
        path = self.output/"selection"
        record = self._load(path, identity, "select", None)
        payload = json.loads((path/"selected.json").read_text())
        return payload, record["files"]["selected.json"]

    def _audit(self, paths, frame, diagnostic):
        import numpy as np
        import pandas as pd
        c, r = self.base, self.experiment["resolutions"]
        identity_index = pd.MultiIndex.from_frame(frame[c["identity"]].astype(str))

        records = []
        for path in paths:
            for file in sorted(path.glob("*-curves.npz")):
                with np.load(file, allow_pickle=False) as a:
                    n = len(a["row_index"])
                    ix = np.linspace(0, n-1, min(n, r["audit_rows"]), dtype=int)
                    curve = self.restore_curve(a, ix)
                    identities = np.asarray(a["identities"])[ix]
                    keys = pd.MultiIndex.from_arrays(
                        [identities[:, column] for column in range(identities.shape[1])])
                    positions = identity_index.get_indexer(keys)
                    if (positions < 0).any():
                        raise ValueError("saved curve identity absent from audit panel")
                    band = frame.iloc[positions]
                    y = (band[c["target"]]/band[c["reference"]]).to_numpy()
                    values = []
                    for nodes in r["audit_samples"]:
                        metrics, draws = ChronologicalCDFStudy.scores(curve, y, nodes, c["tail_intervals"], nodes)
                        if diagnostic:
                            metrics.update(diagnostic(band, curve, draws))
                        values.append({"samples": nodes, "crps": float(metrics["crps"].mean()),
                                       "tail_points": nodes, "tail_crps": float(metrics["tail_crps"].mean()),
                                       "max_payoff_gap": float(np.max(metrics.get("payoff_quadrature_gap", [0])))})
                    records.append({"file": str(file), "rows": len(ix), "resolutions": values})
        return records

    @staticmethod
    def restore_curve(archive, indices):
        """Reconstruct exact archived forecasts for specified saved row indices."""
        import numpy as np

        ix = np.asarray(indices, dtype=int)
        if (ix.ndim != 1 or not len(ix) or (ix < 0).any()
                or (ix >= len(archive["row_index"])).any()):
            raise ValueError("invalid frozen curve indices")

        def restore(prefix=""):
            kind = str(archive[prefix+"kind"])
            if kind == "convex":
                weight = archive[prefix+"weight"]
                weight = float(weight) if weight.ndim == 0 else weight[ix]
                return ConvexCurve(restore(prefix+"left_"),
                                   restore(prefix+"right_"), weight)
            if kind == "grid":
                return GridCurve(archive[prefix+"values"][ix],
                                 archive[prefix+"probabilities"][ix])
            if kind not in ("mixture", "student_mixture"):
                raise ValueError(f"unknown frozen curve kind {kind!r}")
            args = [archive[prefix+k][ix] for k in ("weights", "means", "scales")]
            if kind == "student_mixture":
                return StudentMixtureCurve(*args, degrees=float(archive[prefix+"degrees"]))
            return MixtureCurve(*args)

        curve = restore()
        if "calibration_x" in archive:
            calibrated = object.__new__(CalibratedCurve)
            calibrated.base = curve
            calibrated.map = GridCurve(archive["calibration_x"], archive["calibration_p"])
            curve = calibrated
        return curve

    def run(self, frame, diagnostic=None, *, stage, partition=None, provenance):
        """Execute a declared stage; incomplete or unpaired inputs always refuse.

        Parameters
        ----------
        frame : DataFrame
            Complete causal panel with declared raw one-hot task columns.
        diagnostic : callable or None
            Existing bounded domain diagnostic.
        stage, partition : str, str or None
            search/select/evaluate/report and an explicit declared partition.
        provenance : dict
            Nonempty upstream file/reader fingerprints, pinned across stages.

        Returns
        -------
        DataFrame or dict
            Partition scores, frozen selection, or the completed report.
        """
        import pandas as pd
        self._stage_started = time.monotonic()
        c, e = self.base, self.experiment
        if stage not in ("search", "select", "evaluate", "report") or not provenance:
            raise ValueError("invalid stage or missing provenance")
        _validate_temporal_frame(frame, c["date"], c["end"])
        self.plan.lock(frame)
        if frame.duplicated(c["identity"]).any() or frame[c["identity"]].isna().any().any():
            raise ValueError("missing or duplicate panel identities")
        mapping = e["task_features"]
        if set(frame[c["group"]]) != set(mapping):
            raise ValueError("unknown or missing task symbols")
        for group, feature in mapping.items():
            if not (frame[feature] == (frame[c["group"]] == group).astype(int)).all():
                raise ValueError("raw one-hot task features disagree with symbol mapping")
        dev = frame[~label_reaches(frame[c["end"]], self.cutoff)]
        self._check_cells(self._expected(dev, self.development), "development")
        self._check_cells(self._expected(frame, self.later), "evaluation")
        identity = {"config": value_hash(self.config), "panel": self._frame_hash(frame, c["identity"]),
                    "provenance": value_hash(provenance), "inventory": self.inventory.digest,
                    "implementation": self._file_hash(__file__),
                    "resolutions": e["resolutions"],
                    "dependencies": self._dependency_versions()}
        if stage == "select":
            if partition is not None:
                raise ValueError("select does not accept partition")
            return self._select(dev, identity)
        if stage == "search":
            if partition not in e["search_partitions"]:
                raise ValueError("unknown search partition")
            models = {**c["models"], **{n: e["candidates"][n] for n in e["search_partitions"][partition]}}
            years, panel, samples = self.development, dev, e["resolutions"]["screen_samples"]
            selection_hash = None
        else:
            selection, selection_hash = self._selection(identity)
            models = selection["models"]
            if stage == "report":
                if partition is not None:
                    raise ValueError("report does not accept partition")
                parts, paths, admission = [], [], {}
                for name, years in self.partitions.items():
                    path = self.output/"evaluate"/name
                    record = self._load(path, identity, "evaluate", name)
                    if record["selection_hash"] != selection_hash:
                        raise ValueError("frozen selection hash mismatch")
                    part = pd.read_parquet(path/"scores.parquet")
                    self._check_scores(part, self._expected(dev if name == "development" else frame, years), models)
                    parts.append(part)
                    paths.append(path)
                    admission[name] = json.loads(
                        (path/ChronologicalCDFStudy.ADMISSION_FILE).read_text())
                scores = pd.concat(parts, ignore_index=True)
                path = self.output/"report"
                path.mkdir(parents=True, exist_ok=False)
                study = ChronologicalCDFStudy({**c, "output": str(path), "models": models})
                result = study.summarize(scores, selection["variants"])
                self._write(path/ChronologicalCDFStudy.ADMISSION_FILE, admission)
                scores.to_parquet(path/"scores.parquet", index=False)
                self._write(path/"convergence.json", self._audit(paths, frame, diagnostic))
                self._write(path/"public_probes.json", {
                    "selection_eligible": [],
                    "descriptive_only": e.get("public_probes", []),
                    "rule": "unknown pretraining cutoff cannot enter historical selection or promotion",
                })
                self._complete(path, identity, stage, None, selection_hash=selection_hash)
                return result
            if partition not in self.partitions:
                raise ValueError("unknown evaluation partition")
            years = self.partitions[partition]
            panel = dev if partition == "development" else frame
            samples = e["resolutions"]["final_samples"]
        del dev  # the scored partition fits on the whole panel: never hold a second copy
        path = self.output/stage/partition
        study = ChronologicalCDFStudy({**c, "output": str(path), **self.plan.stage(years),
                                       "samples": samples, "models": models})
        scores = study.run(panel, diagnostic, label=" ".join([stage, partition]))
        self._check_scores(scores, self._expected(panel, years), models)
        self._write(path/"data_provenance.json", provenance)
        self._complete(path, identity, stage, partition, selection_hash=selection_hash)
        return scores


class OptionPriceCDF:
    """Undiscounted parity/isotonic option-price CDF proxy (ADR-0213).

    Parameters
    ----------
    probabilities : sequence
        Quantiles to evaluate on the exported canonical inverse grid.
    min_forward_pairs, min_wing_nodes : int
        Minimum positive parity pairs and strikes on each forward wing.
    max_inner_gap, max_outer_gap : float
        Maximum gaps in log strike divided by parity forward.
    max_projection_distance, max_forward_dispersion : float or None
        Optional guards in spot-normalized price units.
    """

    def __init__(self, probabilities, min_forward_pairs, min_wing_nodes,
                 max_inner_gap, max_outer_gap, max_projection_distance=None,
                 max_forward_dispersion=None):
        import numpy as np
        self.proxy_probabilities = np.asarray(probabilities, dtype=float)
        if (self.proxy_probabilities.ndim != 1 or not len(self.proxy_probabilities)
                or not np.isfinite(self.proxy_probabilities).all()
                or not (np.diff(self.proxy_probabilities) > 0).all()
                or not ((self.proxy_probabilities > 0) & (self.proxy_probabilities < 1)).all()):
            raise ValueError("probabilities must increase strictly inside (0, 1)")
        for name, value in (("min_forward_pairs", min_forward_pairs),
                            ("min_wing_nodes", min_wing_nodes)):
            if type(value) is not int or value < 1:
                raise ValueError(name+" must be a positive integer")
            setattr(self, name, value)
        for name, value in (("max_inner_gap", max_inner_gap),
                            ("max_outer_gap", max_outer_gap),
                            ("max_projection_distance", max_projection_distance),
                            ("max_forward_dispersion", max_forward_dispersion)):
            if ((value is None and name in ("max_inner_gap", "max_outer_gap"))
                    or (value is not None and (isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or not np.isfinite(value) or value < 0))):
                raise ValueError(name+" must be finite and nonnegative")
            setattr(self, name, value)

    @staticmethod
    def _run_medians(values, starts, counts):
        """Return the median of each sorted run: the middle value, or the midpoint of the middle two."""
        import numpy as np
        low = values[starts+(counts-1)//2]
        high = values[starts+counts//2]
        with np.errstate(over="ignore", invalid="ignore"):
            return np.where(low == high, low, (low+high)/2)

    @staticmethod
    def _runs(*keys):
        """Return ``(starts, counts)`` of the runs of equal keys in key arrays already sorted together."""
        import numpy as np
        new = np.ones(len(keys[0]), dtype=bool)
        for key in keys:
            new[1:] &= key[1:] == key[:-1]
        new[1:] = ~new[1:]
        starts = np.flatnonzero(new)
        return starts, np.diff(np.r_[starts, len(new)])

    @staticmethod
    def _paired_forwards(strike, mark, is_call, growth):
        """Return the parity forwards of call/put arrays: one median per (strike, side), paired by strike."""
        import numpy as np
        keep = ~(np.isnan(strike) | np.isnan(mark))     # a median skips NaN marks; NaN strikes have no group
        if not keep.all():
            strike, mark, is_call = strike[keep], mark[keep], is_call[keep]
        if not len(strike):
            return None
        order = np.lexsort((mark, is_call, strike))
        strike, mark, is_call = strike[order], mark[order], is_call[order]
        starts, counts = OptionPriceCDF._runs(strike, is_call)
        price = OptionPriceCDF._run_medians(mark, starts, counts)
        side, level = is_call[starts], strike[starts]
        # sorted by (strike, put < call): a strike quoted on both sides is a put run then a call run
        put = np.flatnonzero(~side[:-1] & side[1:] & (level[:-1] == level[1:]))
        if not len(put):
            return None
        forwards = level[put]+growth*(price[put+1]-price[put])
        return forwards[np.isfinite(forwards) & (forwards > 0)]

    @staticmethod
    def parity_forwards(rows, growth=1.0):
        """Return the per-strike parity forwards ``strike + growth * (call - put)`` (ADR-0213).

        The ONE forward step: ``estimate`` takes its median, and the option-chain
        features (ADR-0265) take theirs, so the two can never disagree.

        Parameters
        ----------
        rows : pandas.DataFrame
            ``strike``, ``type`` (``"call"`` / ``"put"``) and ``mark`` columns of
            validated, positive, finite numbers; duplicates are medians per side.
        growth : float
            ``exp(rate * years)``, the factor that undoes discounting in the call-put difference
            (ADR-0265); the default 1.0 is the undiscounted parity this class has always used.

        Returns
        -------
        numpy.ndarray or None
            The finite positive forwards, one per strike quoted on both sides
            (possibly empty); ``None`` when no strike has both sides.
        """
        import numpy as np
        kind = rows["type"].to_numpy()
        is_call = kind == "call"
        if not (is_call | (kind == "put")).all():
            # a third side (or a missing type) is not modelled by the sorted-run pairing
            paired = rows.pivot_table(index="strike", columns="type", values="mark",
                                      aggfunc="median").dropna()
            if paired.empty or not {"call", "put"}.issubset(paired.columns):
                return None
            forwards = paired.index.to_numpy()+growth*(paired.call.to_numpy()-paired.put.to_numpy())
            return forwards[np.isfinite(forwards) & (forwards > 0)]
        return OptionPriceCDF._paired_forwards(
            rows["strike"].to_numpy(dtype=float), rows["mark"].to_numpy(dtype=float), is_call, growth)

    @staticmethod
    def _otm_prices(strike, price):
        """Return the strikes ascending and the median call-equivalent price at each."""
        import numpy as np
        if not len(strike):
            return strike, price
        order = np.lexsort((price, strike))
        strike, price = strike[order], price[order]
        starts, counts = OptionPriceCDF._runs(strike)
        return strike[starts], OptionPriceCDF._run_medians(price, starts, counts)

    def _support(self, strike, price, forward):
        """Choose the out-of-the-money strikes the curve is built from (ADR-0330).

        The hook ``estimate`` calls once, after the call-equivalent prices are
        formed and before the strike-count and wing checks. This base keeps
        every strike, so a gap above ``max_outer_gap`` still rejects the chain.

        Parameters
        ----------
        strike, price : numpy.ndarray
            Ascending distinct strikes and their finite call-equivalent prices.
        forward : float
            The parity forward; a subclass never recomputes it.

        Returns
        -------
        tuple
            ``(strike, price, diagnostics)``: the kept strikes and prices, and a
            dict of extra keys merged into the final result of ``estimate``,
            not into an earlier rejection (empty here).
        """
        return strike, price, {}

    def _complete_tails(self, p, values, spot, low, high):
        """Turn the curve's knots into the exported quantiles and the tails' completion (ADR-0330 Amendment 4).

        The hook ``estimate`` calls once, where it reads its quantiles off the
        knots. This base reads them by linear interpolation, so the curve ends
        at its outermost informative strikes and the option struck there is
        priced at zero. A subclass overrides it to place the probability beyond
        those strikes; it never recomputes the knots or the end options.

        Parameters
        ----------
        p, values : numpy.ndarray
            The knots after the estimator's own de-duplication of flat
            stretches: increasing probabilities from 0 to 1 and their log
            returns. The first and last knots sit at the two end strikes.
        spot : float
            The spot ``values`` are log returns from.
        low, high : tuple
            ``(strike, price)`` of the end strike on each side and the price of
            the out-of-the-money option struck there (the put on the low side,
            the call on the high side), on the estimator's undiscounted basis.

        Returns
        -------
        tuple
            ``(quantiles, completion, diagnostics)``: the quantiles at
            ``proxy_probabilities``, the ``tail_completion`` name, and a dict of
            extra keys merged into the final result of ``estimate`` (empty here).
        """
        import numpy as np
        return np.interp(self.proxy_probabilities, p, values), "finite_support_endpoint_completion", {}

    def estimate(self, rows, spot, growth=1.0):
        """Recover a proxy using consistently undiscounted option prices.

        Parameters
        ----------
        rows : pandas.DataFrame
            Validated strike, type and discounted mark observations.
        spot : float
            Positive underlying price on the same share basis.
        growth : float, default 1.0
            Positive finite exp(rate * years). Applied once to marks before
            parity and price-slope recovery; one preserves legacy behavior.

        Returns
        -------
        dict
            Eligible proxy diagnostics, or explicit rejection reasons.
        """
        import numpy as np
        from numbers import Real
        if (isinstance(growth, (bool, np.bool_)) or not isinstance(growth, Real)
                or not np.isfinite(growth) or growth <= 0):
            return {"eligible": False, "reasons": ["invalid_growth"]}
        if (not {"strike", "type", "mark"}.issubset(rows.columns)
                or not len(rows)):
            return {"eligible": False, "reasons": ["missing_price_rows"]}
        try:
            strike_all = rows["strike"].to_numpy(dtype=float)
            mark = rows["mark"].to_numpy(dtype=float, copy=True)
        except (TypeError, ValueError):
            return {"eligible": False, "reasons": ["nonnumeric_prices"]}
        kind = rows["type"].to_numpy()
        is_call, is_put = kind == "call", kind == "put"
        order = np.lexsort((is_call, strike_all))
        sorted_strike, sorted_call = strike_all[order], is_call[order]
        if (not np.isfinite(strike_all).all() or not np.isfinite(mark).all()
                or not (strike_all > 0).all() or not (mark > 0).all()
                or not (is_call | is_put).all()
                or ((sorted_strike[1:] == sorted_strike[:-1])
                    & (sorted_call[1:] == sorted_call[:-1])).any()):
            return {"eligible": False, "reasons": ["invalid_or_duplicate_prices"]}
        from numbers import Real
        if (isinstance(spot, (bool, np.bool_)) or not isinstance(spot, Real)
                or not np.isfinite(spot) or spot <= 0):
            return {"eligible": False, "reasons": ["invalid_spot"]}
        if np.max(strike_all) > np.finfo(float).max*min(float(spot), 1.):
            return {"eligible": False, "reasons": ["nonfinite_return_coordinates"]}
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            mark *= growth
        if not np.isfinite(mark).all() or not (mark > 0).all():
            return {"eligible": False, "reasons": ["invalid_grown_prices"]}
        forwards = self._paired_forwards(strike_all, mark, is_call, 1.0)
        if forwards is None:
            return {"eligible": False, "reasons": ["missing_forward_pairs"]}
        if len(forwards) < self.min_forward_pairs:
            return {"eligible": False, "reasons": ["insufficient_forward_pairs"]}
        forward = float(np.median(forwards))
        if not np.isfinite(forward):
            return {"eligible": False, "reasons": ["nonfinite_forward"]}
        dispersion = float(np.subtract(*np.percentile(forwards, [75, 25]))/spot)
        call_equivalent = np.where(is_call, mark, mark+forward-strike_all)
        otm = (is_put & (strike_all <= forward)) | (is_call & (strike_all >= forward))
        strike, price = self._otm_prices(strike_all[otm], call_equivalent[otm])
        if not np.isfinite(price).all():
            return {"eligible": False, "reasons": ["nonfinite_call_equivalents"]}
        strike, price, diagnostics = self._support(strike, price, forward)
        if len(strike) < 2*self.min_wing_nodes+1:
            return {"eligible": False, "reasons": ["insufficient_strikes"]}
        left, right = strike < forward, strike > forward
        logk = np.log(strike/forward)
        if not np.isfinite(logk).all():
            return {"eligible": False, "reasons": ["nonfinite_strike_geometry"]}
        if (left.sum() < self.min_wing_nodes or right.sum() < self.min_wing_nodes
                or -logk[left].max() > self.max_inner_gap
                or logk[right].min() > self.max_inner_gap
                or (np.diff(logk) > self.max_outer_gap).any()):
            return {"eligible": False, "reasons": ["inadequate_wing_support"]}
        raw_slope = np.diff(price)/np.diff(strike)
        if not np.isfinite(raw_slope).all():
            return {"eligible": False, "reasons": ["nonfinite_price_slopes"]}
        from sklearn.isotonic import IsotonicRegression
        slope = IsotonicRegression(increasing=True, y_min=-1., y_max=0.,
                                   out_of_bounds="clip").fit_transform(
                                       (strike[:-1]/2+strike[1:]/2), raw_slope,
                                       sample_weight=np.diff(strike))
        cdf = np.clip(1+slope, 0, 1)
        if not (np.isfinite(cdf).all() and (np.diff(cdf) >= -1e-12).all()):
            return {"eligible": False, "reasons": ["invalid_cdf"]}
        informative = np.flatnonzero((cdf > 1e-4) & (cdf < 1-1e-4))
        if len(informative) < 3:
            return {"eligible": False, "reasons": ["insufficient_interior_knots"]}
        first, last = informative[0], informative[-1]
        cdf = cdf[first:last+1]
        midpoint = (strike[:-1]/2+strike[1:]/2)
        midpoint = midpoint[first:last+1]
        p = np.r_[0., cdf, 1.]
        values = np.r_[np.log(strike[first]/spot), np.log(midpoint/spot),
                       np.log(strike[last+1]/spot)]
        # Flat probability stretches are atoms; np.interp requires a stable
        # increasing inverse grid, so retain the first occurrence explicitly.
        keep = np.r_[True, np.diff(p) > 1e-12]
        p, values = p[keep], values[keep]
        if p[-1] < 1:
            p, values = np.r_[p, 1.], np.r_[values, np.log(strike[-1]/spot)]
        quantiles, completion, tails = self._complete_tails(
            p, values, spot, (float(strike[first]), float(price[first]-forward+strike[first])),
            (float(strike[last+1]), float(price[last+1])))
        projected = price[0]+np.r_[0., np.cumsum(slope*np.diff(strike))]
        distance = float(np.sqrt(np.mean((projected-price)**2))/spot)
        if (not np.isfinite([distance, dispersion, forward/spot]).all()
                or not np.isfinite(values).all() or not np.isfinite(quantiles).all()):
            return {"eligible": False, "reasons": ["nonfinite_curve_diagnostics"]}
        reasons = []
        for name, value, limit in (
                ("projection_distance", distance, self.max_projection_distance),
                ("forward_dispersion", dispersion, self.max_forward_dispersion)):
            if limit is not None and value > limit:
                reasons.append(name+"_exceeded")
        return {"eligible": not reasons, "reasons": reasons,
                "forward_ratio": forward/spot, "projection_distance": distance,
                "forward_dispersion": dispersion, "forward_pairs": len(forwards),
                "mass": float(cdf[-1]-cdf[0]), "quantiles": quantiles.tolist(),
                "probabilities": p.tolist(), "log_returns": values.tolist(),
                "raw_projected_probabilities": (1+slope).tolist(),
                "raw_midpoint_log_returns": np.log(
                    (strike[:-1]/2+strike[1:]/2)/spot).tolist(),
                "tail_completion": completion, **diagnostics, **tails}


class InnerBlockOptionPriceCDF(OptionPriceCDF):
    """Option-price CDF proxy built from the strikes inside the first wide gap (ADR-0330).

    Same parameters and result as ``OptionPriceCDF``, except that a chain with a
    gap in log strike above ``max_outer_gap`` is cut there instead of rejected:
    only the block of strikes around the forward, with no wide gap inside it,
    is used. The forward still comes from every parity pair. A wide gap next to
    the forward is not cut, so the wing rules reject it as before.

    Parameters
    ----------
    probabilities, min_forward_pairs, min_wing_nodes, max_inner_gap, max_outer_gap
        As for ``OptionPriceCDF``; ``max_outer_gap`` is also the cut threshold.
    max_projection_distance, max_forward_dispersion : float or None
        As for ``OptionPriceCDF``.

    Examples
    --------
    Cut a chain at gaps above 0.12 in log strike::

        proxy = InnerBlockOptionPriceCDF([.1, .5, .9], 3, 3, .08, .12)
        out = proxy.estimate(rows, spot)
        # -> out["strikes_cut"] is the number of strikes left out
    """

    def _support(self, strike, price, forward):
        """Keep the strikes around the forward up to the first wide gap on each side; count the rest."""
        import numpy as np
        if len(strike) < 2:
            return strike, price, {"strikes_cut": 0}
        with np.errstate(divide="ignore", invalid="ignore"):
            wide = np.diff(np.log(strike/forward)) > self.max_outer_gap     # wide[i]: strike[i] to strike[i+1]
        below, above = np.flatnonzero(strike <= forward), np.flatnonzero(strike >= forward)
        low = int(below[-1]) if len(below) else 0
        high = int(above[0]) if len(above) else len(strike)-1
        while low > 0 and not wide[low-1]:
            low -= 1
        while high < len(strike)-1 and not wide[high]:
            high += 1
        return strike[low:high+1], price[low:high+1], {"strikes_cut": low+len(strike)-1-high}


class _TailSide:
    """One side of a tail-completed curve (ADR-0330 Amendment 4): the part beyond its interior knot.

    The curve runs straight, in log price against probability, from the end strike (probability ``probability``
    beyond it) to the interior knot (``mass`` beyond it), and beyond the end strike the log return falls off
    exponentially with ``scale``. A side left as the base made it has ``mass`` 0, so no level reaches it.

    Parameters
    ----------
    low : bool
        True for the low side, False for the high side.
    mass : float
        The tail probability beyond the interior knot on this side.
    probability : float
        The tail probability beyond the end strike.
    knot, inner : float
        The log returns of the end strike and of the interior knot.
    scale : float or None
        The log-return scale of the exponential tail; ``None`` for a side left alone.
    rule : str
        ``"price"``, ``"interior"`` or ``"none"``: which scale set it.
    """

    def __init__(self, low, mass, probability, knot, inner, scale, rule):
        self.low, self.mass, self.probability = low, mass, probability
        self.knot, self.inner, self.scale, self.rule = knot, inner, scale, rule
        self.direction = 1. if low else -1.           # log(tail / probability) < 0 in the tail: outward

    @classmethod
    def absent(cls, low):
        """Return the side that leaves the base curve as it is."""
        return cls(low, 0., 0., 0., 0., None, "none")

    @classmethod
    def completed(cls, low, mass, knot, inner, scale, rule):
        """Return a completed side: the density has no jump at the end strike, so ``a = c s / (L + s)``."""
        return cls(low, mass, mass*scale/(abs(inner-knot)+scale), knot, inner, scale, rule)

    def apply(self, levels, quantiles):
        """Overwrite, in place, ``quantiles`` at the levels whose tail probability on this side is below ``mass``."""
        import numpy as np
        beyond = levels if self.low else 1-levels
        reached = beyond < self.mass
        if not reached.any():
            return
        tail = beyond[reached]
        straight = self.knot+(self.inner-self.knot)*(tail-self.probability)/(self.mass-self.probability)
        exponential = self.knot+self.direction*self.scale*np.log(tail/self.probability)
        quantiles[reached] = np.where(tail < self.probability, exponential, straight)

    def diagnostics(self):
        """Return the probability beyond the end strike, the scale and the rule that set it."""
        return {"probability": float(self.probability), "scale": self.scale, "rule": self.rule}


class TailCompletedOptionPriceCDF(InnerBlockOptionPriceCDF):
    """Option-price CDF proxy whose two tails continue beyond the last usable strike (ADR-0330 Amendment 4).

    Same parameters and result as ``InnerBlockOptionPriceCDF``, plus a ``tails``
    entry. The base curve ends at its outermost informative strikes and prices
    the option struck there at zero. Here, on each side, with ``K`` the end
    strike, ``c`` the probability beyond the interior knot, ``L`` the log-return
    distance from the end knot to the interior knot and ``V`` the price of the
    out-of-the-money option struck at ``K``:

    - the tail beyond ``K`` falls off exponentially in log return with scale
      ``s = min(s_V, s_int)``: ``s_V`` reprices that option exactly with no jump
      in density at ``K`` (infinite where no tail can), and ``s_int`` is the
      log-return distance over which the curve itself multiplies its tail
      probability by ``e``, measured inward from the interior knot;
    - the probability beyond ``K`` is ``a = c s / (L + s)``, so the density has
      no jump at ``K``, and the curve runs straight in log price against
      probability from the end knot (at ``a``) to the interior knot (at ``c``).

    A side is left as the base made it when ``V <= 0``, when ``c >= 1/2`` or
    when ``s`` is not a positive finite number. A level whose tail probability
    is at least ``c`` keeps the base value. A completed curve that is not
    finite or not nondecreasing gives NaN quantiles, which the estimate refuses.

    Examples
    --------
    ::

        proxy = TailCompletedOptionPriceCDF([.1, .5, .9], 3, 3, .08, .12)
        out = proxy.estimate(rows, spot)
        # -> out["tails"]["low"] == {"probability": ..., "scale": ..., "rule": "price"}
    """

    @staticmethod
    def _price_scale(mass, length, strike, price, low):
        """Return the scale whose tail reprices the end option with no jump in density, or infinity if none does."""
        if low and price >= mass*strike:                       # the no-arbitrage bound of a put
            return math.inf
        lead, constant = strike/price, mass/length
        middle = 1/length+(-1. if low else 1.)
        root = math.sqrt(middle*middle+4*lead*constant)
        # the positive root of ``lead a^2 + middle a - constant``, written so that neither sign cancels
        probability = 2*constant/(middle+root) if middle >= 0 else (root-middle)/(2*lead)
        return probability*length/(mass-probability) if 0 < probability < mass else math.inf

    @staticmethod
    def _interior_scale(p, values, mass, low):
        """Return the log-return distance over which the curve multiplies its tail probability by e, inward."""
        import numpy as np
        target = min(math.e*mass, .5)
        at, inward = (mass, target) if low else (1-mass, 1-target)
        return float(abs(np.interp(inward, p, values)-np.interp(at, p, values))/math.log(target/mass))

    def _tail_side(self, p, values, end, low):
        """Return the ``_TailSide`` of one side from the knots and the price of its end option."""
        strike, price = end
        mass = float(p[1] if low else 1-p[-2])
        knot, inner = (float(values[0]), float(values[1])) if low else (float(values[-1]), float(values[-2]))
        length = abs(inner-knot)
        if not (price > 0 and 0 < mass < .5 and length > 0):
            return _TailSide.absent(low)
        inward = self._interior_scale(p, values, mass, low)
        outward = self._price_scale(mass, length, strike, price, low)
        if not (math.isfinite(inward) and 0 < min(outward, inward)):
            return _TailSide.absent(low)
        return _TailSide.completed(low, mass, knot, inner, min(outward, inward),
                                   "price" if outward < inward else "interior")

    def _complete_tails(self, p, values, spot, low, high):
        """Return the base quantiles with each side's levels beyond its interior knot moved onto its completed tail."""
        import numpy as np
        quantiles = super()._complete_tails(p, values, spot, low, high)[0]
        sides = {"low": self._tail_side(p, values, low, True), "high": self._tail_side(p, values, high, False)}
        for side in sides.values():
            side.apply(self.proxy_probabilities, quantiles)
        if not np.isfinite(quantiles).all() or (np.diff(quantiles) < 0).any():
            quantiles = np.full_like(quantiles, np.nan)         # the estimate's own refusal rejects it
        return (quantiles, "end_option_capped_exponential_tails",
                {"tails": {name: side.diagnostics() for name, side in sides.items()}})


class MedianTailCompletedOptionPriceCDF(TailCompletedOptionPriceCDF):
    """Complete option-price tails using median-to-knot decay as the cap.

    The tail construction and price scale are those of
    ``TailCompletedOptionPriceCDF``. Only the interior scale changes: the
    log-return distance from the median to the end interior knot, divided
    by ``log(0.5 / c)`` for tail probability ``c``. This measures decay over
    the whole distance to the median instead of a single end interval.

    Parameters
    ----------
    probabilities : sequence
        Quantiles to evaluate, strictly increasing inside (0, 1).
    min_forward_pairs, min_wing_nodes : int
        Minimum positive parity pairs and strikes on each forward wing.
    max_inner_gap, max_outer_gap : float
        Maximum gaps in log strike divided by parity forward.
    max_projection_distance, max_forward_dispersion : float or None
        Optional guards in spot-normalized price units.

    Examples
    --------
    ::

        proxy = MedianTailCompletedOptionPriceCDF([.1, .5, .9], 3, 3, .08, .12)
        out = proxy.estimate(rows, spot)
    """

    @staticmethod
    def _interior_scale(p, values, mass, low):
        """Return the exponential decay scale from the median to the end interior knot."""
        import numpy as np
        at = mass if low else 1-mass
        return float(abs(np.interp(.5, p, values)-np.interp(at, p, values))/math.log(.5/mass))


class ExpiryCloseLabels(Node):
    """Join option session/expiry keys to verified exchange closes.

    Parameters
    ----------
    params : dict
        calendar and asof declare the exchange and latest allowed close.
    """

    role = "labels"
    outputs = ("records", "labels", "summary")
    _PARAMS = ("calendar", "asof")

    @classmethod
    def validate_params(cls, params):
        """Return unknown or missing parameter problems."""
        errors = []
        reject_unknown_params(errors, params, cls._PARAMS)
        for name in cls._PARAMS:
            if not isinstance(params.get(name), str) or not params[name]:
                errors.append(name+" must be a nonempty string")
        return errors

    @staticmethod
    def _prices(rows):
        prices = {}
        for row in rows:
            key = (row["symbol"], row["quote_date"])
            if key in prices:
                raise ValueError("duplicate underlying session")
            prices[key] = row
        return prices

    @staticmethod
    def _close(row):
        import math
        value = row.get("close") if row else None
        return (value if row and row.get("close_complete") is True
                and row.get("post_session_split") is False
                and row.get("unit_history_verified") is True
                and isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value > 0 else None)

    def run(self, ctx, inputs):
        """Return nullable terminal-close labels and durable full evidence."""
        import math
        import pandas as pd
        import exchange_calendars as xc
        from collections import Counter
        options = inputs["bars"]+inputs["snapshots"]
        prices = self._prices(inputs["prices"])
        keys = sorted({(r["symbol"], r["quote_date"], r["expiry"], r["price_basis"])
                       for r in options if r.get("quote_date") is not None})
        asof = pd.Timestamp(self.params["asof"])
        if asof.tzinfo is None:
            raise ValueError("asof requires an explicit timezone")
        dates = [k[1] for k in keys]+[k[2] for k in keys]
        calendar = xc.get_calendar(
            self.params["calendar"], start=pd.Timestamp(min(dates))-pd.Timedelta(days=7),
            end=pd.Timestamp(max(dates))+pd.Timedelta(days=7)) if dates else None
        records = []
        for symbol, day, expiry, basis in keys:
            row = {"symbol": symbol, "quote_date": day, "expiry": expiry,
                   "price_basis": basis, "terminal_return": None, "spot": None,
                   "terminal_price": None, "settlement_date": None,
                   "actual_calendar_dte": None, "entry_close_at": None, "decision_at": None,
                   "label_kind": "underlying_expiry_close", "label_reasons": []}
            if not calendar.is_session(day):
                row["label_reasons"].append("non_session_entry")
                records.append(row)
                continue
            terminal = calendar.date_to_session(expiry, direction="previous")
            row["settlement_date"] = terminal.date().isoformat()
            row["actual_calendar_dte"] = (terminal.date()-pd.Timestamp(day).date()).days
            entry_close = calendar.session_close(day)
            row["entry_close_at"] = entry_close.isoformat()
            row["decision_at"] = entry_close.isoformat()
            entry_source = prices.get((symbol, day)) or {}
            terminal_source = prices.get((symbol, row["settlement_date"])) or {}
            row["entry_price_source_sha256"] = entry_source.get("source_sha256")
            row["terminal_price_source_sha256"] = terminal_source.get("source_sha256")
            row["unit_check"] = ("verified_no_subsequent_split"
                                 if entry_source.get("unit_history_verified") is True
                                 and entry_source.get("post_session_split") is False
                                 else "unverified_or_changed_units")
            row["outcome_asof"] = asof.isoformat()
            spot = self._close(prices.get((symbol, day)))
            if spot is None or entry_close > asof:
                row["label_reasons"].append("unverified_entry_close")
            else:
                row["spot"] = spot
            terminal_price = self._close(prices.get((symbol, row["settlement_date"])))
            if row["actual_calendar_dte"] <= 0:
                row["label_reasons"].append("nonpositive_horizon")
            elif calendar.session_close(terminal) > asof or terminal_price is None:
                row["label_reasons"].append("pending_or_missing_terminal_close")
            elif row["spot"] is not None:
                row["terminal_price"] = terminal_price
                row["terminal_return"] = math.log(terminal_price/spot)
            records.append(row)
        reasons = Counter(reason for r in records for reason in r["label_reasons"])
        return {"records": records, "labels": JsonArtifact(records),
                "summary": {"rows": len(records),
                            "settled": sum(r["terminal_return"] is not None for r in records),
                            "reasons": dict(reasons)}}


class OptionCDFPanel(Node):
    """Build source-labelled option CDF proxies and a shared coverage panel.

    Parameters
    ----------
    params : dict
        Numerical admission, standard-contract terms and quote-age policy.
        Full evidence is emitted through JsonArtifact; records feed the graph.
    """

    role = "transform"
    outputs = ("records", "panel", "options", "cdfs", "summary")
    _CURVE_PARAMS = ("probabilities", "min_forward_pairs", "min_wing_nodes",
                     "max_inner_gap", "max_outer_gap", "max_projection_distance",
                     "max_forward_dispersion")
    _PARAMS = _CURVE_PARAMS+("required_multiplier", "required_style", "max_quote_age_seconds")

    @classmethod
    def validate_params(cls, params):
        """Return missing, unknown and invalid policy problems."""
        import math
        errors = []
        reject_unknown_params(errors, params, cls._PARAMS)
        missing = set(cls._PARAMS)-set(params)
        if missing:
            return errors+["missing parameters: "+str(sorted(missing))]
        try:
            OptionPriceCDF(**{k: params[k] for k in cls._CURVE_PARAMS})
            names = [f"rn_q_{round(p*10000):04d}" for p in params["probabilities"]]
            if len(set(names)) != len(names):
                errors.append("probabilities collide in prepared quantile field names")
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
        for key in ("required_multiplier", "max_quote_age_seconds"):
            value = params[key]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0):
                errors.append(key+" must be finite and positive")
        if not isinstance(params["required_style"], str) or not params["required_style"]:
            errors.append("required_style must be a nonempty string")
        return errors

    def _admission(self, row, label):
        import math
        import pandas as pd
        reasons = list(row.get("observation_reasons", []))
        if row.get("contract_terms_status") != "metadata_present":
            reasons.append("unverified_contract_terms")
        elif (row.get("root_symbol") != row.get("symbol")
              or row.get("multiplier") != self.params["required_multiplier"]
              or row.get("contract_size") != self.params["required_multiplier"]
              or row.get("style") != self.params["required_style"]):
            reasons.append("nonstandard_contract_terms")
        mark, strike = row.get("mark"), row.get("strike")
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(v) or v <= 0 for v in (mark, strike)):
            reasons.append("invalid_price")
        if label is None or label["spot"] is None:
            reasons.append("unverified_entry_close")
        if label is None or not label.get("entry_close_at"):
            reasons.append("unverified_entry_clock")
        if row["price_basis"] == "indicative_quote":
            stamp = row.get("quote_timestamp")
            if not stamp:
                reasons.append("missing_quote_timestamp")
            elif label and label.get("entry_close_at"):
                try:
                    age = (pd.Timestamp(label["entry_close_at"])-pd.Timestamp(stamp)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    age = float("nan")
                if not math.isfinite(age):
                    reasons.append("invalid_quote_clock")
                elif age < 0 or age > self.params["max_quote_age_seconds"]:
                    reasons.append("quote_outside_close_window")
        elif row["price_basis"] != "trade_close":
            reasons.append("unsupported_price_basis")
        return sorted(set(reasons))

    def run(self, ctx, inputs):
        """Return full canonical observations, proxy curves and coverage records."""
        from collections import Counter, defaultdict
        import pandas as pd
        keys = ("symbol", "quote_date", "expiry", "price_basis")
        labels = {tuple(r[k] for k in keys): r for r in inputs["labels"]}
        if len(labels) != len(inputs["labels"]):
            raise ValueError("duplicate label key")
        observations, groups = [], defaultdict(list)
        seen = set()
        for source in inputs["bars"]+inputs["snapshots"]:
            row = dict(source)
            key = tuple(row[k] for k in keys)
            identity = (key, row["contract"])
            if identity in seen:
                raise ValueError("duplicate option observation")
            seen.add(identity)
            row["admission_reasons"] = self._admission(row, labels.get(key))
            row["available_after"] = (labels.get(key) or {}).get("entry_close_at")
            row["spot_basis"] = "completed_close"
            row["decision_at"] = row["available_after"]
            observations.append(row)
            groups[key].append(row)
        helper = OptionPriceCDF(**{k: self.params[k] for k in self._CURVE_PARAMS})
        records, curves = [], []
        for key, label in sorted(labels.items()):
            rows = groups[key]
            usable = [r for r in rows if not r["admission_reasons"]]
            proxy = {"eligible": False, "reasons": ["no_admissible_options"]}
            if usable and label["spot"] is not None:
                frame = pd.DataFrame(usable)
                duplicates = frame.duplicated(["strike", "type"], keep=False)
                proxy = helper.estimate(frame.loc[~duplicates], label["spot"])
            record = {**label, "rn_proxy_eligible": int(proxy["eligible"]),
                      "asof_ms": int(pd.Timestamp(label["quote_date"], tz="UTC").timestamp()*1000),
                      "option_rows": len(rows), "admissible_option_rows": len(usable),
                      "cdf_reasons": proxy["reasons"],
                      "cdf_kind": "american_option_price_proxy",
                      "spot_basis": "completed_close"}
            for i, probability in enumerate(self.params["probabilities"]):
                record[f"rn_q_{round(probability*10000):04d}"] = (
                    proxy["quantiles"][i] if proxy["eligible"] else None)
            records.append(record)
            curves.append({**dict(zip(keys, key)), **proxy,
                           "cdf_kind": record["cdf_kind"],
                           "probability_interpretation": "option_price_proxy_not_physical_probability"})
        reasons = Counter(r for row in observations for r in row["admission_reasons"])
        cdf_reasons = Counter(r for curve in curves for r in curve["reasons"])
        summary = {"options": len(observations), "contracts": len(inputs["contracts"]),
                   "panel_rows": len(records), "eligible_cdfs": sum(r["rn_proxy_eligible"] for r in records),
                   "settled_eligible_cdfs": sum(r["rn_proxy_eligible"] and r["terminal_return"] is not None
                                               for r in records),
                   "option_reasons": dict(reasons), "cdf_reasons": dict(cdf_reasons)}
        return {"records": records, "panel": JsonArtifact(records),
                "options": JsonArtifact({"contracts": inputs["contracts"],
                                         "observations": observations}),
                "cdfs": JsonArtifact(curves), "summary": summary}


class NominalStrikeMasses(Node):
    """Project one standardized-return CDF per dated context onto its strikes.

    Parameters
    ----------
    params : dict
        Explicit quadrature, payoff, CDF and normalized W1 tolerances and
        integration_limit, forwarded to MeanPreservingCDFGrid. Explicit None for
        CDF or W1 retains diagnostics without that admission limit. Supported
        serialized families are Gaussian mixture and Student mixture. Forecast rows
        retain spot and a separate positive reference (return scale).

    Examples
    --------
    Construct a projection node with declared numerical admission limits::

        node = NominalStrikeMasses("masses", {
            "quadrature_tolerance": 1e-8, "payoff_tolerance": 1e-7,
            "cdf_tolerance": .5, "w1_tolerance": .1,
            "integration_limit": 100})
    """

    role = "transform"
    outputs = ("masses", "skips", "evidence")
    _PARAMS = (
        "quadrature_tolerance",
        "payoff_tolerance",
        "cdf_tolerance",
        "w1_tolerance",
        "integration_limit",
    )

    @classmethod
    def validate_params(cls, params):
        """Return all malformed numerical policy declarations.

        Parameters
        ----------
        params : dict
            Explicit projection limits.

        Returns
        -------
        list of str
            Configuration problems; no numerical integration occurs.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        if set(params) != set(cls._PARAMS):
            problems.append("explicit projection tolerances required")
        else:
            import math

            for name in cls._PARAMS[:-1]:
                value = params[name]
                if name in ("cdf_tolerance", "w1_tolerance") and value is None:
                    continue
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value <= 0
                ):
                    problems.append(name + " must be finite and positive")
            if (
                type(params["integration_limit"]) is not int
                or params["integration_limit"] < 1
            ):
                problems.append("integration_limit must be a positive int")
            if (
                isinstance(params["cdf_tolerance"], (int, float))
                and params["cdf_tolerance"] > 1
            ):
                problems.append("cdf_tolerance must not exceed one")
        return problems

    @staticmethod
    def _curve(raw):
        """Restore the declared single-row distribution family."""
        return _restore_curve(raw)

    def run(self, ctx, inputs):
        """Project context-matched forecasts and retain identified refusals.

        Parameters
        ----------
        ctx : NodeContext
            Pipeline context (unused).
        inputs : dict
            Forecasts, pre-liquidity chain rows and optional prior skips.
            Inputs must already satisfy the protected intake boundary.

        Returns
        -------
        dict
            Masses with original curves and identities, skips and evidence.

        Raises
        ------
        KeyError
            Required input ports are missing.
        """
        import numpy as np

        forecasts = inputs["forecasts"]
        if not isinstance(forecasts, (list, tuple)):
            raise ValueError("forecasts must be a finite sequence")
        keys = ("symbol", "quote_date", "expiry")
        seen = set()
        for forecast in forecasts:
            if not isinstance(forecast, dict):
                raise ValueError("forecast must be a mapping")
            identity = tuple(forecast.get(k) for k in keys)
            if all(isinstance(value, str) and value for value in identity):
                if identity in seen:
                    raise ValueError("duplicate forecast context")
                seen.add(identity)
        chain_by_context = {}
        for row in inputs["chain"]:
            if not isinstance(row, dict):
                raise ValueError("chain row must be a mapping")
            identity = tuple(row.get(k) for k in keys)
            if all(isinstance(value, str) and value for value in identity):
                chain_by_context.setdefault(identity, []).append(row)
        rows, skips = [], list(inputs.get("skips", []))
        for forecast in forecasts:
            try:
                if any(not isinstance(forecast.get(k), str) or not forecast[k] for k in keys):
                    raise ValueError("missing forecast context")
                strikes = sorted(
                    {
                        float(r["strike"])
                        for r in chain_by_context.get(
                            tuple(forecast[k] for k in keys), ())
                    }
                )
                if len(strikes) < 2:
                    raise ValueError("fewer than two context strikes")
                reference = float(forecast["reference"])
                spot = float(forecast["spot"])
                if (
                    not np.isfinite(reference)
                    or reference <= 0
                    or not np.isfinite(spot)
                    or spot <= 0
                ):
                    raise ValueError("invalid per-row reference or spot")
                curve = self._curve(forecast["curve"])
                if len(curve.weights) != 1:
                    raise ValueError("forecast curve must have exactly one row")
                grid = MeanPreservingCDFGrid(
                    strikes,
                    lambda price: float(
                        curve.cdf([np.log(price / spot) / reference])[0, 0]
                    ),
                    spot=spot,
                    **self.params,
                )
                rows.append(
                    {
                        **forecast,
                        "grid": grid.grid.tolist(),
                        "masses": grid.masses.tolist(),
                        "projection_evidence": grid.evidence,
                    }
                )
            except (KeyError, TypeError, ValueError, FloatingPointError, OverflowError) as exc:
                skips.append(
                    {
                        **{
                            k: forecast.get(k)
                            for k in (
                                "symbol",
                                "quote_date",
                                "expiry",
                                "phase",
                                "schedule_id",
                                "fit_identity",
                                "checkpoint_identity",
                                "input_identity",
                                "source_identity",
                            )
                        },
                        "reason": str(exc),
                    }
                )
        return {
            "masses": rows,
            "skips": skips,
            "evidence": JsonArtifact({"rows": len(rows), "skips": skips}),
        }


class CurveMoments(Node):
    """Write each saved forecast curve's analytic mean and standard deviation onto its row.

    Role ``transform``; outputs ``records`` and ``metrics`` (ADR-0259). The
    forecasting nodes save one standardized-return curve per context
    (``kind`` ``mixture`` or ``student_mixture`` with its single-row arrays,
    the family :class:`NominalStrikeMasses` restores) beside a positive
    reference (the return scale the curve is standardized by). This node
    restores each curve and writes the declared ``fields`` from
    :meth:`MixtureCurve.moments`: ``mean_z`` and ``sd_z`` in standardized
    units, ``mean_return`` and ``sd_return`` multiplied by the reference. A
    row whose curve cannot be restored or has more than one row, whose
    reference is not a positive finite number, or that already carries an
    output name refuses by row index; nothing is nulled. ``keep`` projects
    every output row to exactly those input fields plus the declared ones
    (the table shape ``attach-by-identity`` takes); absent, every input
    field is carried.

    Parameters
    ----------
    params : dict
        ``curve_field`` and ``reference_field`` (non-empty str, REQUIRED);
        ``fields`` (non-empty map of :data:`MOMENTS` member -> distinct
        non-empty output field name, REQUIRED); ``keep`` (optional non-empty
        list of distinct input field names, none of them an output name).

    Examples
    --------
    The return-scale standard deviation of each saved curve, as a
    ``(symbol, quote_date)`` table keyed for attachment::

        node = CurveMoments("scale", {
            "curve_field": "curve", "reference_field": "reference",
            "fields": {"sd_return": "forecast_sd"},
            "keep": ["symbol", "quote_date", "spot"]})
        out = node.run(ctx, {"records": forecasts})
        # -> out["records"][0] == {"symbol": ..., "quote_date": ..., "spot": ..., "forecast_sd": 0.07}
    """

    role = "transform"
    outputs = ("records", "metrics")
    #: The moments ``fields`` may name.
    MOMENTS = ("mean_z", "sd_z", "mean_return", "sd_return")
    _PARAMS = ("curve_field", "reference_field", "fields", "keep")

    @classmethod
    def validate_params(cls, params):
        """Problems with the declared knobs, empty when none.

        Parameters
        ----------
        params : dict
            The node's ``params`` block.

        Returns
        -------
        list of str
            One message per problem.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        for name in ("curve_field", "reference_field"):
            value = params.get(name)
            if not isinstance(value, str) or not value:
                problems.append(f"{name} must be a non-empty string, got {value!r}")
        fields = params.get("fields")
        names = []
        if not isinstance(fields, dict) or not fields:
            problems.append(f"fields must be a non-empty map of moment -> output field, got {fields!r}")
        else:
            unknown = sorted(set(fields) - set(cls.MOMENTS))
            if unknown:
                problems.append(f"fields: unknown moment(s) {unknown} - allowed: {list(cls.MOMENTS)}")
            names = list(fields.values())
            if not all(isinstance(v, str) and v for v in names):
                problems.append("fields values must be non-empty strings")
            elif len(set(names)) < len(names):
                problems.append("fields values must be distinct output names")
        keep = params.get("keep")
        if "keep" in params:
            if (not isinstance(keep, list) or not keep
                    or not all(isinstance(v, str) and v for v in keep)):
                problems.append(f"keep must be a non-empty list of field names, got {keep!r}")
            elif len(set(keep)) < len(keep):
                problems.append("keep names must be distinct")
            elif set(keep) & set(names):
                problems.append(f"keep and fields collide on {sorted(set(keep) & set(names))}")
        return problems

    def _reference(self, where, row):
        """Return the row's positive finite reference, refusing by row otherwise."""
        value = row.get(self.params["reference_field"])
        if not price_ok(value):
            raise ValueError(
                f"{where}: {self.params['reference_field']!r} must be a positive finite "
                f"number, got {value!r}")
        return float(value)

    def _moments(self, where, row):
        """Return the row's four moments and its curve kind, refusing by row otherwise."""
        raw = row.get(self.params["curve_field"])
        try:
            curve = _restore_curve(raw)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"{where}: {self.params['curve_field']!r} is not a restorable curve ({exc})"
            ) from None
        if len(curve.weights) != 1:
            raise ValueError(f"{where}: the curve must have exactly one row")
        reference = self._reference(where, row)
        mean, sd = curve.moments()
        mean, sd = float(mean[0]), float(sd[0])
        return ({"mean_z": mean, "sd_z": sd, "mean_return": mean * reference,
                 "sd_return": sd * reference}, raw["kind"])

    def run(self, ctx, inputs):
        """Write the declared moments onto every row.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; unused.
        inputs : dict
            ``records`` (REQUIRED): mapping rows carrying the curve and
            reference fields.

        Returns
        -------
        dict
            ``records`` (input order) and ``metrics`` (``rows`` and
            ``kinds``, rows per curve kind).

        Raises
        ------
        ValueError
            A row that is not a mapping, lacks a kept field, already carries
            an output name, or whose curve or reference is unusable.
        """
        p = self.params
        fields, keep = p["fields"], p.get("keep")
        rows, kinds = [], {}
        for index, row in enumerate(inputs["records"]):
            where = f"{self.key}: row {index}"
            if not isinstance(row, dict):
                raise ValueError(f"{where} must be a mapping, got {type(row).__name__}")
            moments, kind = self._moments(where, row)
            kinds[kind] = kinds.get(kind, 0) + 1
            if keep is None:
                out = dict(row)
            else:
                missing = [f for f in keep if f not in row]
                if missing:
                    raise ValueError(f"{where} lacks kept field(s) {missing}")
                out = {f: row[f] for f in keep}
            for moment, name in fields.items():
                if name in out:
                    raise ValueError(f"{where} already carries {name!r}")
                out[name] = moments[moment]
            rows.append(out)
        return {"records": rows, "metrics": {"rows": len(rows), "kinds": kinds}}
