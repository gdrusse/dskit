"""Out-of-process Bayesian search: a typed search space, a Gaussian-process proposer and a locked state file.

``hpo-grid`` and ``optuna-search`` (:mod:`dskit.pipeline.kinds_search`, :mod:`dskit.pipeline.libs.optuna`)
search INSIDE one pipeline run: the driver re-executes the DAG for every trial and the trial ledger lives in
memory. A search whose trials are separate, long fits (launched by a caller, on any host, over hours) needs the
other shape: ``suggest`` proposes one point and records it as running, the caller runs it, ``tell`` records
the outcome, and the state survives between calls in one file. This module holds that mechanism and nothing
about any domain:

* :class:`SearchSpace` of typed dimensions, one :class:`Dimension` subclass per kind (log-uniform, uniform,
  integer, categorical), each mapping its values to the unit interval and back, with both ends reachable, and
  answering whether a value sits on a bound and what lies past one (an edge test).
* :class:`GaussianProcessProposer`: the given start first, then scrambled Sobol points (seeded), then a
  Gaussian-process surrogate (Matern kernel plus a white-noise term, normalised targets) with expected
  improvement over a seeded random pool, never within ``min_distance`` of a done or running trial; running
  trials enter the surrogate at the constant-liar value (the mean of the scored values). The direction is a
  parameter; the surrogate always maximises the signed value. The same trials give the same suggestion.
* :class:`LockedJsonState`: one JSON file read and replaced under an exclusive ``flock`` on a lock file,
  written by the toolkit's one atomic-write rule (:func:`dskit.pipeline.node.atomic_write`), so a crash between
  write and replace leaves the old state.

The rules follow the 2026-11 run-folder tuner of the index-options child (its ``bo.py``), which they replace
as a reusable owner. numpy, scipy and scikit-learn are imported only inside the methods that use them.

Import cost: stdlib only.
"""

import contextlib
import json
import math
import warnings
from abc import ABC, abstractmethod
from pathlib import Path

from dskit.pipeline.node import atomic_write

__all__ = ["CategoricalDimension", "Dimension", "GaussianProcessProposer", "IntegerDimension", "LockedJsonState",
           "LogUniformDimension", "SearchSpace", "UniformDimension"]

#: Trial statuses the proposer reads; every other status (a failure) is ignored by the surrogate and the
#: distance rule.
DONE, RUNNING = "done", "running"
LOW, HIGH = "low", "high"


def _real(value):
    return type(value) in (int, float) and math.isfinite(value)


def _exact_keys(spec, allowed, required, label):
    """Refuse a mapping with keys outside ``allowed`` or without one of ``required``."""
    if not isinstance(spec, dict):
        raise ValueError(f"{label} must be an object")
    unknown, missing = sorted(set(spec) - set(allowed)), sorted(set(required) - set(spec))
    if unknown or missing:
        raise ValueError(f"{label}: unknown keys {unknown}, missing keys {missing}")


