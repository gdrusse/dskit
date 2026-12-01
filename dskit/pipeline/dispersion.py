"""Dispersion screen: the correlation an index's implied variance implies over its members (ADR-0340).

An index of members with weights ``w_i`` and vols ``sigma_i`` has variance
``sigma_I^2 = sum_i w_i^2 sigma_i^2 + rho * 2 sum_{i<j} w_i w_j sigma_i sigma_j`` when every pair shares
one correlation ``rho``. Read backwards from the index's implied vol, that is the implied correlation::

    rho = (sigma_I^2 - sum_i w_i^2 sigma_i^2) / (2 sum_{i<j} w_i w_j sigma_i sigma_j)

:class:`ImpliedCorrelation` is the one owner of that formula, on any declared weights. Its equal-weight
closed form (``w_i = 1/n``, written through the vol sum ``S1`` and the variance sum ``S2``) is the
``ComputeFields`` expression :meth:`ImpliedCorrelation.equal_weight_expression`, which a graph builder
embeds instead of restating the algebra.

Refusals are :class:`~dskit.pipeline.base.ConfigError` whose message starts with a stable code from
:data:`REFUSALS`: weights that do not sum to one (within ``weight_tolerance``), a zero denominator (one
member, or a zero vol in every pair), members or the index on different expiries, a group without
exactly one index row and at least one member, and a weight or vol that is not a usable number. The
formula assumes nothing about the source of the vols or the weights; the caller declares both.
Import cost: stdlib only.
"""

import math

from dskit.pipeline.base import ConfigError
from dskit.pipeline.binary_curve import name_ok
from dskit.pipeline.node import Node, reject_unknown_params
from dskit.pipeline.records import number_ok

__all__ = ["ImpliedCorrelation", "REFUSALS", "DEFAULT_WEIGHT_TOLERANCE"]

#: How far the weights of one group may sum from one before they are refused.
DEFAULT_WEIGHT_TOLERANCE = 1e-9
#: Stable refusal codes; each starts its message.
WEIGHTS_NOT_ONE, ZERO_DENOMINATOR, EXPIRY_MISMATCH = "weights_not_one", "zero_denominator", "expiry_mismatch"
GROUP_INCOMPLETE, VALUE_INVALID = "group_incomplete", "value_invalid"
REFUSALS = (WEIGHTS_NOT_ONE, ZERO_DENOMINATOR, EXPIRY_MISMATCH, GROUP_INCOMPLETE, VALUE_INVALID)


def _refuse(code, message):
    """Raise the stable refusal ``code`` with ``message``."""
    raise ConfigError([f"{code}: {message}"])


def _op(op, *args):
    """Return the ``ComputeFields`` operation node ``op`` over ``args``."""
    return {"op": op, "args": list(args)}


