"""The tier-2 option-probability pack: market exercise probabilities per option row (ADR-0342 amendment 1).

A classifier that starts from the market's own view of an option needs that view on every row: the
probability that the option ends in the money, read from its quoted price. This pack computes it on
whole columns, never one Python object per row, in three pieces.

:class:`Black76Columns` is Black-76 on arrays: the forward is ``spot * growth``, the discount
``1 / growth`` and the time ``days / year_days``. The implied volatility is found by bisection on a
declared bracket for a declared number of steps, and it is undefined (NaN) wherever the price is not
finite or not strictly inside the prices of the bracket's two ends (less a declared margin). Nothing
is filled. Its flat probability is ``Phi(d2)`` for a call and ``Phi(-d2)`` for a put. The scalar
owners in :mod:`dskit.pipeline.option_pricing` stay the reference; a test pins the agreement.

:class:`SmileSlope` fits, per group of rows (one option chain: calls and puts pooled), the
least-squares slope ``b`` of implied volatility on log-moneyness ``ln(K/F)`` over the rows that have
a volatility. The digital price under a smile adds the smile's slope to the flat probability:
``Phi(d2) - sqrt(T) phi(d2) b`` for a call and ``Phi(-d2) + sqrt(T) phi(d2) b`` for a put, with
``d2`` from the row's own volatility. A row keeps its flat probability, and is flagged, when its
group has too few rows, when its strikes do not spread, or when the smile probability leaves
``(clip, 1 - clip)``.

:class:`OptionProbabilityColumns` is the node: for every pinned Parquet member it reads the rows
inside the declared ``read_bounds`` (through
:class:`~dskit.pipeline.libs.parquet.DateBoundedParquet`), adds six columns and writes the member
at the same relative path under ``<root>/<identity>``, built beside its destination under a file
lock and renamed, as :class:`~dskit.pipeline.libs.table_panel.TablePanelBuild` builds its panel.
A projected column that may hold dates (:meth:`DateBoundedParquet.unbounded_dates`) and that no bound
covers refuses the build before any member is read, and so does a build left with no row.

Every number (bracket, steps, margin, year length, chain size, spread, clip) is the caller's; the
pack holds no default. Wiring is by import path: :data:`NODE_KINDS` is empty. numpy, scipy and
pyarrow are imported only inside methods.
"""

import json
import os
import shutil

from dskit.pipeline.base import value_hash
from dskit.pipeline.libs.array_panel import MANIFEST_NAME
from dskit.pipeline.libs.parquet import DateBoundedParquet, ParquetStreamRows
from dskit.pipeline.libs.table_panel import names_problem
from dskit.pipeline.node import atomic_write, check_int_param
from dskit.pipeline.records import number_ok, price_ok

__all__ = [
    "Black76Columns",
    "FIELD_KEYS",
    "NAME_KEYS",
    "NODE_KINDS",
    "OUTPUT_FORMAT",
    "OptionProbabilityColumns",
    "RIGHT_KEYS",
    "SmileSlope",
]

#: Wiring is by import path; this pack registers no kind.
NODE_KINDS = ()
#: The written layout's version, recorded in the manifest and hashed into the identity.
OUTPUT_FORMAT = 1
#: The input columns ``fields`` must name.
FIELD_KEYS = ("right", "strike", "spot", "growth", "price", "days")
#: The values of the right column ``fields`` must declare.
RIGHT_KEYS = ("call", "put")
#: The six output columns ``names`` must name, in written order.
NAME_KEYS = ("implied_vol", "flat_probability", "smile_probability", "fallback", "flat_logit", "smile_logit")
#: The knobs of :class:`Black76Columns` and of :class:`SmileSlope`, in constructor order.
_PRICER_KNOBS = ("year_days", "vol_bounds", "steps", "price_margin")
_SMILE_KNOBS = ("min_chain", "min_spread", "clip")
#: Every knob that shapes the written columns (all hashed into the identity; ``root`` only places them).
_IDENTITY_KNOBS = ("fields", "chain", *_PRICER_KNOBS, *_SMILE_KNOBS, "names")