class Dimension(ABC):
    """One named search dimension: its values to the unit interval and back.

    Subclasses declare ``KIND`` and their own keys in ``_EXTRA_PARAMS``; ``name`` and ``kind`` are every
    dimension's. ``encode`` maps a legal value into [0, 1] and ``decode`` maps any point of [0, 1] (clipped) to a
    legal value, with 0 and 1 reaching the two ends.

    Parameters
    ----------
    spec : dict
        ``name`` (str), ``kind`` (this class's ``KIND``) and the subclass's keys; ``notes`` is allowed.

    Raises
    ------
    ValueError
        Unknown or missing keys or a malformed value.

    Examples
    --------
    Encode a learning rate on a log scale::

        d = LogUniformDimension({"name": "rate", "kind": "log_uniform", "low": 1e-5, "high": 1e-3})
        d.encode(1e-4)  # 0.5
    """

    KIND = ""
    _BASE_PARAMS = ("name", "kind")
    _EXTRA_PARAMS = ()
    _OPTIONAL = ("notes",)
    #: Whether an edge test may step past this dimension's ends.
    extendable = True

    def __init__(self, spec):
        keys = (*self._BASE_PARAMS, *self._EXTRA_PARAMS)
        _exact_keys(spec, (*keys, *self._OPTIONAL), [k for k in keys if k not in self._OPTIONAL],
                    f"dimension {spec.get('name') if isinstance(spec, dict) else spec!r}")
        if not isinstance(spec["name"], str) or not spec["name"]:
            raise ValueError("a dimension name must be a non-empty string")
        self.name, self.spec = spec["name"], dict(spec)
        self._check(spec)

    @abstractmethod
    def _check(self, spec):
        """Refuse malformed kind-specific values."""

    @abstractmethod
    def contains(self, value):
        """Say whether ``value`` is a legal point of the search range."""

    @abstractmethod
    def _encode(self, value):
        """Map a contained value to [0, 1]."""

    @abstractmethod
    def decode(self, u):
        """Map a point of [0, 1] (clipped) to a value of the range.

        Parameters
        ----------
        u : float
            A unit-interval coordinate.

        Returns
        -------
        object
            The value.
        """

    @abstractmethod
    def bound_side(self, value, tolerance):
        """Say which bound ``value`` sits on.

        Parameters
        ----------
        value : object
            A value of the range.
        tolerance : float
            For continuous kinds, how close (in unit coordinates) counts as on the bound.

        Returns
        -------
        str or None
            ``"low"``, ``"high"`` or None.
        """

    def encode(self, value):
        """Map a value of the range to [0, 1].

        Parameters
        ----------
        value : object
            A legal value.

        Returns
        -------
        float

        Raises
        ------
        ValueError
            A value outside the range.
        """
        if not self.contains(value):
            raise ValueError(f"dimension {self.name}: {value!r} is outside its range")
        return self._encode(value)

    def past(self, side, fraction):
        """Return the value ``fraction`` of the range past one bound, or None where it is not legal.

        Parameters
        ----------
        side : str
            ``"low"`` or ``"high"``.
        fraction : float
            How far past, as a share of the range in unit coordinates (> 0).

        Returns
        -------
        object or None
        """
        raise ValueError(f"dimension {self.name}: a {self.KIND} dimension cannot be extended past its ends")


class _Ranged(Dimension):
    """A dimension on a real interval through a monotone transform, with an optional legal range."""

    _EXTRA_PARAMS = ("low", "high", "legal")
    _OPTIONAL = ("notes", "legal")

    def _check(self, spec):
        low, high = spec["low"], spec["high"]
        if not (_real(low) and _real(high)) or self._integral and not (type(low) is int and type(high) is int):
            raise ValueError(f"dimension {self.name}: low and high must be {self._number_name} numbers")
        if low >= high:
            raise ValueError(f"dimension {self.name}: low must be below high")
        self.low, self.high = low, high
        self._domain(low)
        legal = spec.get("legal", [None, None])
        if not (isinstance(legal, list) and len(legal) == 2 and all(v is None or _real(v) for v in legal)):
            raise ValueError(f"dimension {self.name}: legal is [low or null, high or null]")
        if (legal[0] is not None and legal[0] > low) or (legal[1] is not None and legal[1] < high):
            raise ValueError(f"dimension {self.name}: the legal range {legal} must contain [{low}, {high}]")
        self.legal = tuple(legal)
        self._t0, self._t1 = self._forward(low), self._forward(high)

    _integral = False
    _number_name = "finite"

    def _domain(self, low):
        """Refuse a range the transform cannot take."""

    @abstractmethod
    def _forward(self, value):
        """Return the transformed value."""

    @abstractmethod
    def _backward(self, t):
        """Return the value of a transformed coordinate."""

    def contains(self, value):
        return _real(value) and type(value) is not bool and self.low <= value <= self.high and (
            not self._integral or type(value) is int)

    def _encode(self, value):
        return (self._forward(value) - self._t0) / (self._t1 - self._t0)

    def decode(self, u):
        u = min(max(float(u), 0.0), 1.0)
        return min(max(self._backward(self._t0 + u * (self._t1 - self._t0)), self.low), self.high)

    def bound_side(self, value, tolerance):
        u = self.encode(value)
        return LOW if u <= tolerance else HIGH if u >= 1.0 - tolerance else None

    def _legal(self, value):
        lo, hi = self.legal
        return (lo is None or value >= lo) and (hi is None or value <= hi)

    def past(self, side, fraction):
        if side not in (LOW, HIGH) or not (_real(fraction) and fraction > 0):
            raise ValueError("past takes side 'low' or 'high' and a fraction above zero")
        u = -fraction if side == LOW else 1.0 + fraction
        value = self._backward(self._t0 + u * (self._t1 - self._t0))
        return value if self._legal(value) else None


