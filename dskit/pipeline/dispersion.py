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
exactly one index row and at least one member, and a weight (>= 0) or vol (>= 0) that is not a usable number. The
formula assumes nothing about the source of the vols or the weights; the caller declares both.

:class:`DispersionCostBreakEven` screens the trade on a declared top-K basket: its all-in cost in
correlation points through ``d sigma_I^2 / d rho``, its tracking error, and a ``reject`` when the
premium's upper bound is below break-even. It reuses the quote rules of
:func:`~dskit.pipeline.digital_bounds.quote_problems` and the hedge cost of
:meth:`~dskit.pipeline.option_exposure.StaticDeltaHedge.carry_costs`; it adds two refusals,
``quote_invalid`` and ``variance_negative``. Import cost: stdlib only.
"""

import math

from dskit.pipeline.base import ConfigError
from dskit.pipeline.binary_curve import name_ok
from dskit.pipeline.digital_bounds import quote_problems
from dskit.pipeline.node import Node, check_int_param, check_number_param, reject_unknown_params
from dskit.pipeline.option_exposure import StaticDeltaHedge
from dskit.pipeline.records import number_ok

__all__ = ["ImpliedCorrelation", "DispersionCostBreakEven", "REFUSALS", "DEFAULT_WEIGHT_TOLERANCE",
           "CORRELATION_POINT", "OUTPUT_FIELDS"]

#: How far the weights of one group may sum from one before they are refused.
DEFAULT_WEIGHT_TOLERANCE = 1e-9
#: Stable refusal codes; each starts its message.
WEIGHTS_NOT_ONE, ZERO_DENOMINATOR, EXPIRY_MISMATCH = "weights_not_one", "zero_denominator", "expiry_mismatch"
GROUP_INCOMPLETE, VALUE_INVALID = "group_incomplete", "value_invalid"
QUOTE_INVALID, VARIANCE_NEGATIVE = "quote_invalid", "variance_negative"
REFUSALS = (WEIGHTS_NOT_ONE, ZERO_DENOMINATOR, EXPIRY_MISMATCH, GROUP_INCOMPLETE, VALUE_INVALID, QUOTE_INVALID,
            VARIANCE_NEGATIVE)
#: One correlation point, in correlation units: the unit of break-even and of the premium bound.
CORRELATION_POINT = 0.01
#: The columns :class:`DispersionCostBreakEven` adds after the implied correlation.
OUTPUT_FIELDS = ("all_in_cost", "breakeven_correlation_points", "tracking_error", "reject")
#: The sides a leg trades; the members trade the side the index does not.
_SIDES = ("sell", "buy")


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
            if not number_ok(w) or w < 0:
                _refuse(VALUE_INVALID, f"weight must be a number >= 0, got {w!r}")
        total = math.fsum(weights)
        if abs(total - 1.0) > weight_tolerance:
            _refuse(WEIGHTS_NOT_ONE, f"weights sum to {total!r}, not 1 within {weight_tolerance!r}")
        own, cross = cls._moments(weights, vols)
        if cross == 0:
            _refuse(ZERO_DENOMINATOR, f"no weighted pair has a nonzero vol product ({len(weights)} member(s))")
        return (index_vol * index_vol - own) / cross

    @staticmethod
    def _moments(weights, vols):
        """Return ``(sum w^2 sigma^2, 2 sum_{i<j} w_i w_j sigma_i sigma_j)``; the second is d sigma^2 / d rho."""
        scaled = [w * v for w, v in zip(weights, vols)]
        pairs, before = [], 0.0
        for a in scaled:
            pairs.append(a * before)
            before += a
        return math.fsum(a * a for a in scaled), 2.0 * math.fsum(pairs)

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
        """Return the row's group key, refusing a row that lacks a group column."""
        missing = [name for name in self.params["group_fields"] if name not in row]
        if missing:
            _refuse(GROUP_INCOMPLETE, f"a row lacks the group column(s) {missing}")
        return tuple(row[name] for name in self.params["group_fields"])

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