class Black76Columns:
    """Black-76 on arrays: implied volatility by a declared bisection, and the flat exercise probability.

    Every method takes numpy-convertible arrays of one shape (or broadcastable) and returns float64
    arrays; ``call`` is boolean (True for a call, False for a put). A NaN input gives NaN out.

    Parameters
    ----------
    year_days : float
        Days in a year: ``T = days / year_days``. Positive.
    vol_bounds : list of float
        ``[low, high]``, ``0 < low < high``: the bisection bracket.
    steps : int
        Bisection steps, ``>= 1``.
    price_margin : float
        ``>= 0``: a price must exceed the price at ``low`` and fall short of the price at ``high``
        by more than this to be inverted.

    Raises
    ------
    ValueError
        Any knob that :meth:`problems` refuses.

    Examples
    --------
    Invert a call price and read its probability of ending in the money::

        pricer = Black76Columns(365, [1e-4, 10.0], 80, 1e-12)
        vol = pricer.implied_vol(np.array([True]), np.array([4.2]), np.array([100.0]),
                                 np.array([1.001]), np.array([100.0]), np.array([30.0]))
        pricer.itm_probability(np.array([True]), vol, np.array([100.0]), np.array([1.001]),
                               np.array([100.0]), np.array([30.0]))
    """

    @staticmethod
    def problems(year_days, vol_bounds, steps, price_margin):
        """Return one problem per knob that cannot drive the bisection.

        Parameters
        ----------
        year_days, vol_bounds, steps, price_margin : object
            The declared knobs (see the class).

        Returns
        -------
        list of str
        """
        problems = []
        if not price_ok(year_days):
            problems.append(f"year_days must be a positive number, got {year_days!r}")
        if not (isinstance(vol_bounds, (list, tuple)) and len(vol_bounds) == 2
                and all(price_ok(v) for v in vol_bounds) and vol_bounds[0] < vol_bounds[1]):
            problems.append(f"vol_bounds must be [low, high] with 0 < low < high, got {vol_bounds!r}")
        check_int_param(problems, "steps", steps, ge=1)
        if not (number_ok(price_margin) and price_margin >= 0):
            problems.append(f"price_margin must be a number >= 0, got {price_margin!r}")
        return problems

    def __init__(self, year_days, vol_bounds, steps, price_margin):
        problems = self.problems(year_days, vol_bounds, steps, price_margin)
        if problems:
            raise ValueError("; ".join(problems))
        self.year_days, self.price_margin = year_days, price_margin
        self.vol_bounds, self.steps = (float(vol_bounds[0]), float(vol_bounds[1])), int(steps)

    def years(self, days):
        """Return ``days / year_days`` as float64.

        Parameters
        ----------
        days : array_like
            Days to expiry.

        Returns
        -------
        numpy.ndarray
        """
        import numpy as np

        return np.asarray(days, dtype=np.float64) / self.year_days

    @staticmethod
    def _terms(np, spot, growth, strike):
        """Return ``(F, K, discount)`` as float64 arrays; a zero growth gives an infinite discount, silently."""
        growth = np.asarray(growth, dtype=np.float64)
        with np.errstate(all="ignore"):
            return np.asarray(spot, dtype=np.float64) * growth, np.asarray(strike, dtype=np.float64), 1.0 / growth

    @staticmethod
    def _price(np, ndtr, call, vol, forward, strike, years, discount):
        """Return the Black-76 price at ``vol`` from prepared terms (the bisection's inner step)."""
        sd = vol * np.sqrt(years)
        d1 = np.log(forward / strike) / sd + sd / 2
        d2 = d1 - sd
        return np.where(call, discount * (forward * ndtr(d1) - strike * ndtr(d2)),
                        discount * (strike * ndtr(-d2) - forward * ndtr(-d1)))

    def price(self, call, vol, spot, growth, strike, days):
        """Return Black-76 prices: ``D (F Phi(d1) - K Phi(d2))`` for a call, ``D (K Phi(-d2) - F Phi(-d1))`` for a put.

        Parameters
        ----------
        call : array_like of bool
        vol, spot, growth, strike, days : array_like of float

        Returns
        -------
        numpy.ndarray
            float64; NaN where an input is NaN.
        """
        import numpy as np
        from scipy.special import ndtr

        forward, strike, discount = self._terms(np, spot, growth, strike)
        with np.errstate(all="ignore"):
            return self._price(np, ndtr, np.asarray(call, dtype=bool), np.asarray(vol, dtype=np.float64),
                               forward, strike, self.years(days), discount)

    def implied_vol(self, call, price, spot, growth, strike, days):
        """Return the implied volatility of each price by bisection on the declared bracket.

        Each step prices the midpoint and keeps the half holding the price; the answer is the
        midpoint of the final bracket. A row is defined only where its price is finite and
        ``price(low) + price_margin < price < price(high) - price_margin``; elsewhere NaN.

        Parameters
        ----------
        call : array_like of bool
        price, spot, growth, strike, days : array_like of float

        Returns
        -------
        numpy.ndarray
            float64 volatilities, NaN where undefined.
        """
        import numpy as np
        from scipy.special import ndtr

        call = np.asarray(call, dtype=bool)
        target = np.asarray(price, dtype=np.float64)
        forward, strike, discount = self._terms(np, spot, growth, strike)
        years = self.years(days)
        low, high = np.full(target.shape, self.vol_bounds[0]), np.full(target.shape, self.vol_bounds[1])
        with np.errstate(all="ignore"):
            def at(vol):
                return self._price(np, ndtr, call, vol, forward, strike, years, discount)

            defined = ((target > at(low) + self.price_margin) & (target < at(high) - self.price_margin)
                       & np.isfinite(target))
            for _ in range(self.steps):
                mid = 0.5 * (low + high)
                up = at(mid) < target
                low, high = np.where(up, mid, low), np.where(up, high, mid)
        return np.where(defined, 0.5 * (low + high), np.nan)

    def log_moneyness(self, spot, growth, strike):
        """Return ``ln(K / F)``.

        Parameters
        ----------
        spot, growth, strike : array_like of float

        Returns
        -------
        numpy.ndarray
        """
        import numpy as np

        forward, strike, _ = self._terms(np, spot, growth, strike)
        with np.errstate(all="ignore"):
            return np.log(strike / forward)

    def d2(self, vol, spot, growth, strike, days):
        """Return ``d2 = ln(F/K) / (v sqrt(T)) - v sqrt(T) / 2``.

        Parameters
        ----------
        vol, spot, growth, strike, days : array_like of float

        Returns
        -------
        numpy.ndarray
            NaN where ``vol`` is NaN.
        """
        import numpy as np

        forward, strike, _ = self._terms(np, spot, growth, strike)
        vol, years = np.asarray(vol, dtype=np.float64), self.years(days)
        with np.errstate(all="ignore"):
            return np.log(forward / strike) / (vol * np.sqrt(years)) - vol * np.sqrt(years) / 2

    def itm_probability(self, call, vol, spot, growth, strike, days):
        """Return the flat probability of ending in the money: ``Phi(d2)`` for a call, ``Phi(-d2)`` for a put.

        Parameters
        ----------
        call : array_like of bool
        vol, spot, growth, strike, days : array_like of float

        Returns
        -------
        numpy.ndarray
            NaN where ``vol`` is NaN.
        """
        import numpy as np
        from scipy.special import ndtr

        d2 = self.d2(vol, spot, growth, strike, days)
        return np.where(np.asarray(call, dtype=bool), ndtr(d2), ndtr(-d2))