class LogUniformDimension(_Ranged):
    """A positive real range searched on a log scale (base 10).

    Parameters
    ----------
    spec : dict
        ``name``, ``kind`` "log_uniform", ``low`` and ``high`` (0 < low < high), optional ``legal``
        [low or null, high or null] containing the range (what an edge test may reach).

    Examples
    --------
    ::

        d = LogUniformDimension({"name": "rate", "kind": "log_uniform", "low": 1e-5, "high": 1e-3})
        d.decode(1.0)  # 0.001
    """

    KIND = "log_uniform"

    def _domain(self, low):
        if low <= 0:
            raise ValueError(f"dimension {self.name}: a log-uniform range must be positive")

    def _forward(self, value):
        return math.log10(value)

    def _backward(self, t):
        return float(10.0 ** t)


class UniformDimension(_Ranged):
    """A real range searched on a linear scale.

    Parameters
    ----------
    spec : dict
        ``name``, ``kind`` "uniform", ``low`` < ``high``, optional ``legal``.

    Examples
    --------
    ::

        d = UniformDimension({"name": "drop", "kind": "uniform", "low": 0.0, "high": 0.5})
        d.encode(0.25)  # 0.5
    """

    KIND = "uniform"

    def _forward(self, value):
        return float(value)

    def _backward(self, t):
        return float(t)


class IntegerDimension(_Ranged):
    """An integer range; every integer gets an equal share of the unit interval.

    Parameters
    ----------
    spec : dict
        ``name``, ``kind`` "integer", integer ``low`` < ``high``, optional ``legal``.

    Examples
    --------
    ::

        d = IntegerDimension({"name": "epochs", "kind": "integer", "low": 1, "high": 10})
        d.decode(0.0), d.decode(1.0)  # (1, 10)
    """

    KIND = "integer"
    _integral = True
    _number_name = "integer"

    def _forward(self, value):
        return float(value)

    def _backward(self, t):
        return int(round(t))

    def _count(self):
        return self.high - self.low + 1

    def _encode(self, value):
        return (value - self.low + 0.5) / self._count()

    def decode(self, u):
        """Return the integer whose equal share of [0, 1] holds ``u`` (clipped)."""
        u = min(max(float(u), 0.0), 1.0)
        return self.low + min(int(u * self._count()), self._count() - 1)

    def bound_side(self, value, tolerance):
        """Return the side whose end value ``value`` is (the tolerance is for continuous kinds)."""
        self.encode(value)
        return LOW if value == self.low else HIGH if value == self.high else None

    def past(self, side, fraction):
        """Return the rounded value past a bound, at least one step beyond it, or None where illegal."""
        value = super().past(side, fraction)
        step = 1 if side == HIGH else -1
        end = self.high if side == HIGH else self.low
        if value is None:
            return None
        value = value if (value - end) * step >= 1 else end + step
        return value if self._legal(value) else None


class CategoricalDimension(Dimension):
    """A finite list of values in a declared order; each gets an equal share of the unit interval.

    The order matters only for which values are the ends; an edge test reports an end, never extends it.

    Parameters
    ----------
    spec : dict
        ``name``, ``kind`` "categorical", ``values`` (at least two distinct JSON scalars).

    Examples
    --------
    ::

        d = CategoricalDimension({"name": "width", "kind": "categorical", "values": [8, 16, 32]})
        d.decode(1.0)  # 32
    """

    KIND = "categorical"
    _EXTRA_PARAMS = ("values",)
    extendable = False

    def _check(self, spec):
        values = spec["values"]
        if not isinstance(values, list) or len(values) < 2:
            raise ValueError(f"dimension {self.name}: a categorical dimension needs at least two values")
        if any(not (v is None or type(v) in (str, int, float, bool)) for v in values):
            raise ValueError(f"dimension {self.name}: categorical values are JSON scalars")
        if len({json.dumps(v) for v in values}) != len(values):
            raise ValueError(f"dimension {self.name}: categorical values must be distinct")
        self.values = list(values)

    def _index(self, value):
        for i, v in enumerate(self.values):
            if (type(v) is bool) == (type(value) is bool) and v == value and (v is None) == (value is None):
                return i
        return None

    def contains(self, value):
        """Say whether ``value`` is one of the values (booleans never equal numbers)."""
        return self._index(value) is not None

    def _encode(self, value):
        return (self._index(value) + 0.5) / len(self.values)

    def decode(self, u):
        """Return the value whose equal share of [0, 1] holds ``u`` (clipped)."""
        u = min(max(float(u), 0.0), 1.0)
        return self.values[min(int(u * len(self.values)), len(self.values) - 1)]

    def bound_side(self, value, tolerance):
        """Return the side whose end ``value`` is: the first or the last declared value."""
        i = self._index(value)
        if i is None:
            raise ValueError(f"dimension {self.name}: {value!r} is outside its range")
        return LOW if i == 0 else HIGH if i == len(self.values) - 1 else None


