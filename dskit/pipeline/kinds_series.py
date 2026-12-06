"""StampSeriesStats: a stamped value stream reduced to one series per group, then tested — by import path.

Several studies end the same way: rows of ``(stamp, value)`` (a trade's return at its open date, an
event's P&L on its date, one date's premium) become a TIME SERIES whose mean, Newey-West t, Sharpe ratio
and bootstrap interval are the finding. :class:`StampSeriesStats` is that last step, so a document does not
need a node per statistic and a result cannot be computed on a differently-bucketed series than the one
reported.

**The series.** Rows are optionally split into groups (``by``: the group is the tuple of those fields'
values; the whole stream is always the group ``all``). Within a group, rows that fall in one ``bucket`` (a
day, an ISO week or a calendar month of the stamp) are first REDUCED to one value (``bucket_agg``: ``mean``,
equal weight, or ``sum``): this is the clustering step, so ten events in one week count as one observation of
that week and a daily P&L becomes a monthly one. The bucket's stamp is its earliest date. A row whose value
is not a finite number is dropped and counted; a missing or non-ISO stamp refuses by row index.

**The statistics** of a group's stamp-ordered series: the mean and the one-sided Newey-West statistics of
:func:`~dskit.pipeline.kinds_stats.series_statistics` (``lags`` or the Diebold-Mariano rule over
``h_steps``, with its band-spans-the-series guard), fewer than ``min_stamps`` stamps withholding the HAC
numbers, the per-period Sharpe ratio (never annualised on its own; with ``periods_per_year`` the annualised
one is ``sharpe * sqrt(periods_per_year)``) beside the analytic Mertens standard error of
:func:`~dskit.pipeline.stats.sharpe_ratio`, and with ``bootstrap`` the calendar-block percentile interval of
the mean and of the annualised Sharpe ratio. ``hurdle`` states a Sharpe the interval's lower bound must clear:
``passes`` is true only when the bootstrap is supported and ``lo > hurdle``.

**A contrast** (``contrast``: the field, the ``plus`` and ``minus`` values, ``paired``) compares two groups of
that field. ``paired`` takes the difference of the two bucket series on the stamps both have (unmatched stamps
are counted) and tests it like any series; unpaired it is the difference of the two groups' means with the
square root of the sum of the two Newey-West variances, a difference of independent series. A side with no usable row
leaves the contrast empty (``mean`` null, ``hac_withheld`` naming the side), never a refusal that would lose the run.

**The ratio statistic** (``exposure_field``, ADR-0265 Amendment 6). A row may carry an exposure beside its
value (a week's profit and the positions that earned it). Both are summed per bucket, and the group statistic is
the ratio of :func:`~dskit.pipeline.stats.newey_west_ratio`: ``sum(value) / sum(exposure)``, residuals
``value - ratio * exposure``, a Bartlett standard error over ``lags``. Every group then lies on ONE grid, the
sorted union of the buckets any usable row falls in: a bucket in which a group has no row holds value 0 and
exposure 0, so a lag counts grid buckets, not the group's own rows. A row with a non-numeric exposure or value in
any declared field is dropped for every field. Groups are ordered by the tuple of their ``by`` values read as
text (``"10"`` before ``"9"``), and two groups whose values print alike refuse. ``value_field`` may then be a list: every
group is tested once per field (the two sides of one position), the fields sharing the group's exposure. In
this mode ``bucket_agg`` is ``sum``, ``lags`` is declared, sums are taken in row order, and the Sharpe,
interval, hurdle and contrast knobs are refused.

**A family** (``family``: ``alpha`` and optional ``corrections``, the keys of ``CrossSectionIC``) decides every
``by`` group of every value field at once through :func:`~dskit.pipeline.kinds_stats.family_decisions`; the
group ``all`` is never a member. The p-value a member enters with comes from the hook
:meth:`StampSeriesStats._test_p_values` (here the one-sided normal ``p_value``; a tier-2 subclass substitutes a
resampled one), and a withheld statistic stays in the family at ``p = 1``. The output ``tests`` then holds one
row per member, in family order: the fields in declared order, then the groups by their ``by`` values.

Import cost: stdlib and the pipeline core only. Wired by import path
(``dskit.pipeline.kinds_series:StampSeriesStats``); :data:`NODE_KINDS` is empty and nothing registers.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Mapping
from datetime import date

from dskit.pipeline.document import is_node_ref
from dskit.pipeline.kinds_stats import (
    block_bootstrap_interval,
    corrections_problems,
    family_decisions,
    iso_date,
    series_statistics,
)
from dskit.pipeline.node import Node, check_int_param, reject_unknown_params
from dskit.pipeline.records import number_ok
from dskit.pipeline.stats import (
    CalendarBlockBootstrap,
    EdgePaddedCalendarBlockBootstrap,
    newey_west_ratio,
    sharpe_ratio,
)

__all__ = ["BUCKETS", "BUCKET_AGGS", "NODE_KINDS", "StampSeriesStats"]

NODE_KINDS = ()
#: The calendar bucket a stamp falls in.
BUCKETS = ("day", "week", "month")
#: How the rows of one bucket reduce to its value.
BUCKET_AGGS = ("mean", "sum")
_ALL = "all"
_BOOTSTRAP_KEYS = ("block_days", "replicates", "seed", "level")
_CONTRAST_KEYS = ("field", "plus", "minus", "paired")
_FAMILY_KEYS = ("alpha", "corrections")
#: What the ratio statistic leaves undefined, so a document that declares both is refused.
_NOT_WITH_EXPOSURE = ("periods_per_year", "h_steps", "min_stamps", "bootstrap", "hurdle", "contrast")
#: The prefix of a ``tests`` row's decision fields, one per correction.
_REJECTED = "rejected_"


def _bucket_key(stamp_date, bucket):
    """The key rows share when they fall in one bucket."""
    if bucket == "day":
        return stamp_date
    if bucket == "week":
        return stamp_date.isocalendar()[:2]
    return (stamp_date.year, stamp_date.month)


def _annual_sharpe(factor):
    """The bootstrap statistic: the annualised Sharpe ratio of a resample, ``None`` without variance."""
    def take(sample):
        n = len(sample)
        if n < 2:
            return None
        mean = math.fsum(sample) / n
        var = math.fsum((x - mean) ** 2 for x in sample) / (n - 1)
        return None if var <= 0.0 else mean / math.sqrt(var) * factor
    return take


class StampSeriesStats(Node):
    """Reduce stamped values to per-group series and test them — by import path (role ``transform``).

    See the module docstring for the series, the statistics and the contrast.

    Outputs
    -------
    ``summary``
        ``stage``, ``rows_in``, ``dropped`` (by reason), ``groups`` (per group name: ``n_rows``,
        ``n_stamps``, ``mean``, ``sd``, ``se``, ``t``, ``p_value``, ``lags``, ``frac_pos``,
        ``hac_withheld``, ``sharpe``, ``sharpe_annualized``, ``sharpe_analytic`` and, when declared,
        ``ci`` / ``sharpe_ci`` / ``hurdle``) and ``contrast`` (null when undeclared).
    ``records``
        One row per group and bucket in stamp order: ``group``, ``stamp``, ``value``, ``n_rows``. With
        ``exposure_field``: ``group``, ``stamp``, ``n_rows``, ``exposure`` and one key per value field, for the
        buckets the group has rows in.
    ``tests``
        Empty without ``family``. With it, one row per family member: the ``by`` fields, ``group``,
        ``value_field``, the member's statistics (:attr:`_TEST_FIELDS`), ``p_family`` (the p-value it entered
        with, null when withheld) and ``rejected_<correction>`` per correction.

    Parameters
    ----------
    params : dict
        REQUIRED ``stamp_field`` (ISO dates) and ``value_field``. Optional: ``by`` (non-empty list of
        distinct row fields), ``bucket`` (``day`` default, ``week``, ``month``), ``bucket_agg`` (``mean``
        default, ``sum``), ``periods_per_year`` (number > 0), ``lags`` (int >= 0 or null), ``h_steps`` (int
        >= 1, default 1), ``min_stamps`` (int >= 2, default 2), ``bootstrap`` (``block_days``,
        ``replicates``, ``seed``, ``level``, all required), ``hurdle`` (a Sharpe; needs ``bootstrap`` and
        ``periods_per_year``) and ``contrast`` (``field``, ``plus``, ``minus`` and optional ``paired``,
        default true), ``exposure_field`` (a row field; then ``value_field`` may be a list of distinct
        fields, ``bucket_agg`` must be ``sum``, ``lags`` an int, and ``periods_per_year``, ``h_steps``,
        ``min_stamps``, ``bootstrap``, ``hurdle`` and ``contrast`` are refused) and ``family`` (``alpha`` in
        (0, 1) and optional ``corrections``; needs ``by``).

    Examples
    --------
    A monthly strategy return series with an annualised Sharpe and its block-bootstrap interval::

        node = StampSeriesStats("sharpe", {
            "stamp_field": "open_date", "value_field": "ret", "by": ["structure"],
            "bucket": "month", "bucket_agg": "sum", "periods_per_year": 12, "h_steps": 1,
            "bootstrap": {"block_days": 90, "replicates": 2000, "seed": 7, "level": 0.9},
            "hurdle": 0.5})
        out = node.run(ctx, {"records": rows})
        out["summary"]["groups"]["structure=put_write"]["hurdle"]["passes"]
    """

    role = "transform"
    outputs = ("summary", "records", "tests")
    _PARAMS = ("stamp_field", "value_field", "by", "bucket", "bucket_agg", "periods_per_year", "lags",
               "h_steps", "min_stamps", "bootstrap", "hurdle", "contrast", "exposure_field", "family")
    #: The statistics a ``tests`` row copies from its member's block, when the block has them.
    _TEST_FIELDS = ("n_rows", "n_stamps", "n_grid", "exposure", "mean", "se", "t", "p_value", "lags",
                    "hac_withheld")
    #: The other keys of a ``tests`` row; with :attr:`_TEST_FIELDS` they are closed to ``by`` names.
    _TEST_KEYS = ("group", "value_field", "p_family")

    @classmethod
    def serving_effect(cls, params, verified_run_evidence):
        """Keep the study node out of served graphs."""
        return "forbidden"

    @classmethod
    def _names_problems(cls, params):
        """Problems with the two required field names and ``by``."""
        problems = []
        for name in ("stamp_field", "value_field"):
            value = params.get(name)
            if name == "value_field" and isinstance(value, list):
                problems += cls._value_list_problems(params)
            elif not is_node_ref(value) and (not isinstance(value, str) or not value):
                problems.append(f"{name} must be a non-empty string, got {value!r}")
        by = params.get("by")
        if "by" in params and not is_node_ref(by):
            if not isinstance(by, list) or not by or not all(isinstance(v, str) and v for v in by):
                problems.append(f"by must be a non-empty list of field names, got {by!r}")
            elif len(set(by)) < len(by):
                problems.append("by names must be distinct")
        return problems

    @classmethod
    def _value_list_problems(cls, params):
        """Problems with a ``value_field`` that is a list."""
        fields = params["value_field"]
        if not fields or not all(isinstance(v, str) and v for v in fields) or len(set(fields)) < len(fields):
            return [f"value_field as a list must hold distinct non-empty field names, got {fields!r}"]
        if "exposure_field" not in params:
            return ["value_field as a list needs exposure_field: several fields are tested on one exposure"]
        return []

    @classmethod
    def _exposure_problems(cls, params):
        """Problems with ``exposure_field`` and with the knobs the ratio statistic leaves undefined."""
        if "exposure_field" not in params or is_node_ref(params["exposure_field"]):
            return []
        field = params["exposure_field"]
        if not isinstance(field, str) or not field:
            return [f"exposure_field must be a non-empty string, got {field!r}"]
        problems = [f"{name} is not defined with exposure_field" for name in _NOT_WITH_EXPOSURE if name in params]
        if not is_node_ref(params.get("bucket_agg")) and params.get("bucket_agg") != "sum":
            problems.append("exposure_field needs bucket_agg 'sum': values and exposures add up within a bucket")
        if not is_node_ref(params.get("lags")) and params.get("lags") is None:
            problems.append("exposure_field needs lags declared: the ratio statistic has no default band")
        values = params.get("value_field")
        if field == values or (isinstance(values, list) and field in values):
            problems.append("exposure_field may not be a value field")
        return problems

    @classmethod
    def _family_problems(cls, params):
        """Problems with the ``family`` block and with ``by`` names a ``tests`` row could not carry."""
        family = params.get("family")
        if "family" not in params or is_node_ref(family):
            return []
        if not isinstance(family, dict):
            return [f"family must be a dict, got {family!r}"]
        problems = [f"family: unknown key {k!r}, allowed: {list(_FAMILY_KEYS)}"
                    for k in sorted(set(family) - set(_FAMILY_KEYS))]
        alpha = family.get("alpha")
        if not is_node_ref(alpha) and not (number_ok(alpha) and not isinstance(alpha, bool) and 0 < alpha < 1):
            problems.append(f"family.alpha must be a number in (0, 1), got {alpha!r}")
        if "corrections" in family and not is_node_ref(family["corrections"]):
            problems += ["family." + m for m in corrections_problems(family["corrections"])]
        by = params.get("by")
        if "by" not in params:
            problems.append("family needs by: its members are the by groups")
        elif isinstance(by, list):
            taken = [name for name in by if isinstance(name, str) and (
                name in cls._TEST_FIELDS + cls._TEST_KEYS or name.startswith(_REJECTED))]
            problems += [f"by name {name!r} is a field of the tests rows; rename the row field" for name in taken]
        return problems

    @classmethod
    def _choice_problems(cls, params):
        """Problems with the bucket, its reduction and the numeric knobs."""
        problems = []
        for name, allowed in (("bucket", BUCKETS), ("bucket_agg", BUCKET_AGGS)):
            value = params.get(name, allowed[0])
            if not is_node_ref(value) and value not in allowed:
                problems.append(f"{name} must be one of {list(allowed)}, got {value!r}")
        ppy = params.get("periods_per_year")
        if "periods_per_year" in params and not is_node_ref(ppy) and not (
                number_ok(ppy) and not isinstance(ppy, bool) and ppy > 0):
            problems.append(f"periods_per_year must be a number > 0, got {ppy!r}")
        for name, floor in (("lags", 0), ("h_steps", 1), ("min_stamps", 2)):
            value = params.get(name)
            if name in params and value is not None and not is_node_ref(value):
                check_int_param(problems, name, value, ge=floor)
        return problems

    @classmethod
    def _bootstrap_problems(cls, params):
        """Problems with ``bootstrap`` and with a ``hurdle`` that needs it."""
        problems = []
        spec = params.get("bootstrap")
        if "bootstrap" in params and not is_node_ref(spec):
            if not isinstance(spec, dict):
                problems.append(f"bootstrap must be a dict, got {spec!r}")
            else:
                problems += [f"bootstrap: unknown key {k!r}" for k in sorted(set(spec) - set(_BOOTSTRAP_KEYS))]
                for key in ("block_days", "replicates"):
                    if key not in spec:
                        problems.append(f"bootstrap.{key} is required")
                    elif not is_node_ref(spec[key]):
                        check_int_param(problems, f"bootstrap.{key}", spec[key], ge=1)
                if "seed" not in spec:
                    problems.append("bootstrap.seed is required")
                elif not is_node_ref(spec["seed"]):
                    check_int_param(problems, "bootstrap.seed", spec["seed"], ge=0)
                level = spec.get("level")
                if "level" not in spec:
                    problems.append("bootstrap.level is required")
                elif not is_node_ref(level) and not (number_ok(level) and 0 < level < 1):
                    problems.append(f"bootstrap.level must be a number in (0, 1), got {level!r}")
        hurdle = params.get("hurdle")
        if "hurdle" in params and not is_node_ref(hurdle):
            if isinstance(hurdle, bool) or not number_ok(hurdle):
                problems.append(f"hurdle must be a number, got {hurdle!r}")
            if "bootstrap" not in params or "periods_per_year" not in params:
                problems.append("hurdle needs bootstrap and periods_per_year: it is a bound on the annualised Sharpe")
        return problems

    @classmethod
    def _contrast_problems(cls, params):
        """Problems with the ``contrast`` block."""
        spec = params.get("contrast")
        if "contrast" not in params or is_node_ref(spec):
            return []
        if not isinstance(spec, dict):
            return [f"contrast must be a dict, got {spec!r}"]
        problems = [f"contrast: unknown key {k!r}" for k in sorted(set(spec) - set(_CONTRAST_KEYS))]
        for key in ("field", "plus", "minus"):
            if key not in spec:
                problems.append(f"contrast.{key} is required")
        if not isinstance(spec.get("field", ""), str) or not spec.get("field", "x"):
            problems.append("contrast.field must be a non-empty field name")
        if "plus" in spec and "minus" in spec and spec["plus"] == spec["minus"]:
            problems.append("contrast.plus and contrast.minus must differ")
        if "paired" in spec and not isinstance(spec["paired"], bool):
            problems.append(f"contrast.paired must be a boolean, got {spec['paired']!r}")
        return problems

    @classmethod
    def validate_params(cls, params):
        """Problems with the declared knobs, empty when none."""
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        for check in (cls._names_problems, cls._choice_problems, cls._bootstrap_problems,
                      cls._contrast_problems, cls._exposure_problems, cls._family_problems):
            problems += check(params)
        return problems

    # -- intake --------------------------------------------------------------------------------

    def _stamp(self, index, row):
        """The calendar date of one row's stamp, refusing a row without one by its index."""
        where = f"{self.key}: row {index}"
        if not isinstance(row, Mapping):
            raise ValueError(f"{where} must be a mapping, got {type(row).__name__}")
        field = self.params["stamp_field"]
        if row.get(field) is None:
            raise ValueError(f"{where} lacks the stamp field {field!r}")
        return iso_date(row[field])

    @staticmethod
    def _by_name(by, values):
        """The group name of one tuple of ``by`` values."""
        return "|".join(f"{field}={value}" for field, value in zip(by, values))

    def _collect(self, rows):
        """Group the usable rows into ``{group: {bucket key: [stamp date, values]}}``; count the drops; name the ``by`` groups."""
        p = self.params
        by, bucket = p.get("by") or [], p.get("bucket", "day")
        contrast_field = (p.get("contrast") or {}).get("field")
        groups, dropped, members = {}, {}, {}
        for index, row in enumerate(rows):
            stamp = self._stamp(index, row)
            value = row.get(p["value_field"])
            if isinstance(value, bool) or not number_ok(value):
                dropped["value_not_a_number"] = dropped.get("value_not_a_number", 0) + 1
                continue
            names = [_ALL]
            if by:
                values = tuple(row.get(field) for field in by)
                names.append(self._by_name(by, values))
                members.setdefault(names[-1], values)
            if contrast_field:
                names.append(f"{contrast_field}={row.get(contrast_field)}")
            key = _bucket_key(stamp, bucket)
            for name in dict.fromkeys(names):
                cell = groups.setdefault(name, {}).setdefault(key, [stamp, []])
                cell[0] = min(cell[0], stamp)
                cell[1].append(float(value))
        return groups, dropped, members

    def _series(self, cells):
        """The bucket-ordered ``(keys, stamps, values, row counts)`` of one group's buckets."""
        agg = self.params.get("bucket_agg", "mean")
        ordered = sorted(cells.items(), key=lambda item: item[1][0])
        reduce = (lambda v: math.fsum(v)) if agg == "sum" else (lambda v: math.fsum(v) / len(v))
        return ([key for key, _ in ordered], [cell[0] for _, cell in ordered],
                [reduce(cell[1]) for _, cell in ordered], [len(cell[1]) for _, cell in ordered])

    def _sampler(self):
        """Complete blocks for a daily series; edge-padded blocks for week and month stamps, which complete blocks leave unsupported."""
        return CalendarBlockBootstrap if self.params.get("bucket", "day") == "day" else EdgePaddedCalendarBlockBootstrap

    # -- one block -----------------------------------------------------------------------------

    def _block(self, stamps, values, n_rows):
        """The statistics block of one stamp-ordered series."""
        p = self.params
        stats = series_statistics(values, p.get("lags"), p.get("h_steps", 1))
        if 0 < len(values) < p.get("min_stamps", 2) or (len(values) and len(values) < 2):
            stats.update(se=None, t=None, p_value=None, lags=None,
                         hac_withheld=f"fewer than min_stamps ({p.get('min_stamps', 2)}) stamps: no HAC statistic")
        n = len(values)
        sd = None
        if n >= 2:
            mean = math.fsum(values) / n
            sd = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1))
        block = {"n_rows": n_rows, "n_stamps": n, "sd": sd, **stats,
                 "sharpe": None, "sharpe_annualized": None, "sharpe_analytic": None}
        if n >= 2:
            analytic = sharpe_ratio(values)
            block["sharpe_analytic"] = analytic
            block["sharpe"] = analytic["sharpe"]
            factor = math.sqrt(p["periods_per_year"]) if "periods_per_year" in p else None
            if analytic["sharpe"] is not None and factor is not None:
                block["sharpe_annualized"] = analytic["sharpe"] * factor
        if "bootstrap" in p and n >= 2:
            block["ci"] = block_bootstrap_interval(stamps, values, p["bootstrap"], sampler_class=self._sampler())
            if "periods_per_year" in p:
                block["sharpe_ci"] = block_bootstrap_interval(
                    stamps, values, p["bootstrap"], _annual_sharpe(math.sqrt(p["periods_per_year"])), self._sampler())
        if "hurdle" in p:
            low = (block.get("sharpe_ci") or {}).get("lo")
            block["hurdle"] = {"sharpe": p["hurdle"], "lower_bound": low,
                               "passes": low is not None and low > p["hurdle"]}
        return block

    def _contrast(self, groups):
        """The contrast block, or ``None`` when none is declared."""
        spec = self.params.get("contrast")
        if spec is None:
            return None
        field = spec["field"]
        series, paired = {}, spec.get("paired", True)
        empty = [side for side in ("plus", "minus") if f"{field}={spec[side]}" not in groups]
        if empty:
            return {"paired": paired, "plus": spec["plus"], "minus": spec["minus"], "n_stamps": [
                len(self._series(groups[f"{field}={spec[s]}"])[2]) if s not in empty else 0 for s in ("plus", "minus")],
                "mean": None, "se": None, "t": None,
                "hac_withheld": "no usable row on the side(s) " + ", ".join(repr(spec[s]) for s in empty)}
        for side in ("plus", "minus"):
            series[side] = self._series(groups[f"{field}={spec[side]}"])
        if paired:
            plus = {k: (st, v) for k, st, v in zip(series["plus"][0], series["plus"][1], series["plus"][2])}
            minus = {k: (st, v) for k, st, v in zip(series["minus"][0], series["minus"][1], series["minus"][2])}
            common = sorted(set(plus) & set(minus), key=lambda k: min(plus[k][0], minus[k][0]))
            stamps = [min(plus[k][0], minus[k][0]) for k in common]
            values = [plus[k][1] - minus[k][1] for k in common]
            block = self._block(stamps, values, len(common))
            block["stamps_unmatched"] = len(set(plus) ^ set(minus))
        else:
            hac = [series_statistics(series[s][2], self.params.get("lags"), self.params.get("h_steps", 1))
                   for s in ("plus", "minus")]
            mean = (hac[0]["mean"] or 0.0) - (hac[1]["mean"] or 0.0)
            ses = [h["se"] for h in hac]
            se = None if None in ses else math.sqrt(ses[0] ** 2 + ses[1] ** 2)
            block = {"n_stamps": [len(series["plus"][2]), len(series["minus"][2])], "mean": mean, "se": se,
                     "t": None if not se else mean / se, "hac_withheld": ""
                     if se else "a side's HAC statistic is withheld"}
        block.update(paired=paired, plus=spec["plus"], minus=spec["minus"])
        return block

    # -- the ratio statistic -------------------------------------------------------------------

    def _value_fields(self):
        """The tested value fields, in declared order."""
        declared = self.params["value_field"]
        return list(declared) if isinstance(declared, list) else [declared]

    def _test_name(self, field, group):
        """The name of one test: the group, prefixed by its value field when several are declared."""
        return f"value={field}|{group}" if isinstance(self.params["value_field"], list) else group

    def _collect_ratio(self, rows):
        """Sum the usable rows into ``{member: {bucket key: [n rows, exposure, value...]}}`` on one grid.

        The member ``all`` holds every row; a ``by`` member is keyed by the tuple of its ``by`` values.
        Returns the cells, the grid ``{bucket key: earliest stamp}`` and the drop counts.
        """
        p = self.params
        by, bucket = p.get("by") or [], p.get("bucket", "day")
        numeric = [p["exposure_field"], *self._value_fields()]
        cells, grid, dropped = {_ALL: {}}, {}, {}
        for index, row in enumerate(rows):
            stamp = self._stamp(index, row)
            numbers = [row.get(field) for field in numeric]
            bad = next((field for field, v in zip(numeric, numbers) if isinstance(v, bool) or not number_ok(v)), None)
            if bad is not None:
                reason = "exposure_not_a_number" if bad == p["exposure_field"] else "value_not_a_number"
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            key = _bucket_key(stamp, bucket)
            if key not in grid or stamp < grid[key]:
                grid[key] = stamp
            for member in (_ALL, tuple(row.get(field) for field in by)) if by else (_ALL,):
                buckets = cells.setdefault(member, {})
                cell = buckets.get(key)
                if cell is None:
                    buckets[key] = [1, *(float(v) for v in numbers)]
                else:
                    cell[0] += 1
                    for slot, v in enumerate(numbers, start=1):
                        cell[slot] += v
        return cells, grid, dropped

    def _ratio_block(self, values, exposure, n_rows, n_stamps):
        """The statistics block of one value series and its exposure, both on the grid."""
        lags, n = self.params["lags"], len(values)
        block = {"n_rows": n_rows, "n_stamps": n_stamps, "n_grid": n, "exposure": math.fsum(exposure),
                 "mean": None, "se": None, "t": None, "p_value": None, "lags": lags, "hac_withheld": ""}
        if n < 2:
            block["hac_withheld"] = "fewer than 2 grid buckets: no HAC statistic is reported"
        elif lags >= n:
            block["hac_withheld"] = f"the Bartlett band ({lags} lag(s)) spans the {n}-bucket grid: no HAC statistic is reported"
        else:
            stats = newey_west_ratio(list(values), list(exposure), lags)
            block.update(mean=stats["mean"], se=stats["se"], t=stats["t"], p_value=stats["p_value"])
            if stats["mean"] is None:
                block["hac_withheld"] = "no positive exposure"
            elif stats["t"] is None:
                block["hac_withheld"] = "no_variance"
        return block

    def _ratio_members(self, cells, grid):
        """Lay every member on the grid: the blocks by test name, the series rows and the family members."""
        p = self.params
        by, fields = p.get("by") or [], self._value_fields()
        order = sorted(grid, key=grid.get)
        position = {key: i for i, key in enumerate(order)}
        stamps = [grid[key].isoformat() for key in order]
        groups = sorted((m for m in cells if m != _ALL), key=lambda m: tuple(str(v) for v in m))
        names = [self._by_name(by, m) for m in groups]
        twice = sorted({name for name in names if names.count(name) > 1} if len(set(names)) < len(names) else ())
        if twice or _ALL in names:
            raise ValueError(f"{self.key}: by values of different types print alike, so two groups share the name "
                             f"{(twice or [_ALL])[0]!r}; give the by fields one type")
        blocks, records, members = {}, [], {field: [] for field in fields}
        for member in [_ALL, *groups]:
            group = _ALL if member == _ALL else self._by_name(by, member)
            buckets = cells.pop(member)
            exposure = array("d", bytes(8 * len(order)))
            series = [array("d", bytes(8 * len(order))) for _ in fields]
            n_rows = 0
            for key in sorted(buckets, key=position.get):
                cell, at = buckets[key], position[key]
                n_rows += cell[0]
                exposure[at] = cell[1]
                record = {"group": group, "stamp": stamps[at], "n_rows": cell[0], "exposure": cell[1]}
                for field, values, v in zip(fields, series, cell[2:]):
                    values[at] = v
                    record[field] = v
                records.append(record)
            for field, values in zip(fields, series):
                name = self._test_name(field, group)
                blocks[name] = self._ratio_block(values, exposure, n_rows, len(buckets))
                if member != _ALL:
                    members[field].append({"name": name, "group": group, "value_field": field,
                                           "by": dict(zip(by, member)), "stats": blocks[name],
                                           "values": values, "exposure": exposure})
        return blocks, records, [m for field in fields for m in members[field]], stamps

    # -- the family ----------------------------------------------------------------------------

    def _test_p_values(self, members):
        """The p-value every family member enters with: the hook a resampling subclass overrides.

        Parameters
        ----------
        members : list of dict
            The members in family order: ``name``, ``group``, ``value_field``, ``by``, ``stats`` (the
            member's block) and, with ``exposure_field``, ``values`` and ``exposure`` on the grid.

        Returns
        -------
        list of dict
            One per member: ``p_family`` (``None`` when withheld) and any further field its ``tests`` row
            reports.
        """
        return [{"p_family": member["stats"]["p_value"]} for member in members]

    def _decide(self, members):
        """The family block and the ``tests`` rows; ``(None, [])`` when no family is declared."""
        family = self.params.get("family")
        if family is None:
            return None, []
        reads = self._test_p_values(members)
        decided = {"alpha": family["alpha"], "p": {}, "withheld": [], "decisions": {}}
        if members:
            decided = family_decisions({m["name"]: r["p_family"] for m, r in zip(members, reads)},
                                       family["alpha"], family.get("corrections"))
        rows = []
        for member, read in zip(members, reads):
            row = {**member["by"], "group": member["group"], "value_field": member["value_field"],
                   **{k: member["stats"][k] for k in self._TEST_FIELDS if k in member["stats"]}, **read}
            row.update({_REJECTED + name: verdicts[member["name"]] for name, verdicts in decided["decisions"].items()})
            rows.append(row)
        decided["size"] = len(members)
        decided["rejected"] = {name: sum(verdicts.values()) for name, verdicts in decided["decisions"].items()}
        return decided, rows

    def _run_ratio(self, rows):
        """The ratio mode: every group on one grid, tested per value field."""
        p = self.params
        cells, grid, dropped = self._collect_ratio(rows)
        blocks, records, members, stamps = self._ratio_members(cells, grid)
        family, tests = self._decide(members)
        summary = {
            "stage": f"{p.get('bucket', 'day')} ratio of {p['value_field']} to {p['exposure_field']} by {p['stamp_field']}"
                     + (f" per {p['by']}" if p.get("by") else ""),
            "rows_in": len(rows), "dropped": dropped, "n_grid": len(stamps),
            "grid": {"first": stamps[0], "last": stamps[-1]} if stamps else None,
            "groups": blocks, "contrast": None}
        if family is not None:
            summary["family"] = family
        return {"summary": summary, "records": records, "tests": tests}

    def _run_plain(self, rows):
        """The plain mode: every group's own bucket series, tested."""
        p = self.params
        groups, dropped, by_values = self._collect(rows)
        blocks, records = {}, []
        for name, cells in sorted(groups.items(), key=lambda kv: (kv[0] != _ALL, kv[0])):
            _keys, stamps, values, counts = self._series(cells)
            blocks[name] = self._block(stamps, values, sum(counts))
            records += [{"group": name, "stamp": s.isoformat(), "value": v, "n_rows": c}
                        for s, v, c in zip(stamps, values, counts)]
        summary = {
            "stage": f"{p.get('bucket', 'day')} series of {p['value_field']} by {p['stamp_field']}"
                     + (f" per {p['by']}" if p.get("by") else ""),
            "rows_in": len(rows), "dropped": dropped, "groups": blocks,
            "contrast": self._contrast(groups)}
        by = p.get("by") or []
        members = [{"name": name, "group": name, "value_field": p["value_field"], "by": dict(zip(by, values)),
                    "stats": blocks[name]}
                   for name, values in sorted(by_values.items(), key=lambda kv: tuple(str(v) for v in kv[1]))]
        family, tests = self._decide(members)
        if family is not None:
            summary["family"] = family
        return {"summary": summary, "records": records, "tests": tests}

    def run(self, ctx, inputs):
        """Build every group's series and test it.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; unused.
        inputs : dict
            ``records`` (REQUIRED): mapping rows carrying the stamp and value fields.

        Returns
        -------
        dict
            ``summary``, ``records`` and ``tests`` as the class docstring states.

        Raises
        ------
        ValueError
            A row that is not a mapping, lacks the stamp or has a non-ISO one.
        """
        rows = inputs["records"]
        out = self._run_ratio(rows) if "exposure_field" in self.params else self._run_plain(rows)
        self.log.info("%s: %d row(s), %d group(s)", self.key, out["summary"]["rows_in"], len(out["summary"]["groups"]))
        return out