class SmileSlope:
    """A per-group linear smile: the slope of implied volatility on log-moneyness, and the probability it implies.

    Parameters
    ----------
    min_chain : int
        ``>= 2``: the fewest rows with a volatility a group needs for a slope.
    min_spread : float
        ``>= 0``: a group needs ``sum((k - mean k)^2)`` above this.
    clip : float
        ``0 < clip < 0.5``: a smile probability outside ``(clip, 1 - clip)`` falls back to the flat
        one, and :meth:`logit` clips to ``[clip, 1 - clip]``.

    Raises
    ------
    ValueError
        Any knob that :meth:`problems` refuses.

    Examples
    --------
    One chain of three rows, calls and puts pooled::

        smile = SmileSlope(3, 1e-12, 1e-6)
        slope = smile.slopes(np.array([0, 0, 0]), np.array([-0.1, 0.0, 0.1]), np.array([0.3, 0.25, 0.22]))
        slope   # -> about -0.4 on every row
    """

    @staticmethod
    def problems(min_chain, min_spread, clip):
        """Return one problem per knob that cannot drive the fit.

        Parameters
        ----------
        min_chain, min_spread, clip : object
            The declared knobs (see the class).

        Returns
        -------
        list of str
        """
        problems = []
        check_int_param(problems, "min_chain", min_chain, ge=2)
        if not (number_ok(min_spread) and min_spread >= 0):
            problems.append(f"min_spread must be a number >= 0, got {min_spread!r}")
        if not (number_ok(clip) and 0 < clip < 0.5):
            problems.append(f"clip must be a number with 0 < clip < 0.5, got {clip!r}")
        return problems

    def __init__(self, min_chain, min_spread, clip):
        problems = self.problems(min_chain, min_spread, clip)
        if problems:
            raise ValueError("; ".join(problems))
        self.min_chain, self.min_spread, self.clip = int(min_chain), min_spread, clip

    def slopes(self, groups, log_moneyness, vol):
        """Return each row's group slope ``b = sum(v u) / sum(u u)``, ``u = k - mean(k)``, over rows with a vol.

        Parameters
        ----------
        groups : array_like of int
            Non-negative group codes, one per row.
        log_moneyness : array_like of float
            ``k = ln(K / F)``.
        vol : array_like of float
            Implied volatilities; a NaN row is left out of its group's fit.

        Returns
        -------
        numpy.ndarray
            float64, NaN on every row of a group with fewer than ``min_chain`` fitted rows or whose
            ``sum(u u)`` is not above ``min_spread``.
        """
        import numpy as np

        groups = np.asarray(groups, dtype=np.int64)
        k, vol = np.asarray(log_moneyness, dtype=np.float64), np.asarray(vol, dtype=np.float64)
        if not len(groups):
            return np.empty(0, dtype=np.float64)
        size = int(groups.max()) + 1
        fitted = np.isfinite(vol) & np.isfinite(k)
        with np.errstate(all="ignore"):
            count = np.bincount(groups, fitted.astype(float), size)
            centre = np.bincount(groups, np.where(fitted, k, 0), size) / np.maximum(count, 1)
            u = np.where(fitted, k - centre[groups], 0.0)
            spread = np.bincount(groups, u * u, size)
            slope = np.bincount(groups, np.where(fitted, vol, 0.0) * u, size) / spread
        usable = (count >= self.min_chain) & (spread > self.min_spread)
        return np.where(usable[groups], slope[groups], np.nan)

    def probability(self, call, d2, years, slope, flat):
        """Return ``(probability, fallback)``: the smile probability, or the flat one where it cannot stand.

        Parameters
        ----------
        call : array_like of bool
        d2 : array_like of float
            From the row's own implied volatility (:meth:`Black76Columns.d2`).
        years : array_like of float
            ``T``.
        slope : array_like of float
            From :meth:`slopes`.
        flat : array_like of float
            The flat probability (:meth:`Black76Columns.itm_probability`).

        Returns
        -------
        tuple of numpy.ndarray
            The probability (float64) and the fallback flag (bool): True where the flat value is kept
            because the slope is missing, or the smile probability is not finite or not inside
            ``(clip, 1 - clip)``, or there is no flat value (the probability is then NaN).
        """
        import numpy as np
        from scipy.special import ndtr

        call, d2 = np.asarray(call, dtype=bool), np.asarray(d2, dtype=np.float64)
        years, slope = np.asarray(years, dtype=np.float64), np.asarray(slope, dtype=np.float64)
        flat = np.asarray(flat, dtype=np.float64)
        with np.errstate(all="ignore"):
            density = np.sqrt(years) * np.exp(-d2 * d2 / 2) / np.sqrt(2 * np.pi)
            smile = np.where(call, ndtr(d2) - density * slope, ndtr(-d2) + density * slope)
            fallback = ~(np.isfinite(flat) & np.isfinite(smile) & (smile > self.clip) & (smile < 1 - self.clip))
        return np.where(fallback, flat, smile), fallback

    def logit(self, probability):
        """Return ``ln(p / (1 - p))`` of ``p`` clipped to ``[clip, 1 - clip]``; NaN stays NaN.

        Parameters
        ----------
        probability : array_like of float

        Returns
        -------
        numpy.ndarray
        """
        import numpy as np
        from scipy.special import logit

        return logit(np.clip(np.asarray(probability, dtype=np.float64), self.clip, 1 - self.clip))