_KINDS = {cls.KIND: cls for cls in (LogUniformDimension, UniformDimension, IntegerDimension, CategoricalDimension)}


class SearchSpace:
    """An ordered set of typed dimensions and the unit cube they map to.

    Parameters
    ----------
    spec : list of dict
        One dimension spec per dimension; ``kind`` picks the :class:`Dimension` subclass (``log_uniform``,
        ``uniform``, ``integer``, ``categorical``). Names are distinct.

    Raises
    ------
    ValueError
        An empty list, an unknown kind, duplicate names or a malformed dimension.

    Examples
    --------
    Map one point to the unit cube and back::

        space = SearchSpace([{"name": "rate", "kind": "log_uniform", "low": 1e-5, "high": 1e-3},
                             {"name": "width", "kind": "categorical", "values": [8, 16, 32]}])
        u = space.encode({"rate": 1e-4, "width": 16})   # [0.5, 0.5]
        space.decode(u)  # {'rate': 0.0001, 'width': 16}
    """

    def __init__(self, spec):
        if not isinstance(spec, list) or not spec:
            raise ValueError("a search space is a non-empty list of dimensions")
        dims = []
        for entry in spec:
            kind = entry.get("kind") if isinstance(entry, dict) else None
            if kind not in _KINDS:
                raise ValueError(f"dimension kind {kind!r} is not one of {sorted(_KINDS)}")
            dims.append(_KINDS[kind](entry))
        names = [d.name for d in dims]
        if len(set(names)) != len(names):
            raise ValueError(f"dimension names must be distinct: {names}")
        self.dimensions = tuple(dims)
        self.names = tuple(names)

    def dimension(self, name):
        """Return the dimension called ``name``.

        Parameters
        ----------
        name : str

        Returns
        -------
        Dimension
        """
        return self.dimensions[self.names.index(name)]

    def encode(self, params):
        """Map one point to the unit cube.

        Parameters
        ----------
        params : dict
            Exactly one value per dimension.

        Returns
        -------
        list of float

        Raises
        ------
        ValueError
            Other keys than the dimensions, or a value outside its range.
        """
        if not isinstance(params, dict) or set(params) != set(self.names):
            raise ValueError(f"a point must have exactly the keys {list(self.names)}, got "
                             f"{sorted(params) if isinstance(params, dict) else params!r}")
        return [d.encode(params[d.name]) for d in self.dimensions]

    def decode(self, unit):
        """Map a point of the unit cube to values.

        Parameters
        ----------
        unit : sequence of float
            One coordinate per dimension (clipped to [0, 1]).

        Returns
        -------
        dict
        """
        if len(unit) != len(self.dimensions):
            raise ValueError(f"a unit point needs {len(self.dimensions)} coordinates")
        return {d.name: d.decode(u) for d, u in zip(self.dimensions, unit)}

    def distance(self, a, b):
        """Return the Euclidean distance between two points in unit coordinates.

        Parameters
        ----------
        a, b : dict
            Two points of the space.

        Returns
        -------
        float
        """
        return math.dist(self.encode(a), self.encode(b))