class DispersionCostBreakEven(ImpliedCorrelation):
    """Screen a dispersion trade: its all-in cost as correlation points, against a premium (role ``transform``).

    Per group, the basket is the ``basket_size`` members of largest weight (ties keep input order),
    renormalized to sum to one. Every traded leg (the index and each basket member) costs its
    half-spread ``(ask - bid) / 2 x contracts x multiplier``, ``fee_per_contract x contracts`` and its
    delta hedge, :meth:`~dskit.pipeline.option_exposure.StaticDeltaHedge.carry_costs` of the leg's held
    hedge shares at its spot (ex ante: settled at the same spot, held ``days``). A quote must fill its
    contracts on its side under :func:`~dskit.pipeline.digital_bounds.quote_problems`: the index trades
    ``index_side`` and every member the other side. The total, divided by the index row's variance
    notional (dollars per unit of index variance), becomes correlation through
    ``d sigma_I^2 / d rho = 2 sum_{i<j} w_i w_j sigma_i sigma_j`` on the full declared weights::

        breakeven_correlation_points = all_in_cost / variance_notional / (d sigma_I^2 / d rho) / 0.01

    ``tracking_error`` is the vol of the basket's return less the index's at the implied correlation,
    ``sqrt(d' Sigma d)`` with ``d`` the basket's weights less the index's. ``reject`` is true when the
    index row's premium upper bound (correlation points) is below break-even. No optimizer: the basket
    is declared by its size, never searched.

    Parameters
    ----------
    params : dict
        :class:`ImpliedCorrelation`'s, plus, all REQUIRED: ``basket_size`` (int >= 1); the leg columns
        ``bid_field``, ``ask_field``, ``bid_size_field``, ``ask_size_field``, ``contracts_field`` (an
        int >= 1), ``hedge_shares_field`` (held shares, negative = short) and ``spot_field``; the index
        columns ``days_field``, ``variance_notional_field`` (> 0) and ``premium_upper_field``;
        ``index_side`` (``"sell"`` or ``"buy"``), ``multiplier`` (> 0), ``fee_per_contract`` (>= 0) and
        :class:`~dskit.pipeline.option_exposure.StaticDeltaHedge`'s three hedge knobs.

    Examples
    --------
    Sell the index and buy its two heaviest names out of three::

        node = DispersionCostBreakEven("screen", {
            "group_fields": ["date"], "weight_field": "w", "vol_field": "iv", "expiry_field": "exp",
            "correlation_field": "rho", "basket_size": 2, "bid_field": "bid", "ask_field": "ask",
            "bid_size_field": "bsz", "ask_size_field": "asz", "contracts_field": "n",
            "hedge_shares_field": "hedge", "spot_field": "spot", "days_field": "days",
            "variance_notional_field": "vn", "premium_upper_field": "prem_hi", "index_side": "sell",
            "multiplier": 100, "fee_per_contract": 0.5, "hedge_fee_per_share": 0.01,
            "hedge_half_spread_bps": 10.0, "hedge_borrow_rate": 0.05})
        out = node.run(None, {"records": members, "index": [index_row]})["records"]
        # -> [{"date": ..., "exp": ..., "rho": ..., "all_in_cost": ..., "breakeven_correlation_points": ...,
        #      "tracking_error": ..., "reject": ...}]
    """

    _LEG_COLUMNS = ("bid_field", "ask_field", "bid_size_field", "ask_size_field", "contracts_field",
                    "hedge_shares_field", "spot_field")
    _INDEX_COLUMNS = ("days_field", "variance_notional_field", "premium_upper_field")
    _COLUMNS = (*ImpliedCorrelation._COLUMNS, *_LEG_COLUMNS, *_INDEX_COLUMNS)
    _HEDGE_PARAMS = StaticDeltaHedge._PARAMS
    _PARAMS = (*ImpliedCorrelation._PARAMS, *_LEG_COLUMNS, *_INDEX_COLUMNS, "basket_size", "index_side",
               "multiplier", "fee_per_contract", *_HEDGE_PARAMS)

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
            :class:`ImpliedCorrelation`'s problems, plus one per unusable screen or hedge knob.
        """
        problems = super().validate_params(params)
        groups = params.get("group_fields")
        taken = [*(groups if isinstance(groups, list) else ()), params.get("expiry_field"),
                 params.get("correlation_field")]
        clashes = sorted({name for name in taken if name in OUTPUT_FIELDS})
        if clashes:
            problems.append(f"group, expiry or correlation_field column(s) {clashes} would overwrite an output column")
        check_int_param(problems, "basket_size", params.get("basket_size"), ge=1)
        if params.get("index_side") not in _SIDES:
            problems.append(f"index_side is required: one of {_SIDES}, got {params.get('index_side')!r}")
        multiplier = params.get("multiplier")
        if not number_ok(multiplier) or multiplier <= 0:
            problems.append(f"multiplier is required: a number > 0, got {multiplier!r}")
        check_number_param(problems, "fee_per_contract", params.get("fee_per_contract"), lower=0.0, upper=math.inf)
        problems.extend(StaticDeltaHedge.validate_params({k: params[k] for k in cls._HEDGE_PARAMS if k in params}))
        return problems

    def _basket(self, members):
        """Return the top ``basket_size`` members and their renormalized weights, by member position."""
        p = self.params
        size = int(p["basket_size"])
        if size > len(members):
            _refuse(GROUP_INCOMPLETE, f"basket_size {size} exceeds the group's {len(members)} member(s)")
        top = sorted(range(len(members)), key=lambda i: -members[i][p["weight_field"]])[:size]
        total = math.fsum(members[i][p["weight_field"]] for i in top)
        if not total > 0:
            _refuse(VALUE_INVALID, f"the basket's weights sum to {total!r}, not above 0")
        return {i: members[i][p["weight_field"]] / total for i in top}

    def _leg_cost(self, row, side, days, hedge):
        """Return one leg's half-spread, fee and hedge cost, refusing a quote that cannot fill."""
        p = self.params
        bid, ask, count = row.get(p["bid_field"]), row.get(p["ask_field"]), row.get(p["contracts_field"])
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            _refuse(VALUE_INVALID, f"contracts must be an int >= 1, got {count!r}")
        problems = quote_problems(bid, ask, row.get(p["bid_size_field"]), row.get(p["ask_size_field"]), count,
                                  side)
        if problems:
            _refuse(QUOTE_INVALID, f"a {side} leg cannot fill: {'; '.join(problems)}")
        try:
            carry = hedge.carry_costs(row.get(p["hedge_shares_field"]), row.get(p["spot_field"]),
                                      row.get(p["spot_field"]), days)
        except ValueError as exc:
            _refuse(VALUE_INVALID, f"hedge: {exc}")
        return math.fsum(((ask - bid) / 2 * count * p["multiplier"], p["fee_per_contract"] * count,
                          carry["trade_costs"], carry["borrow"]))

    def _index_number(self, index_row, name, positive):
        """Return the index row's ``name`` column, refusing a non-number (or a non-positive one)."""
        value = index_row.get(self.params[name])
        if not number_ok(value) or (positive and value <= 0):
            _refuse(VALUE_INVALID, f"{self.params[name]} must be a number{' > 0' if positive else ''}, got {value!r}")
        return value

    def _row(self, key, index_row, members):
        """Return the output row of one group: the implied correlation, then the screen."""
        p = self.params
        row = super()._row(key, index_row, members)
        rho = row[p["correlation_field"]]
        notional = self._index_number(index_row, "variance_notional_field", True)
        premium = self._index_number(index_row, "premium_upper_field", False)
        hedge = StaticDeltaHedge({k: p[k] for k in self._HEDGE_PARAMS})
        days = index_row.get(p["days_field"])
        member_side = _SIDES[1 - _SIDES.index(p["index_side"])]
        basket = self._basket(members)
        cost = math.fsum([self._leg_cost(index_row, p["index_side"], days, hedge),
                          *(self._leg_cost(members[i], member_side, days, hedge) for i in basket)])
        weights = [m[p["weight_field"]] for m in members]
        vols = [m[p["vol_field"]] for m in members]
        _, slope = self._moments(weights, vols)
        own, cross = self._moments([basket.get(i, 0.0) - w for i, w in enumerate(weights)], vols)
        variance = own + rho * cross
        if variance < 0:
            _refuse(VARIANCE_NEGATIVE, f"group {key!r}: implied correlation {rho!r} gives a tracking variance "
                                       f"{variance!r} below 0")
        points = cost / notional / slope / CORRELATION_POINT
        return {**row, "all_in_cost": cost, "breakeven_correlation_points": points,
                "tracking_error": math.sqrt(variance), "reject": premium < points}