class ImpliedCorrelation(Node):
    """Add the implied correlation of each group's index over its weighted members (role ``transform``).

    Inputs: ``records``, one row per member (the group columns, a weight, a vol and an expiry), and
    ``index``, exactly one row per group (the group columns, the index vol under ``vol_field`` and the
    expiry). Output: ``records``, one row per index row in input order, carrying the group columns,
    ``expiry_field`` and ``correlation_field``. The formula and refusals are in the module docstring.

    Parameters
    ----------
    params : dict
        REQUIRED: ``group_fields`` (a non-empty list of distinct column names, e.g. the date),
        ``weight_field``, ``vol_field`` and ``expiry_field`` (column names), and
        ``correlation_field`` (the output column, distinct from the group and expiry columns).
        OPTIONAL: ``weight_tolerance`` (a number >= 0, default :data:`DEFAULT_WEIGHT_TOLERANCE`).

    Examples
    --------
    Two equal-weight members with vols 0.2 and 0.4 under an index vol of 0.27::

        node = ImpliedCorrelation("rho", {"group_fields": ["date"], "weight_field": "w",
                                          "vol_field": "iv", "expiry_field": "exp",
                                          "correlation_field": "rho"})
        members = [{"date": "d", "w": 0.5, "iv": 0.2, "exp": "e"},
                   {"date": "d", "w": 0.5, "iv": 0.4, "exp": "e"}]
        out = node.run(None, {"records": members, "index": [{"date": "d", "iv": 0.27, "exp": "e"}]})
        # -> [{"date": "d", "exp": "e", "rho": 0.5725}]
    """

    role = "transform"
    outputs = ("records",)
    _COLUMNS = ("weight_field", "vol_field", "expiry_field", "correlation_field")
    _PARAMS = ("group_fields", *_COLUMNS, "weight_tolerance")

    @classmethod
    def validate_params(cls, params):
        """List problems with ``params``, empty when none.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            One problem per unknown, missing or unusable knob.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        groups = params.get("group_fields")
        if (not isinstance(groups, list) or not groups or not all(name_ok(g) for g in groups)
                or len(set(groups)) != len(groups)):
            problems.append(f"group_fields is required: a non-empty list of distinct column names, got {groups!r}")
        for name in cls._COLUMNS:
            if not name_ok(params.get(name)):
                problems.append(f"{name} is required: a non-empty string, got {params.get(name)!r}")
        out = params.get("correlation_field")
        taken = [*(groups if isinstance(groups, list) else ()), params.get("expiry_field")]
        if name_ok(out) and out in taken:
            problems.append(f"correlation_field {out!r} would overwrite a group or expiry column")
        if "weight_tolerance" in params:
            tol = params["weight_tolerance"]
            if not number_ok(tol) or tol < 0:
                problems.append(f"weight_tolerance must be a number >= 0, got {tol!r}")
        return problems

    @classmethod
    def correlation(cls, index_vol, weights, vols, weight_tolerance=DEFAULT_WEIGHT_TOLERANCE):
        """Return the correlation an index vol implies over weighted members.

        Parameters
        ----------
        index_vol : float
            The index vol ``sigma_I`` (>= 0).
        weights : sequence of float
            The members' weights; they must sum to one within ``weight_tolerance``.
        vols : sequence of float
            The members' vols (>= 0), in the order of ``weights``.
        weight_tolerance : float
            How far the weights may sum from one.

        Returns
        -------
        float
            ``(sigma_I^2 - sum w^2 sigma^2) / (2 sum_{i<j} w_i w_j sigma_i sigma_j)``.

        Raises
        ------
        ConfigError
            ``value_invalid``, ``weights_not_one`` or ``zero_denominator``.
        """
        if len(weights) != len(vols):
            _refuse(VALUE_INVALID, f"{len(weights)} weight(s) for {len(vols)} vol(s)")
        for name, value in (("index vol", index_vol), *(("vol", v) for v in vols)):
            if not number_ok(value) or value < 0:
                _refuse(VALUE_INVALID, f"{name} must be a number >= 0, got {value!r}")
        for w in weights:
            if not number_ok(w):
                _refuse(VALUE_INVALID, f"weight must be a number, got {w!r}")
        total = math.fsum(weights)
        if abs(total - 1.0) > weight_tolerance:
            _refuse(WEIGHTS_NOT_ONE, f"weights sum to {total!r}, not 1 within {weight_tolerance!r}")
        scaled = [w * v for w, v in zip(weights, vols)]
        own = math.fsum(a * a for a in scaled)
        pairs, before = [], 0.0
        for a in scaled:
            pairs.append(a * before)
            before += a
        cross = 2.0 * math.fsum(pairs)
        if cross == 0:
            _refuse(ZERO_DENOMINATOR, f"no weighted pair has a nonzero vol product ({len(scaled)} member(s))")
        return (index_vol * index_vol - own) / cross

    @staticmethod
    def equal_weight_expression(index_vol, count, vol_sum, var_sum):
        """Return the equal-weight implied correlation as one ``ComputeFields`` expression.

        At ``w_i = 1/n`` the formula is ``(sigma_I^2 - S2/n^2) / ((S1^2 - S2)/n^2)`` with ``S1`` the
        sum of the vols and ``S2`` the sum of their squares.

        Parameters
        ----------
        index_vol, count, vol_sum, var_sum : dict
            ``ComputeFields`` expressions for ``sigma_I``, ``n``, ``S1`` and ``S2``.

        Returns
        -------
        dict
            The expression ``{"op": "div", "args": [...]}``.
        """
        n2 = _op("mul", count, count)
        cross = _op("div", _op("sub", _op("mul", vol_sum, vol_sum), var_sum), n2)
        return _op("div", _op("sub", _op("mul", index_vol, index_vol), _op("div", var_sum, n2)), cross)

    def _key(self, row):
        """Return the row's group key."""
        return tuple(row.get(name) for name in self.params["group_fields"])

    def _index_rows(self, rows):
        """Return the index rows by group key, refusing a repeated group."""
        by_key = {}
        for row in rows:
            key = self._key(row)
            if key in by_key:
                _refuse(GROUP_INCOMPLETE, f"group {key!r} has more than one index row")
            by_key[key] = row
        return by_key

    def _row(self, key, index_row, members):
        """Return the output row of one group."""
        p = self.params
        expiries = {index_row.get(p["expiry_field"])} | {m.get(p["expiry_field"]) for m in members}
        if len(expiries) != 1:
            _refuse(EXPIRY_MISMATCH, f"group {key!r} spans expiries {sorted(map(repr, expiries))}")
        rho = self.correlation(index_row.get(p["vol_field"]), [m.get(p["weight_field"]) for m in members],
                               [m.get(p["vol_field"]) for m in members],
                               p.get("weight_tolerance", DEFAULT_WEIGHT_TOLERANCE))
        return {**dict(zip(p["group_fields"], key)), p["expiry_field"]: expiries.pop(), p["correlation_field"]: rho}

    def run(self, ctx, inputs):
        """Compute each group's implied correlation.

        Parameters
        ----------
        ctx : NodeContext
            Unused.
        inputs : dict
            ``records``: the member rows; ``index``: one index row per group.

        Returns
        -------
        dict
            ``{"records": [...]}``, one new row per index row, in index order.

        Raises
        ------
        ConfigError
            A code from :data:`REFUSALS`.
        """
        index = self._index_rows(inputs["index"])
        members = {}
        for row in inputs["records"]:
            members.setdefault(self._key(row), []).append(row)
        unmatched = sorted(map(repr, set(index) ^ set(members)))
        if unmatched:
            _refuse(GROUP_INCOMPLETE, f"group(s) {unmatched} lack an index row or a member")
        records = [self._row(key, row, members[key]) for key, row in index.items()]
        self.log.info("implied correlation for %d group(s)", len(records))
        return {"records": records}