class GaussianProcessProposer:
    """Propose the next point of a suggest/tell search from the trials so far.

    Parameters
    ----------
    params : dict
        Exactly the keys of ``_PARAMS``: ``direction`` ("maximize" or "minimize"); ``initial`` (Sobol while
        fewer trials exist) and ``min_scored`` (Sobol while fewer are scored); ``sobol_seed`` and
        ``sobol_points`` (a power of two); ``pool_size`` and ``pool_seed`` (the random candidate pool, seeded by
        ``pool_seed`` plus the trial count); ``min_distance`` (unit coordinates); ``restarts`` and ``gp_seed``
        (the kernel optimiser's restarts and seed, plus the trial count); ``nu`` (the Matern smoothness),
        ``length_scale_bounds``, ``noise`` and ``noise_bounds`` (the white-noise term).

    Raises
    ------
    ValueError
        Unknown or missing keys or malformed values.

    Examples
    --------
    Propose the first two points of a one-dimensional search::

        proposer = GaussianProcessProposer({"direction": "maximize", "initial": 10, "min_scored": 5,
                                            "sobol_seed": 11, "sobol_points": 512, "pool_size": 4000,
                                            "pool_seed": 2000, "min_distance": 0.02, "restarts": 2,
                                            "gp_seed": 0, "nu": 2.5, "length_scale_bounds": [0.05, 20],
                                            "noise": 0.05, "noise_bounds": [1e-5, 1]})
        space = SearchSpace([{"name": "x", "kind": "uniform", "low": 0, "high": 1}])
        proposer.propose(space, [], {"x": 0.5})   # {'params': {'x': 0.5}, 'phase': 'first'}
        proposer.propose(space, [{"params": {"x": 0.5}, "status": "running", "value": None}])["phase"]
        # -> 'sobol'
    """

    _PARAMS = ("direction", "initial", "min_scored", "sobol_seed", "sobol_points", "pool_size", "pool_seed",
               "min_distance", "restarts", "gp_seed", "nu", "length_scale_bounds", "noise", "noise_bounds")
    DIRECTIONS = {"maximize": 1.0, "minimize": -1.0}

    def __init__(self, params):
        _exact_keys(params, (*self._PARAMS, "notes"), self._PARAMS, "proposer")
        p = {k: params[k] for k in self._PARAMS}
        if p["direction"] not in self.DIRECTIONS:
            raise ValueError(f"proposer direction must be one of {sorted(self.DIRECTIONS)}")
        for key in ("initial", "min_scored", "sobol_seed", "pool_seed", "restarts", "gp_seed"):
            if type(p[key]) is not int or p[key] < 0:
                raise ValueError(f"proposer {key} must be an integer >= 0")
        for key in ("sobol_points", "pool_size"):
            if type(p[key]) is not int or p[key] < 1:
                raise ValueError(f"proposer {key} must be an integer >= 1")
        if p["sobol_points"] & (p["sobol_points"] - 1):
            raise ValueError("proposer sobol_points must be a power of two (a balanced Sobol sequence)")
        for key in ("min_distance", "nu", "noise"):
            if not _real(p[key]) or p[key] < 0 or (key != "min_distance" and p[key] == 0):
                raise ValueError(f"proposer {key} must be a finite number above zero")
        for key in ("length_scale_bounds", "noise_bounds"):
            b = p[key]
            if not (isinstance(b, list) and len(b) == 2 and all(_real(v) and v > 0 for v in b) and b[0] < b[1]):
                raise ValueError(f"proposer {key} is [low, high] with 0 < low < high")
        self.params = p
        self.sign = self.DIRECTIONS[p["direction"]]

    def _sobol(self, dimensions):
        from scipy.stats import qmc

        return qmc.Sobol(dimensions, scramble=True, seed=self.params["sobol_seed"]).random(
            self.params["sobol_points"])

    def _far(self, space, params, taken):
        point = space.encode(params)
        return all(math.dist(point, t) >= self.params["min_distance"] for t in taken)

    @staticmethod
    def _scored(trials):
        return [t for t in trials if t["status"] == DONE and t["value"] is not None]

    def training(self, space, trials):
        """Return the surrogate's data: done trials at their signed value, running ones at the liar value.

        Parameters
        ----------
        space : SearchSpace
        trials : list of dict
            ``{"params", "status", "value"}`` in trial order; statuses other than done and running are ignored.

        Returns
        -------
        tuple of (list of list of float, list of float)
            Unit points and signed targets (the value for ``maximize``, its negative for ``minimize``); a running
            trial's target is the mean of the scored targets (the constant liar).

        Raises
        ------
        ValueError
            No scored trial.
        """
        scored = self._scored(trials)
        if not scored:
            raise ValueError("the surrogate needs at least one scored trial")
        liar = sum(self.sign * t["value"] for t in scored) / len(scored)
        X, y = [], []
        for t in trials:
            if t["status"] == DONE and t["value"] is not None:
                X.append(space.encode(t["params"]))
                y.append(self.sign * t["value"])
            elif t["status"] == RUNNING:
                X.append(space.encode(t["params"]))
                y.append(liar)
        return X, y

    def propose(self, space, trials, first=None):
        """Return the next point and the phase that chose it.

        Parameters
        ----------
        space : SearchSpace
        trials : list of dict
            Every trial so far, ``{"params", "status", "value"}``, in trial order (failed ones included: they
            count toward the Sobol index but block nothing).
        first : dict, optional
            The point to propose when there is no trial yet (the untuned start).

        Returns
        -------
        dict
            ``{"params": dict, "phase": "first" | "sobol" | "surrogate"}``.

        Raises
        ------
        ValueError
            No Sobol point or pool candidate is far enough from the taken ones.
        """
        if not trials and first is not None:
            space.encode(first)
            return {"params": dict(first), "phase": "first"}
        taken = [space.encode(t["params"]) for t in trials if t["status"] in (DONE, RUNNING)]
        p = self.params
        if len(trials) < p["initial"] or len(self._scored(trials)) < p["min_scored"]:
            points = self._sobol(len(space.dimensions))
            for k in range(max(len(trials) - (first is not None), 0), len(points)):
                params = space.decode(points[k])
                if self._far(space, params, taken):
                    return {"params": params, "phase": "sobol"}
            raise ValueError("no Sobol point left that is far enough from the taken trials")
        return {"params": self._surrogate(space, trials, taken), "phase": "surrogate"}

    def _surrogate(self, space, trials, taken):
        """Return the far pool candidate of highest expected improvement."""
        import numpy as np
        from scipy.stats import norm
        from sklearn.gaussian_process import GaussianProcessRegressor
        from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel

        p, n, d = self.params, len(trials), len(space.dimensions)
        X, y = self.training(space, trials)
        best = max(self.sign * t["value"] for t in self._scored(trials))
        kernel = (ConstantKernel(1.0) * Matern(np.ones(d), nu=p["nu"], length_scale_bounds=tuple(
            p["length_scale_bounds"])) + WhiteKernel(p["noise"], tuple(p["noise_bounds"])))
        gp = GaussianProcessRegressor(kernel, normalize_y=True, random_state=p["gp_seed"] + n,
                                      n_restarts_optimizer=p["restarts"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            gp.fit(np.asarray(X), np.asarray(y))
        pool = np.random.default_rng(p["pool_seed"] + n).random((p["pool_size"], d))
        candidates = [space.decode(u) for u in pool]
        mean, sd = gp.predict(np.asarray([space.encode(c) for c in candidates]), return_std=True)
        sd = np.maximum(sd, 1e-12)
        gain = mean - best
        z = gain / sd
        ei = gain * norm.cdf(z) + sd * norm.pdf(z)
        for k in np.argsort(-ei, kind="stable"):
            if self._far(space, candidates[k], taken):
                return candidates[k]
        raise ValueError("no pool candidate is far enough from the taken trials")


class _Held:
    """The value read under the lock; setting it schedules the write."""

    def __init__(self, value):
        self._value, self.changed = value, False

    @property
    def value(self):
        """The state as read (None when no state file exists), or as last set."""
        return self._value

    @value.setter
    def value(self, new):
        self._value, self.changed = new, True


class LockedJsonState:
    """One JSON state file, read and replaced under an exclusive lock.

    Parameters
    ----------
    path : str or pathlib.Path
        The state file.
    lock_path : str or pathlib.Path
        The lock file (created when absent; never deleted).

    Examples
    --------
    Append under the lock; the file is replaced only when the block ends without an error::

        store = LockedJsonState("/tmp/state.json", "/tmp/state.lock")
        with store.locked() as held:
            held.value = (held.value or []) + ["trial"]
        store.read()  # ['trial']
    """

    def __init__(self, path, lock_path):
        self.path, self.lock_path = Path(path), Path(lock_path)

    def read(self):
        """Return the state, or None when the file does not exist.

        Returns
        -------
        object or None
        """
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None

    @contextlib.contextmanager
    def locked(self):
        """Hold the lock, yield the state and write it if it was set.

        Yields
        ------
        object
            A holder whose ``value`` is the state read under the lock; assigning ``value`` writes it (canonical
            JSON, atomically) when the block exits without an error.
        """
        import fcntl

        with open(self.lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                held = _Held(self.read())
                yield held
                if held.changed:
                    atomic_write(str(self.path), (json.dumps(held.value, indent=1, sort_keys=True) + "\n").encode())
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