class OptionProbabilityColumns(ParquetStreamRows):
    """Add implied volatility, flat and smile exercise probabilities and their logits to every pinned member (role ``data``).

    The sources, the snapshot pin, the member verification and the ``read_bounds`` are
    :class:`~dskit.pipeline.libs.parquet.ParquetStreamRows`'s. Each member is read whole inside its
    bounds, its projected columns renamed to their output names, six columns appended, and written
    as Parquet at its relative path under ``<root>/<identity>``. Rows keep member order. A row
    whose right or price (or any other input) is missing, or whose price cannot be inverted, has
    null in all six columns; nothing is filled.

    Parameters
    ----------
    params : dict
        ``sources`` (required): as :class:`ParquetStreamRows`, without ``where`` and ``iso_fields``.
        ``fields`` (required): ``{"right", "strike", "spot", "growth", "price", "days"}`` -> output
        column names, plus ``"call"`` and ``"put"`` -> the right column's two values (any other
        non-null value refuses the build). ``chain`` (list of str, required): the columns that
        group a member's rows into one smile fit (a null refuses). ``year_days``, ``vol_bounds``,
        ``steps``, ``price_margin`` (required): :class:`Black76Columns`. ``min_chain``,
        ``min_spread``, ``clip`` (required): :class:`SmileSlope`. ``names`` (required):
        ``{"implied_vol", "flat_probability", "smile_probability", "fallback", "flat_logit",
        "smile_logit"}`` -> new column names, none already projected. ``root`` (str, required):
        where outputs are kept.

    Examples
    --------
    Add the columns to every member of one pinned snapshot::

        node = OptionProbabilityColumns("probs", {
            "sources": [{"root": ob, "source": "opts", "stream": "files", "snapshot": pin,
                         "columns": {"d": "d", "e": "e", "cp": "cp", "k": "k", "s": "s", "g": "g",
                                     "mid": "mid", "dte": "dte"},
                         "read_bounds": {"d": {"end_before": "2024-01-01"}, "e": {"end_before": "2024-01-01"}}}],
            "fields": {"right": "cp", "strike": "k", "spot": "s", "growth": "g", "price": "mid",
                       "days": "dte", "call": "C", "put": "P"},
            "chain": ["d", "e"], "year_days": 365, "vol_bounds": [1e-4, 10.0], "steps": 80,
            "price_margin": 1e-12, "min_chain": 3, "min_spread": 1e-12, "clip": 1e-6,
            "names": {"implied_vol": "iv", "flat_probability": "p_flat", "smile_probability": "p_smile",
                      "fallback": "fallback", "flat_logit": "l_flat", "smile_logit": "l_smile"},
            "root": "/data/option-probabilities"})
        out = node.run(ctx, {})
        out["directory"]   # -> "/data/option-probabilities/<identity>"
    """

    role = "data"
    outputs = ("directory", "manifest")

    _PARAMS = ParquetStreamRows._PARAMS + _IDENTITY_KNOBS + ("root",)
    _SOURCE_KEYS = ("root", "source", "stream", "snapshot", "columns", "read_bounds", "include")

    @classmethod
    def validate_params(cls, params):
        """Default-deny the knobs, hold each to its type, and require every source to project the inputs.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per broken knob.
        """
        problems = super().validate_params(params)
        problems += cls._fields_problems(params.get("fields"))
        chain = names_problem("chain", params.get("chain"), False)
        problems += [chain] if chain else []
        problems += cls._names_problems(params.get("names"))
        problems += Black76Columns.problems(*(params.get(knob) for knob in _PRICER_KNOBS))
        problems += SmileSlope.problems(*(params.get(knob) for knob in _SMILE_KNOBS))
        if not isinstance(params.get("root"), str) or not params["root"]:
            problems.append(f"root is required: a non-empty string, got {params.get('root')!r}")
        if not problems:
            problems += cls._projection_problems(params)
        return problems

    @staticmethod
    def _fields_problems(fields):
        """Return a problem unless ``fields`` names six distinct columns and two distinct right values."""
        ok = (isinstance(fields, dict) and set(fields) == {*FIELD_KEYS, *RIGHT_KEYS}
              and all(isinstance(fields[key], str) and fields[key] for key in FIELD_KEYS)
              and len({fields[key] for key in FIELD_KEYS}) == len(FIELD_KEYS)
              and all(isinstance(fields[key], (str, int)) and fields[key] != "" for key in RIGHT_KEYS)
              and fields["call"] != fields["put"])
        return [] if ok else [
            f"fields must map {list(FIELD_KEYS)} to distinct non-empty column names and {list(RIGHT_KEYS)} "
            f"to two distinct values of the right column, got {fields!r}"]

    @staticmethod
    def _names_problems(names):
        """Return a problem unless ``names`` maps every output key to a distinct non-empty column name."""
        ok = (isinstance(names, dict) and set(names) == set(NAME_KEYS)
              and all(isinstance(value, str) and value for value in names.values())
              and len(set(names.values())) == len(NAME_KEYS))
        return [] if ok else [f"names must map {list(NAME_KEYS)} to distinct non-empty column names, got {names!r}"]

    @staticmethod
    def _projection_problems(params):
        """Refuse a source that omits an input column or already projects an output name."""
        problems = []
        needed = [params["fields"][key] for key in FIELD_KEYS] + list(params["chain"])
        for number, source in enumerate(params["sources"]):
            projected = set(source["columns"].values())
            absent = sorted(set(needed) - projected)
            if absent:
                problems.append(f"sources[{number}].columns does not project {absent}")
            taken = sorted(set(params["names"].values()) & projected)
            if taken:
                problems.append(f"sources[{number}]: names {taken} already exist in its projected columns")
        return problems

    def _output_identity(self, snapshots):
        """Return the output identity: the pinned members, each source's projection and bounds, every knob."""
        return value_hash({
            "format": OUTPUT_FORMAT,
            "sources": [{"identity": item, "columns": snap["columns"], "read_bounds": snap["read_bounds"]}
                        for item, snap in zip(self._identity(snapshots), snapshots)],
            **{knob: self.params[knob] for knob in _IDENTITY_KNOBS},
        })

    def run(self, ctx, inputs):
        """Reuse the output this declaration already built, or build it; return its directory.

        Parameters
        ----------
        ctx : NodeContext
            The run frame (unused).
        inputs : dict
            Unused; a data node has no wired input.

        Returns
        -------
        dict
            ``directory`` and ``manifest`` (the parsed ``manifest.json``).

        Raises
        ------
        ValueError
            A source that moved since the fingerprint, a member that fails its digest, two members
            with one relative path, a projected date column no ``read_bounds`` entry covers (refused
            before any member is read), a right value that is neither declared value, a non-numeric
            input column, a null or NaN chain value, no row inside the bounds, or a manifest of
            another identity.
        """
        import fcntl

        pinned = getattr(self, "_pinned", None)
        snapshots = self._snapshots()
        if pinned is not None and self._identity(snapshots) != self._identity(pinned):
            raise ValueError(f"{self.key}: source snapshot changed between fingerprint and run")
        identity = self._output_identity(snapshots)
        root = os.path.abspath(self.params["root"])
        os.makedirs(root, exist_ok=True)
        directory = os.path.join(root, identity)
        with open(directory + ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not os.path.isfile(os.path.join(directory, MANIFEST_NAME)):
                self._build(snapshots, identity, directory)
            with open(os.path.join(directory, MANIFEST_NAME), "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
        if manifest.get("identity") != identity:
            raise ValueError(f"{self.key}: output at {directory} carries another identity")
        self.log.info("option probabilities %s: %d row(s), %d without a vol, %d fallback", directory,
                      manifest["totals"]["rows"], manifest["totals"]["without_vol"], manifest["totals"]["fallback"])
        return {"directory": directory, "manifest": manifest}

    def _build(self, snapshots, identity, directory):
        """Write every member into ``<directory>.pending``, then the manifest, then rename into place."""
        import pyarrow.parquet as pq

        from dskit.pipeline.workflow import path_hash

        members = [(snap, rel, path, digest) for snap in snapshots for rel, path, digest in snap["files"]]
        rels = [rel for _snap, rel, _path, _digest in members]
        twice = sorted({rel for rel in rels if rels.count(rel) > 1})
        if twice:
            raise ValueError(f"{self.key}: member path(s) {twice} occur in more than one source")
        readers = []
        for snap, rel, path, digest in members:
            if os.path.isabs(rel) or os.path.normpath(rel).startswith(os.pardir):
                raise ValueError(f"{self.key}: member path {rel!r} leaves the output directory")
            if not self._verified_bytes_ok(path, digest):
                raise ValueError(f"{self.key}: {rel!r} no longer matches manifest sha256 {digest}")
            reader = DateBoundedParquet(path, list(snap["columns"]), snap["read_bounds"])
            unbounded = reader.unbounded_dates()
            if unbounded:
                raise ValueError(f"{self.key}: {rel!r} projects date column(s) {unbounded} that no read_bounds "
                                 "entry covers; bound them or leave them out of columns")
            readers.append((snap, rel, reader))
        pricer = Black76Columns(*(self.params[knob] for knob in _PRICER_KNOBS))
        smile = SmileSlope(*(self.params[knob] for knob in _SMILE_KNOBS))
        pending = directory + ".pending"
        shutil.rmtree(pending, ignore_errors=True)
        os.makedirs(pending)
        try:
            counts = {}
            for snap, rel, reader in readers:
                table, count = self._member(snap, rel, reader, pricer, smile)
                target = os.path.join(pending, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                pq.write_table(table, target)
                counts[rel] = dict(count, sha256=path_hash(target))
            if not sum(count["rows"] for count in counts.values()):
                raise ValueError(f"{self.key}: no row survives the bounds")
            manifest = {
                "format": OUTPUT_FORMAT,
                "identity": identity,
                "sources": self._identity(snapshots),
                "params": {knob: self.params[knob] for knob in self._PARAMS},
                "members": counts,
                "totals": {key: sum(count[key] for count in counts.values())
                           for key in ("rows", "without_vol", "fallback")},
            }
            atomic_write(os.path.join(pending, MANIFEST_NAME),
                         json.dumps(manifest, sort_keys=True, indent=1).encode("utf-8"))
            os.replace(pending, directory)
        except BaseException:
            shutil.rmtree(pending, ignore_errors=True)
            raise

    def _member(self, snap, rel, reader, pricer, smile):
        """Return one member's bounded rows (read through ``reader``) with the six columns appended, and its counts."""
        import numpy as np
        import pyarrow as pa

        columns = snap["columns"]
        table = reader.read()
        table = table.select(list(columns)).rename_columns(list(columns.values()))
        where = f"{self.key}: {rel!r}"
        fields = self.params["fields"]
        call, known = self._rights(table.column(fields["right"]), fields["right"], where)
        spot, growth, strike, price, days = (self._floats(table.column(fields[key]), fields[key], where)
                                             for key in ("spot", "growth", "strike", "price", "days"))
        vol = pricer.implied_vol(call, np.where(known, price, np.nan), spot, growth, strike, days)
        flat = pricer.itm_probability(call, vol, spot, growth, strike, days)
        slope = smile.slopes(self._groups(table, where), pricer.log_moneyness(spot, growth, strike), vol)
        prob, fallback = smile.probability(call, pricer.d2(vol, spot, growth, strike, days), pricer.years(days),
                                           slope, flat)
        undefined = ~np.isfinite(vol)
        values = {"implied_vol": vol, "flat_probability": flat, "smile_probability": prob, "fallback": fallback,
                  "flat_logit": smile.logit(flat), "smile_logit": smile.logit(prob)}
        for key in NAME_KEYS:
            kind = pa.bool_() if key == "fallback" else pa.float64()
            table = table.append_column(self.params["names"][key], pa.array(values[key], type=kind, mask=undefined))
        count = {"rows": table.num_rows, "without_vol": int(undefined.sum()),
                 "fallback": int((fallback & ~undefined).sum())}
        return table, count

    def _rights(self, column, name, where):
        """Return ``(call, known)`` boolean arrays; a non-null value that is neither declared value refuses."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        column = column.combine_chunks()
        if pa.types.is_dictionary(column.type):
            column = column.dictionary_decode()
        masks = []
        for key in RIGHT_KEYS:
            value = self.params["fields"][key]
            try:
                same = pc.equal(column, pa.scalar(value, type=column.type))
            except (pa.ArrowException, TypeError, ValueError):
                raise ValueError(f"{where}: right column {name!r} of type {column.type} cannot hold the {key} value "
                                 f"{value!r}") from None
            masks.append(np.asarray(pc.fill_null(same, False).to_numpy(zero_copy_only=False), dtype=bool))
        call, put = masks
        stray = ~column.is_null().to_numpy(zero_copy_only=False) & ~call & ~put
        if stray.any():
            raise ValueError(f"{where}: right column {name!r} holds {int(stray.sum())} value(s) that are neither the "
                             f"call value {self.params['fields']['call']!r} nor the put value "
                             f"{self.params['fields']['put']!r}")
        return call, call | put

    @staticmethod
    def _floats(column, name, where):
        """Return an integer or float column as float64, a null as NaN; another type refuses."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        if not (pa.types.is_integer(column.type) or pa.types.is_floating(column.type)):
            raise ValueError(f"{where}: column {name!r} has type {column.type}, expected an integer or float column")
        missing = column.is_null().to_numpy(zero_copy_only=False)
        values = pc.fill_null(pc.cast(column, pa.float64()), 0.0).to_numpy(zero_copy_only=False)
        return np.where(missing, np.nan, values)

    def _groups(self, table, where):
        """Return each row's chain code (0..G-1) from the ``chain`` columns (floats exactly); a null or NaN refuses."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc

        if not table.num_rows:
            return np.zeros(0, dtype=np.int64)
        codes = []
        for name in self.params["chain"]:
            column = table.column(name).combine_chunks()
            if column.null_count:
                raise ValueError(f"{where}: chain column {name!r} holds {column.null_count} null(s)")
            if pa.types.is_dictionary(column.type):
                column = column.dictionary_decode()
            if pa.types.is_floating(column.type):
                nans = pc.sum(pc.is_nan(column)).as_py()
                if nans:
                    raise ValueError(f"{where}: chain column {name!r} holds {nans} NaN(s)")
            codes.append(pc.dictionary_encode(column).indices.to_numpy(zero_copy_only=False))
        return np.unique(np.stack(codes, axis=1), axis=0, return_inverse=True)[1].reshape(-1)
