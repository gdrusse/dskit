"""The joint-scenario checks of Path A0014 (ADR-0331 amendment 2, decision 3).

A year's copula draws (one uniform per stock and scenario) are turned into option outcomes and
scored against what happened, one snapshot at a time. A snapshot is one expiry seen from the first
session of one days-to-expiry range; it holds the year's flagged options quoted on that session.

* :class:`PredictionJoin` maps each classifier prediction back to its dataset row through the
  panel the classifier read, and refuses anything but an exact one-to-one match.
* :class:`SnapshotPicker` names each snapshot's session and selects its rows.
* :class:`OvershootTable` holds, per depth cell (type, range, bucket), how far past the strike the
  crossed contract-days of the training years finished, in the dataset's z units.
* :class:`LandingRule` crosses each option by its own probability against its stock's uniform,
  sets one landing price per (stock, expiry) and type from the deepest implied landing, and
  prices every option at it; the realized side is the same formula at the terminal price.
* :class:`SnapshotScores` scores the simulated count and loss of each snapshot against the
  realized ones (``Crps``, ``SampleDistribution.randomized_pit``, ``PitCalibration``,
  ``BerkowitzTest``, ``ThresholdWeightedCrps`` when declared) and compares arms on per-unit sums
  (``BlockedComparison``; the unit, month or quarter, is a param).
* :class:`PairCoItm` compares, per pair of stocks, how often both finished in the money with
  how often the draws say they should, grouped by terciles of the fitted correlation.

Column names come from the per-year JSON's ``layout`` (role -> dataset column, plus the two
type labels); nothing here names a dataset column. No pass rule: every class reports.
"""

import bisect
import copy
import datetime
import hashlib
import json
import math

from dskit.pipeline import stats
from dskit.pipeline.blocked_comparison import BlockedComparison
from dskit.pipeline.distribution_scores import (BerkowitzTest, Crps, PitCalibration, SampleDistribution,
                                                ThresholdWeightedCrps)
from dskit.pipeline.libs.array_panel import DAY_MS
from dskit.pipeline.libs.boundary_writer import BoundaryWindow, iso_day, sealed_day
from dskit.pipeline.libs.parquet import DateBoundedParquet
from dskit.pipeline.mean_interval import MIN_INDEPENDENT_UNITS
from dskit.pipeline.node import reject_unknown_params
from dskit.pipeline.records import distinct_names, int_at_least, json_pointer, number_ok

__all__ = ["LandingRule", "OvershootTable", "PairCoItm", "PredictionJoin", "SnapshotPicker", "SnapshotScores"]

#: Every role a ``layout.columns`` entry may name.
#: ``flagged`` is the year's flag (the dataset's ``in_cells_<u>``): only flagged options enter a snapshot.
_LAYOUT_ROLES = ("stock", "session", "expiry", "type", "range", "dte", "bucket", "z", "spot", "strike", "terminal", "itm",
                 "prob", "bid", "growth", "seller_loss", "flagged")
#: The two option sides. A put pays sign * (strike - price) with sign +1, a call with sign -1.
_SIGN = {"put": 1.0, "call": -1.0}
#: The scored measures of a snapshot.
_MEASURES = ("count", "loss")
#: The name of the pooled block in :meth:`SnapshotScores.summary`; no range or period may take it.
_POOLED = "all"
#: The independent unit of the paired arm comparison (``SnapshotScores`` param ``unit``) -> its label of a session.
_UNITS = {"month": lambda day: day[:7], "quarter": BoundaryWindow.quarter_name}
#: How far apart rho[i, j] and rho[j, i] may be for :class:`PairCoItm` to call the fitted matrix symmetric.
_SYMMETRY_ATOL = 1e-12
_EPOCH = datetime.date(1970, 1, 1)


def _checked(owner, params, names):
    """Return a deep copy of ``params`` after default-deny and every name required."""
    if not isinstance(params, dict):
        raise ValueError(f"{owner}: params must be an object")
    problems = []
    reject_unknown_params(problems, params, names)
    missing = [name for name in names if name not in params]
    if missing:
        problems.append(f"missing required params {missing}")
    if problems:
        raise ValueError(f"{owner}: " + "; ".join(problems))
    return copy.deepcopy(params)


def _same(a, b):
    """Return whether two cell values agree: numerically when both are numbers, else by equality."""
    if number_ok(a) and number_ok(b):
        return float(a) == float(b)
    return a == b


def _key_cell(value):
    """Return a join-key cell comparable across a prediction and Arrow: a date as its ISO string, else unchanged.

    Key fields mix dates with non-date cells (symbol, type), so this passes the latter through,
    where ``iso_day`` would refuse them.
    """
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        return value.isoformat()
    return value


def _new_snapshot_key(snapshot, seen):
    """Return the snapshot's (session, expiry, range) after refusing one already in ``seen``."""
    key = (iso_day(snapshot["session"], "snapshot session"), iso_day(snapshot["expiry"], "snapshot expiry"),
           snapshot["range"])
    if key in seen:
        raise ValueError(f"snapshot {key} is already scored or counted")
    return key


class _Layout:
    """The per-year JSON's ``layout``: the dataset column of each role and the put and call labels."""

    def __init__(self, owner, layout, needed):
        if not isinstance(layout, dict) or set(layout) != {"columns", "put", "call"}:
            raise ValueError(f"{owner}: layout must be an object with exactly columns, put and call")
        columns = layout["columns"]
        if not isinstance(columns, dict):
            raise ValueError(f"{owner}: layout.columns must map role to column")
        unknown = sorted(set(columns) - set(_LAYOUT_ROLES))
        if unknown:
            raise ValueError(f"{owner}: layout.columns names unknown role(s) {unknown}; roles are "
                             f"{list(_LAYOUT_ROLES)}")
        absent = [role for role in needed if role not in columns]
        if absent:
            raise ValueError(f"{owner}: layout.columns lacks role(s) {absent}")
        names = list(columns.values())
        if not all(isinstance(v, str) and v for v in names) or len(set(names)) != len(names):
            raise ValueError(f"{owner}: layout.columns must name distinct non-empty columns")
        labels = (layout["put"], layout["call"])
        if not all(isinstance(v, str) and v for v in labels) or labels[0] == labels[1]:
            raise ValueError(f"{owner}: layout.put and layout.call must be distinct non-empty labels")
        self.doc = copy.deepcopy(layout)
        self.columns, self.labels = dict(columns), {labels[0]: "put", labels[1]: "call"}

    def value(self, row, role):
        """Return the row's value of a role."""
        try:
            return row[self.columns[role]]
        except KeyError:
            raise ValueError(f"a row lacks column {self.columns[role]!r} (role {role})") from None

    def number(self, row, role, positive=False):
        """Return the role's value as a finite float (strictly positive when asked)."""
        value = self.value(row, role)
        if not number_ok(value) or (positive and value <= 0):
            raise ValueError(f"column {self.columns[role]!r} must be a finite{' positive' if positive else ''} "
                             f"number, got {value!r}")
        return float(value)

    def side(self, row):
        """Return ``"put"`` or ``"call"`` for the row's type label."""
        label = self.value(row, "type")
        if label not in self.labels:
            raise ValueError(f"type {label!r} is neither of the layout's labels {sorted(self.labels)}")
        return self.labels[label]

    def cell(self, row):
        """Return the row's depth cell: (type label, range label, bucket)."""
        return (self.value(row, "type"), self.value(row, "range"), self.number(row, "bucket"))

    def scale(self, row):
        """Return kappa = ln(K / S) / z, the price move of one z unit, or None at the money (z = 0 and K = S).

        A row with z = 0 off the money, or K = S with z != 0, is inconsistent and refuses.
        """
        strike, spot = self.number(row, "strike", True), self.number(row, "spot", True)
        z, moneyness = self.number(row, "z"), math.log(strike / spot)
        if z == 0 and moneyness == 0:
            return None
        if z == 0 or moneyness == 0:
            raise ValueError(f"z {z!r} is inconsistent with strike {strike!r} and spot {spot!r}")
        kappa = moneyness / z
        if not kappa > 0:
            raise ValueError(f"z {z!r} has the wrong sign for strike {strike!r} and spot {spot!r}")
        return kappa

    def payoff(self, row, price):
        """Return the option's payoff at ``price``: max(sign (K - price), 0)."""
        return max(_SIGN[self.side(row)] * (self.number(row, "strike", True) - price), 0.0)

    def flagged(self, row):
        """Return the row's year flag as a bool; refuse anything but 0, 1 or a bool."""
        flag = self.value(row, "flagged")
        if flag not in (0, 1):
            raise ValueError(f"flag {self.columns['flagged']!r} must be 0 or 1, got {flag!r}")
        return bool(flag)

    def checked_itm(self, row, payoff):
        """Refuse a row whose itm flag disagrees with its payoff at the terminal price."""
        itm = self.value(row, "itm")
        if itm not in (0, 1) or bool(itm) != (payoff > 0):
            raise ValueError(f"itm {itm!r} disagrees with the payoff {payoff!r} at the terminal price")


class PredictionJoin:
    """Join each prediction to its dataset row through the panel row the classifier scored.

    The prediction's ``row`` indexes the panel (``TablePanel``) the classifier read. The panel's own
    stored keys and time at that row must equal the prediction's ``fields``; the dataset member of
    the prediction's ``member_field`` value is then read through ``DateBoundedParquet`` under
    ``read_bounds``, and the one row whose ``fields`` and float32 ``match`` value (the precision the
    panel stores features at) equal the panel row's is taken. Its ``columns`` and its own float64
    ``match`` value are carried onto the prediction (the layout's z role is the match column, which
    ``columns`` may not repeat); a carried column the prediction already holds must agree.

    Params (:attr:`_PARAMS`, all required): ``fields`` (prediction columns that are panel keys or its
    time), ``member_field`` (one of them, naming the dataset member), ``match`` (a panel feature),
    ``columns`` (dataset columns carried), ``read_bounds`` (``DateBoundedParquet`` bounds on projected
    columns only, every one ending at or before the development seal, covering every date field and
    every projected column that may hold dates: ``DateBoundedParquet.unbounded_dates`` must be empty
    before a member is read; that check knows temporal types and canonical ISO days only, so a
    carried column of another date format must be bounded by name), ``outcome_date`` (the column
    that dates the outcomes a carried column may hold, the expiry: it must be projected, in
    ``fields`` or ``columns``, and bounded by ``read_bounds``, so a terminal price or itm flag is
    never decoded for an outcome past the bound).

    Refuses: an ``outcome_date`` not projected or not bounded, a prediction count other than the manifest's (``expected``), a duplicate prediction
    row, a row the panel does not hold, a field that disagrees with
    the panel, a date outside ``read_bounds``, a projected date column without a bound, no member,
    no dataset row, two dataset rows for one key, and a carried column that disagrees.
    """

    _PARAMS = ("fields", "member_field", "match", "columns", "read_bounds", "outcome_date")

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.fields = distinct_names(p["fields"], f"{owner}: fields")
        if p["member_field"] not in self.fields:
            raise ValueError(f"{owner}: member_field {p['member_field']!r} must be one of fields")
        if not isinstance(p["match"], str) or not p["match"] or p["match"] in self.fields:
            raise ValueError(f"{owner}: match must be a column name outside fields, got {p['match']!r}")
        self.columns = distinct_names(p["columns"], f"{owner}: columns")
        if set(self.columns) & {*self.fields, p["match"]}:
            raise ValueError(f"{owner}: columns may not repeat fields or match")
        problems = DateBoundedParquet.problems(p["read_bounds"])
        if problems:
            raise ValueError(f"{owner}: " + "; ".join(problems))
        for name, limits in p["read_bounds"].items():
            if "end_before" not in limits:
                raise ValueError(f"{owner}: read_bounds[{name!r}] needs an end_before")
            sealed_day(limits["end_before"], f"{owner}: read_bounds[{name!r}].end_before")
        stray = sorted(set(p["read_bounds"]) - {*self.fields, p["match"], *self.columns})
        if stray:
            raise ValueError(f"{owner}: read_bounds names column(s) {stray} that are not projected")
        outcome = p["outcome_date"]
        if (not isinstance(outcome, str) or outcome not in {*self.fields, *self.columns}
                or outcome not in p["read_bounds"]):
            raise ValueError(f"{owner}: outcome_date {outcome!r} must be a projected column (in fields or columns) "
                             "bounded by read_bounds")
        self.member_field, self.match, self.read_bounds = p["member_field"], p["match"], p["read_bounds"]

    def join(self, predictions, panel, members, expected):
        """Return one dict per prediction, in order: the prediction plus its dataset row's ``columns``.

        Parameters
        ----------
        predictions : list of dict
            Each with an int ``row`` and every one of ``fields``.
        panel : TablePanel
            The panel the predictions index.
        members : dict
            ``member_field`` value -> the path of its registered dataset member.
        expected : int
            The row count the predictions' manifest declares; any other count refuses.
        """
        import numpy as np

        if type(expected) is not int or len(predictions) != expected:
            raise ValueError(f"{len(predictions)} predictions, but the manifest declares {expected!r}")
        rows = self._rows(predictions, len(panel.time))
        dates = [name for name in self.fields if name in panel.dates]
        self._check_bounds(predictions, dates)
        at = np.asarray(rows, dtype=np.int64)
        for name in self.fields:
            self._check_field(predictions, panel, name, np.asarray(panel.column(name))[at])
        order = np.argsort(at, kind="stable")
        gathered = panel.gather(at[order], panel.feature_indices([self.match]))[:, 0]
        match = np.empty(len(rows), dtype=np.float32)
        match[order] = gathered
        by_member = {}
        for i, prediction in enumerate(predictions):
            by_member.setdefault(prediction[self.member_field], []).append(i)
        out = [None] * len(predictions)
        for member, indices in by_member.items():
            if member not in members:
                raise ValueError(f"no dataset member for {self.member_field} {member!r}")
            self._join_member(predictions, indices, match, members[member], out)
        return out

    @staticmethod
    def _rows(predictions, n_rows):
        """Return the predictions' panel rows after refusing a duplicate or a row the panel lacks."""
        rows, seen = [], set()
        for prediction in predictions:
            row = prediction.get("row")
            if type(row) is not int or not 0 <= row < n_rows:
                raise ValueError(f"prediction row {row!r}: the panel holds {n_rows} rows")
            if row in seen:
                raise ValueError(f"duplicate prediction row {row}")
            seen.add(row)
            rows.append(row)
        return rows

    def _check_bounds(self, predictions, dates):
        """Refuse a date field ``read_bounds`` does not bound, or a prediction dated outside it."""
        unbounded = [name for name in dates if name not in self.read_bounds]
        if unbounded:
            raise ValueError(f"read_bounds does not bound the date field(s) {unbounded}")
        for prediction in predictions:
            for name in dates:
                day = iso_day(prediction[name], f"prediction row {prediction['row']}: {name}")
                limits = self.read_bounds[name]
                if not limits.get("start", day) <= day < limits["end_before"]:
                    raise ValueError(f"prediction row {prediction['row']}: {name} {day} is outside read_bounds "
                                     f"{limits}")

    @staticmethod
    def _check_field(predictions, panel, name, stored):
        """Refuse a prediction whose ``name`` differs from the panel's value at its row."""
        vocabulary = panel.categories.get(name)
        for prediction, code in zip(predictions, stored.tolist()):
            value = prediction.get(name)
            if vocabulary is not None:
                ok, held = 0 <= code < len(vocabulary) and vocabulary[code] == value, vocabulary
            elif name in panel.dates:
                day = iso_day(value, f"prediction row {prediction['row']}: {name}")
                ok, held = code == (datetime.date.fromisoformat(day) - _EPOCH).days * DAY_MS, None
            else:
                ok, held = _same(value, code), None
            if not ok:
                shown = held[code] if held is not None and 0 <= code < len(held) else code
                raise ValueError(f"prediction row {prediction['row']}: {name} mismatch: prediction {value!r}, "
                                 f"panel {shown!r}")

    def _join_member(self, predictions, indices, match, path, out):
        """Fill ``out`` at ``indices`` from the one dataset member they all belong to."""
        import numpy as np

        wanted = {}
        for i in indices:
            key = (*(_key_cell(predictions[i][name]) for name in self.fields), float(match[i]))
            if key in wanted:
                raise ValueError(f"prediction rows {predictions[wanted[key]]['row']} and {predictions[i]['row']} "
                                 "share one dataset key: duplicate panel rows")
            wanted[key] = i
        reader = DateBoundedParquet(path, [*self.fields, self.match, *self.columns], self.read_bounds)
        open_dates = reader.unbounded_dates()
        if open_dates:
            raise ValueError(f"{path}: read_bounds does not bound the projected date column(s) {open_dates}")
        table = reader.read().to_pydict()
        found = {}
        for j, value in enumerate(table[self.match]):
            if value is None:
                continue
            key = (*(_key_cell(table[name][j]) for name in self.fields), float(np.float32(value)))
            if key in wanted:
                if key in found:
                    raise ValueError(f"duplicate dataset rows for prediction row {predictions[wanted[key]]['row']} "
                                     f"in {path}")
                found[key] = j
        for key, i in wanted.items():
            if key not in found:
                raise ValueError(f"no dataset row for prediction row {predictions[i]['row']} in {path}")
            joined = dict(predictions[i])
            carried = {name: table[name][found[key]] for name in self.columns}
            # the dataset's own match value (float64), not the panel's float32 copy the key compared
            carried[self.match] = float(table[self.match][found[key]])
            for name, value in carried.items():
                if name in joined and not _same(joined[name], value):
                    raise ValueError(f"prediction row {joined['row']}: {name} mismatch: prediction "
                                     f"{joined[name]!r}, dataset {value!r}")
                joined[name] = value
            out[i] = joined


class SnapshotPicker:
    """Name each snapshot's session and select its rows.

    A snapshot is one (expiry, range): its session is the first calendar session whose days to the
    expiry lie in the range, ``lo < days <= hi`` (the dataset's right-inclusive db buckets). It
    belongs to the year of its session: only sessions in [``session_start``, ``session_before``) are
    kept. :meth:`rows` re-checks every selected row's own range label and days against the declared
    range, so declared ranges that disagree with the dataset's buckets refuse.

    Params (:attr:`_PARAMS`, all required): ``layout``, ``ranges`` (label -> [lo, hi], whole
    calendar days, non-overlapping), ``session_start``, ``session_before``, ``outcome_bound``
    (``session_start < session_before <= outcome_bound <= DEVELOPMENT_SEAL``).
    """

    _PARAMS = ("layout", "ranges", "session_start", "session_before", "outcome_bound")
    _ROLES = ("session", "expiry", "range", "dte", "flagged")

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.layout = _Layout(owner, p["layout"], self._ROLES)
        ranges = p["ranges"]
        if not isinstance(ranges, dict) or not ranges:
            raise ValueError(f"{owner}: ranges must map label to [lo, hi]")
        if _POOLED in ranges:
            raise ValueError(f"{owner}: no range may be named {_POOLED!r}: it names the pooled summary block")
        spans = []
        for label, span in ranges.items():
            if (not isinstance(span, list) or len(span) != 2 or any(type(v) is not int for v in span)
                    or not 0 <= span[0] < span[1]):
                raise ValueError(f"{owner}: ranges[{label!r}] must be [lo, hi] whole days with 0 <= lo < hi")
            spans.append((span[0], span[1], label))
        spans.sort()
        for (_, hi, left), (lo, _, right) in zip(spans, spans[1:]):
            if lo < hi:
                raise ValueError(f"{owner}: ranges {left!r} and {right!r} overlap")
        self.ranges = {label: (lo, hi) for lo, hi, label in spans}
        start = iso_day(p["session_start"], f"{owner}: session_start")
        before = sealed_day(p["session_before"], f"{owner}: session_before")
        self.outcome_bound = sealed_day(p["outcome_bound"], f"{owner}: outcome_bound")
        if not start < before <= self.outcome_bound:
            raise ValueError(f"{owner}: needs session_start < session_before <= outcome_bound")
        self.session_start, self.session_before = start, before

    def _bounded(self, day, name):
        """Return ``day`` as an ISO day before the outcome bound."""
        day = iso_day(day, name)
        if day >= self.outcome_bound:
            raise ValueError(f"{name} {day} is at or past the outcome_bound {self.outcome_bound}")
        return day

    def pick(self, calendar, expiries):
        """Return the snapshots of ``expiries`` whose session falls in the year, in (session, expiry) order.

        Parameters
        ----------
        calendar : list of str
            Every trading session, ascending, from before the earliest window on.
        expiries : iterable of str
            The expiries to snapshot.

        Returns
        -------
        list of dict
            ``{"session", "expiry", "range", "dte"}``.
        """
        days = [self._bounded(day, "calendar session") for day in calendar]
        if not days or any(a >= b for a, b in zip(days, days[1:])):
            raise ValueError("calendar must be a non-empty strictly increasing list of sessions")
        picks = []
        for expiry in sorted({self._bounded(e, "expiry") for e in expiries}):
            end = datetime.date.fromisoformat(expiry)
            for label, (lo, hi) in self.ranges.items():
                earliest = (end - datetime.timedelta(days=hi)).isoformat()
                if days[0] > earliest:
                    raise ValueError(f"the calendar starts {days[0]}, after {earliest}, the first day of range "
                                     f"{label!r} for expiry {expiry}: its first session is unknown")
                i = bisect.bisect_left(days, earliest)
                if i == len(days):
                    continue
                dte = (end - datetime.date.fromisoformat(days[i])).days
                if dte > lo and self.session_start <= days[i] < self.session_before:
                    picks.append({"session": days[i], "expiry": expiry, "range": label, "dte": dte})
        order = list(self.ranges)
        return sorted(picks, key=lambda p: (p["session"], p["expiry"], order.index(p["range"])))

    def truncation(self):
        """Return {range: first session from which the range's snapshots are short, or None}.

        :meth:`pick` refuses an expiry at or past ``outcome_bound``, so the caller drops such
        expiries before picking (their outcomes may not be read). A dropped (expiry, range) would
        have its session on or after ``outcome_bound - hi``: from that day on (within the year) the
        range's snapshots are incomplete. Expiries themselves past the bound are not listed, so the
        dropped snapshots are not counted; this window is what every result report states.
        """
        bound = datetime.date.fromisoformat(self.outcome_bound)
        out = {}
        for label, (_, hi) in self.ranges.items():
            first = max((bound - datetime.timedelta(days=hi)).isoformat(), self.session_start)
            out[label] = first if first < self.session_before else None
        return out

    def rows(self, snapshot, rows):
        """Return the flagged rows quoted on the snapshot's session for its expiry; each must carry its range.

        A snapshot holds the year's flagged options only: an unflagged row is left out.
        """
        lo, hi = self.ranges[snapshot["range"]]
        out = []
        for row in rows:
            session = self._bounded(self.layout.value(row, "session"), "session")
            expiry = self._bounded(self.layout.value(row, "expiry"), "expiry")
            if session != snapshot["session"] or expiry != snapshot["expiry"] or not self.layout.flagged(row):
                continue
            dte = self.layout.value(row, "dte")
            if (self.layout.value(row, "range") != snapshot["range"] or not number_ok(dte) or dte != int(dte)
                    or not lo < dte <= hi):
                raise ValueError(f"a row of {session} for {expiry} has range {self.layout.value(row, 'range')!r} "
                                 f"and {dte!r} days, not the declared range {snapshot['range']!r} ({lo}, {hi}]")
            out.append(row)
        return out


class OvershootTable:
    """How far past the strike the crossed contract-days of the history finished, per depth cell.

    For a crossed row (itm) the realized z is ``z_T = ln(S_T / S) / kappa`` with
    ``kappa = ln(K / S) / z``; the overshoot is ``z - z_T`` for a put and ``z_T - z`` for a call,
    positive past the strike. A cell is (type label, range label, bucket). A row at the money
    (z = 0) has no scale: it is counted in ``zero_scale`` and left out. Quantiles are
    ``stats.sample_quantile``'s rule (linear between order statistics), vectorized; a test pins the two.
    :meth:`build` accumulates: building chunk by chunk equals one build over every row, and a
    refused chunk leaves the table as it was.

    Params (:attr:`_PARAMS`, all required): ``layout``, ``history_start``, ``history_before``
    (every row needs ``history_start <= session`` and session and expiry before
    ``history_before <= DEVELOPMENT_SEAL``), ``min_depth_rows`` (a cell with fewer is thin).
    """

    _PARAMS = ("layout", "history_start", "history_before", "min_depth_rows")
    _ROLES = ("session", "expiry", "type", "range", "bucket", "z", "spot", "strike", "terminal", "itm")

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.layout = _Layout(owner, p["layout"], self._ROLES)
        self.start = iso_day(p["history_start"], f"{owner}: history_start")
        self.before = sealed_day(p["history_before"], f"{owner}: history_before")
        if not self.start < self.before:
            raise ValueError(f"{owner}: needs history_start < history_before")
        self.min_depth_rows = int_at_least(owner, "min_depth_rows", p["min_depth_rows"], 1)
        self._values, self.zero_scale, self.rows_read = {}, 0, 0

    def build(self, rows):
        """Add the crossed rows of ``rows`` to their cells; return self. Nothing changes if a row refuses."""
        import numpy as np

        values, read, zero_scale = {}, 0, 0
        for row in rows:
            session = iso_day(self.layout.value(row, "session"), "history session")
            expiry = iso_day(self.layout.value(row, "expiry"), "history expiry")
            if not (self.start <= session < self.before and expiry < self.before):
                raise ValueError(f"a history row ({session}, {expiry}) is outside the history window "
                                 f"[{self.start}, {self.before})")
            terminal = self.layout.number(row, "terminal", True)
            payoff = self.layout.payoff(row, terminal)
            self.layout.checked_itm(row, payoff)
            read += 1
            if not payoff > 0:
                continue
            kappa = self.layout.scale(row)
            if kappa is None:
                zero_scale += 1
                continue
            z, spot = self.layout.number(row, "z"), self.layout.number(row, "spot", True)
            depth = _SIGN[self.layout.side(row)] * (z - math.log(terminal / spot) / kappa)
            values.setdefault(self.layout.cell(row), []).append(depth)
        for cell, depths in values.items():
            self._values[cell] = np.sort(np.concatenate([self._values.get(cell, np.empty(0)),
                                                         np.asarray(depths, dtype=float)]))
        self.rows_read += read
        self.zero_scale += zero_scale
        return self

    def columns(self):
        """Return the dataset columns :meth:`build` reads, in role order."""
        return [self.layout.columns[role] for role in self._ROLES]

    def rows_in(self, cell):
        """Return the number of crossed rows in a cell."""
        return len(self._values.get(cell, ()))

    def thin(self, cell):
        """Return whether a cell holds fewer than ``min_depth_rows`` crossed rows."""
        return self.rows_in(cell) < self.min_depth_rows

    def quantiles(self, cell, levels):
        """Return the cell's overshoot at each level in [0, 1]; a thin cell refuses."""
        import numpy as np

        if self.thin(cell):
            raise ValueError(f"cell {cell} is thin: {self.rows_in(cell)} rows, below {self.min_depth_rows}")
        levels = np.asarray(levels, dtype=float)
        if levels.size and not (np.all(levels >= 0) and np.all(levels <= 1)):
            raise ValueError("quantile levels must lie in [0, 1]")
        return np.quantile(self._values[cell], levels, method="linear")

    def report(self):
        """Return the cell counts and what was left out."""
        return {"cells": {"|".join(str(v) for v in cell): len(v) for cell, v in sorted(self._values.items())},
                "rows_read": self.rows_read, "zero_scale": self.zero_scale, "min_depth_rows": self.min_depth_rows}


class LandingRule:
    """Cross each option by its own probability and price it at one landing per (stock, expiry) and type.

    With ``v = u`` for a put and ``v = 1 - u`` for a call (u the stock's uniform), an option crosses
    when ``v < prob``; its depth level is ``q = 1 - v / prob``, so the lowest ranks read the deepest
    overshoots. Its implied landing is ``K exp(-sign o kappa)`` with ``o`` the overshoot of its cell
    at ``q``. Among the crossed options of one stock and type the lowest landing (puts) or the
    highest (calls) is the landing price L for all of them; each pays ``max(sign (K - L), 0)``. The
    loss of one sold unit is the payoff less the bid grown to expiry, ``payoff - bid * growth`` (the
    seller's result of ``option-miscalibration-test.tex`` section 5 with ``gro``, sign reversed, per
    share): the dataset's ``seller_loss`` is defined by its target builder as
    ``(bid * growth - pay < 0)``, that is ``1{loss > 0}`` at ``L = S_T``, and a realized row that
    disagrees refuses. The count is each option's own crossing; options that pay without crossing are counted
    in ``disagree``. The landing is per (stock, side): where a put and a call of one stock cross in
    one scenario (possible only when their probabilities sum past 1) each side keeps its own L, and
    those stock-scenarios are counted in ``both_sides``. A snapshot with no kept options refuses:
    the caller counts it (:meth:`SnapshotScores.add_empty`). Every option's session must be at or past the table's ``history_before``, so no
    snapshot reads depth built from its own outcomes; an earlier one refuses.

    Params (:attr:`_PARAMS`): ``layout``, the same as the table's.
    """

    _PARAMS = ("layout",)
    _ROLES = ("stock", "session", "expiry", "type", "range", "bucket", "z", "spot", "strike", "terminal", "itm",
              "prob", "bid", "growth", "seller_loss", "flagged")

    def __init__(self, params, table):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.layout = _Layout(owner, p["layout"], self._ROLES)
        if not isinstance(table, OvershootTable):
            raise ValueError(f"{owner}: table must be an OvershootTable")
        if table.layout.doc != self.layout.doc:
            raise ValueError(f"{owner}: the table was built under another layout")
        self.table = table

    def included(self, options, roster):
        """Split ``options`` into the kept ones and counts of the excluded (both sides drop them).

        Every option must be flagged (:meth:`SnapshotPicker.rows` selects only flagged rows): an
        unflagged one refuses, as does a row whose z is inconsistent with its strike and spot.
        """
        kept, excluded = [], {"thin_cell": 0, "roster_absent": 0, "zero_scale": 0}
        for row in options:
            self._after_history(row)
            if not self.layout.flagged(row):
                raise ValueError(f"an unflagged option ({self.layout.value(row, 'stock')!r}, strike "
                                 f"{self.layout.value(row, 'strike')!r}) reached the landing rule")
            scale = self.layout.scale(row)
            if self.layout.value(row, "stock") not in roster:
                excluded["roster_absent"] += 1
            elif scale is None:
                excluded["zero_scale"] += 1
            elif self.table.thin(self.layout.cell(row)):
                excluded["thin_cell"] += 1
            else:
                kept.append(row)
        return kept, excluded

    def _after_history(self, row):
        """Refuse an option quoted before the depth history ends: its own outcome may be in the table."""
        session = iso_day(self.layout.value(row, "session"), "option session")
        if session < self.table.before:
            raise ValueError(f"an option of {session} is quoted inside the depth history, which runs to "
                             f"{self.table.before}")

    def _one_expiry(self, kept):
        """Refuse an empty snapshot, options of several expiries or options inside the history.

        An empty one is counted with :meth:`SnapshotScores.add_empty`; one landing serves one (stock, expiry).
        """
        if not kept:
            raise ValueError("a snapshot with no kept options is not scored: count it with SnapshotScores.add_empty")
        for row in kept:
            self._after_history(row)
        expiries = {iso_day(self.layout.value(row, "expiry"), "expiry") for row in kept}
        if len(expiries) > 1:
            raise ValueError(f"one snapshot holds one expiry, got {sorted(expiries)}")

    def _loss_offset(self, row):
        """Return the bid grown to expiry: what the seller keeps."""
        bid, growth = self.layout.number(row, "bid"), self.layout.number(row, "growth", True)
        if bid < 0:
            raise ValueError(f"bid must not be negative, got {bid!r}")
        return bid * growth

    def _uniforms(self, uniforms):
        """Return the stocks' draws as float arrays of one length, each strictly inside (0, 1)."""
        import numpy as np

        if not isinstance(uniforms, dict) or not uniforms:
            raise ValueError("uniforms must map each stock to its draws")
        out, length = {}, None
        for stock, draws in uniforms.items():
            u = np.asarray(draws, dtype=float)
            if u.ndim != 1 or not u.size or not np.all((u > 0) & (u < 1)):
                raise ValueError(f"uniforms of {stock!r} must be a non-empty 1-D array inside (0, 1)")
            if length is not None and u.size != length:
                raise ValueError("uniforms must hold one length for every stock")
            out[stock], length = u, u.size
        return out, length

    def simulate(self, kept, uniforms):
        """Return the scenarios of the kept options of one snapshot.

        Returns
        -------
        dict
            ``count`` and ``loss`` (one value per scenario), ``crossed`` and ``payoff`` (option x
            scenario, in ``kept`` order), ``landing`` ({(stock, side): L per scenario, NaN where none
            crossed}), ``stock_itm`` ({stock: any of its options crossed, per scenario}),
            ``disagree`` (option-scenarios whose payoff and own crossing differ) and ``both_sides``
            (stock-scenarios where a put and a call of the stock both crossed: two landings).
        """
        import numpy as np

        self._one_expiry(kept)
        draws, length = self._uniforms(uniforms)
        crossed = np.zeros((len(kept), length), dtype=bool)
        payoff = np.zeros((len(kept), length))
        groups = {}
        for i, row in enumerate(kept):
            stock = self.layout.value(row, "stock")
            if stock not in draws:
                raise ValueError(f"no uniforms for stock {stock!r}")
            groups.setdefault((stock, self.layout.side(row)), []).append(i)
        landing = {}
        for (stock, side), members in groups.items():
            sign = _SIGN[side]
            v = draws[stock] if side == "put" else 1.0 - draws[stock]
            best = np.full(length, np.inf)
            for i in members:
                row = kept[i]
                prob = self.layout.number(row, "prob")
                if not 0 <= prob <= 1:
                    raise ValueError(f"prob must lie in [0, 1], got {prob!r}")
                kappa = self.layout.scale(row)
                if kappa is None:
                    raise ValueError(f"an option at the money ({stock!r}, strike {self.layout.value(row, 'strike')!r}) "
                                     "has no landing scale: included() leaves it out as zero_scale")
                hit = v < prob
                crossed[i] = hit
                if hit.any():
                    depth = self.table.quantiles(self.layout.cell(row), 1.0 - v[hit] / prob)
                    implied = self.layout.number(row, "strike", True) * np.exp(-sign * depth * kappa)
                    best[hit] = np.minimum(best[hit], sign * implied)
            found = np.isfinite(best)
            price = np.where(found, sign * np.where(found, best, 0.0), np.nan)
            landing[(stock, side)] = price
            for i in members:
                strike = self.layout.number(kept[i], "strike", True)
                payoff[i] = np.where(found, np.maximum(sign * (strike - np.where(found, price, strike)), 0.0), 0.0)
        offsets = np.array([self._loss_offset(row) for row in kept]).reshape(-1, 1)
        stock_itm, sides = {}, {}
        for (stock, side), members in groups.items():
            hit = crossed[members].any(axis=0)
            stock_itm[stock] = stock_itm.get(stock, np.zeros(length, dtype=bool)) | hit
            sides.setdefault(stock, {})[side] = hit
        both = sum(int((s["put"] & s["call"]).sum()) for s in sides.values() if len(s) == len(_SIGN))
        return {"count": crossed.sum(axis=0), "loss": (payoff - offsets).sum(axis=0), "crossed": crossed,
                "payoff": payoff, "landing": landing, "stock_itm": stock_itm,
                "disagree": int(((payoff > 0) != crossed).sum()), "both_sides": both}

    def realized(self, kept):
        """Return the realized ``count``, ``loss`` and ``stock_itm`` of the kept options, at L = S_T."""
        self._one_expiry(kept)
        count, losses, stock_itm = 0, [], {}
        for row in kept:
            payoff = self.layout.payoff(row, self.layout.number(row, "terminal", True))
            self.layout.checked_itm(row, payoff)
            loss = payoff - self._loss_offset(row)
            flag = self.layout.value(row, "seller_loss")
            if flag not in (0, 1) or bool(flag) != (loss > 0):
                raise ValueError(f"seller_loss {flag!r} disagrees with the loss {loss!r} = payoff - bid * growth")
            count += payoff > 0
            losses.append(loss)
            stock = self.layout.value(row, "stock")
            stock_itm[stock] = stock_itm.get(stock, False) or payoff > 0
        return {"count": int(count), "loss": math.fsum(losses), "stock_itm": stock_itm}


class SnapshotScores:
    """Score each snapshot's simulated count and loss against the realized ones, per arm; then summarize.

    Per snapshot, arm and measure: ``Crps`` and ``SampleDistribution.randomized_pit`` of the realized
    value against the simulated draws, plus ``ThresholdWeightedCrps`` of the loss when
    ``loss_intervals`` is declared. The count is an integer and the loss has an atom where nothing
    crosses, so the tie-block PIT (``SampleDistribution.pit``) is not uniform even for an exact
    model; the randomized PIT is. Its uniform ``v`` is one draw per snapshot and measure, shared by
    the arms, from a stream seeded by ``seed``, and is kept in the row. The stream is read in
    :meth:`add` call order, so the caller adds snapshots in (session, expiry, range) order, one
    instance per run: another order, or a split across instances, gives other PITs under one seed. :meth:`summary` gives, per
    range and per regime period, the mean scores, the ``PitCalibration`` and ``BerkowitzTest`` of
    the PITs in (session, expiry) order, and for each declared comparison [a, b] a
    ``BlockedComparison`` on per-``unit`` sums of ``score(b) - score(a)`` (positive: arm a scores
    lower). Fewer than ``MIN_INDEPENDENT_UNITS`` units report no test: the same keys as
    ``BlockedComparison.test`` with ``mean``, ``p_value``, ``bound`` and ``rejects`` None and a
    ``reason`` (None when tested). An empty block reports every mean key as None. A snapshot with no kept
    options is counted by :meth:`add_empty` (``snapshots_empty`` in each block), never scored. A
    (session, expiry, range) scored or counted twice refuses.

    Params (:attr:`_PARAMS`, all required): ``arms``, ``comparisons``, ``pit_bins``, ``n_boot``,
    ``seed``, ``alpha_family``, ``resolution_factor`` (the ``BlockedComparison`` knobs),
    ``loss_intervals`` (``null``, or ``ThresholdWeightedCrps`` intervals) and ``unit`` (the
    independent unit of the comparison: ``month`` or ``quarter`` of the session).
    """

    _PARAMS = ("arms", "comparisons", "pit_bins", "n_boot", "seed", "alpha_family", "resolution_factor",
               "loss_intervals", "unit")
    #: The PIT uniform is ``k / _V_STEPS`` for a whole k drawn in [1, _V_STEPS): every such k and the
    #: quotient are exact doubles, so the uniform is strictly inside (0, 1) at a double's 53-bit resolution.
    _V_STEPS = 2 ** 53

    def __init__(self, params):
        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.arms = distinct_names(p["arms"], f"{owner}: arms")
        pairs = p["comparisons"]
        if (not isinstance(pairs, list) or not pairs
                or not all(isinstance(c, list) and len(c) == 2 and c[0] != c[1] and set(c) <= set(self.arms)
                           for c in pairs)):
            raise ValueError(f"{owner}: comparisons must be a non-empty list of [arm, other arm], got {pairs!r}")
        self.comparisons = {f"{a}-{b}": (a, b) for a, b in pairs}
        if len(self.comparisons) != len(pairs):
            raise ValueError(f"{owner}: comparisons repeat a key")
        self.calibration = PitCalibration(p["pit_bins"])
        self.blocked = BlockedComparison(n_boot=p["n_boot"], seed=p["seed"], alpha_family=p["alpha_family"],
                                      keys=list(self.comparisons), resolution_factor=p["resolution_factor"])
        intervals = p["loss_intervals"]
        self.weighted = None if intervals is None else ThresholdWeightedCrps(intervals)
        if p["unit"] not in _UNITS:
            raise ValueError(f"{owner}: unit must be one of {sorted(_UNITS)}, got {p['unit']!r}")
        self.unit = p["unit"]
        import numpy as np

        self._stream = np.random.default_rng(p["seed"])
        self.rows, self.empty, self._seen = [], [], set()

    def add(self, snapshot, simulated, realized):
        """Score one snapshot. ``simulated`` maps arm -> measure -> draws; ``realized`` maps measure -> value."""
        if set(simulated) != set(self.arms):
            raise ValueError(f"simulated arms {sorted(simulated)} are not the declared arms {self.arms}")
        for measure in _MEASURES:
            if not number_ok(realized[measure]):
                raise ValueError(f"realized {measure} must be a finite number, got {realized[measure]!r}")
        key = self._new_key(snapshot)
        session, expiry = key[0], key[1]
        dists = {(arm, m): SampleDistribution([float(x) for x in simulated[arm][m]])
                 for arm in self.arms for m in _MEASURES}
        scores = {arm: {} for arm in self.arms}
        for (arm, measure), dist in dists.items():
            y = realized[measure]
            scores[arm][measure] = {key: (Crps() if key == "crps" else self.weighted).score(dist, y)
                                    for key in self._score_keys(measure)}
        # drawn after every input check and every CRPS, so a refused snapshot does not move the stream
        v = {m: int(self._stream.integers(1, self._V_STEPS)) / self._V_STEPS for m in _MEASURES}
        for (arm, measure), dist in dists.items():
            scores[arm][measure]["pit"] = dist.randomized_pit(realized[measure], v[measure])
        self._seen.add(key)
        self.rows.append({"session": session, "expiry": expiry, "range": snapshot["range"],
                          "realized": {m: float(realized[m]) for m in _MEASURES}, "v": v, "scores": scores})

    def add_empty(self, snapshot):
        """Count a snapshot with no kept options: not scored (0 against 0 would dilute every mean), but reported."""
        key = self._new_key(snapshot)
        self._seen.add(key)
        self.empty.append({"session": key[0], "expiry": key[1], "range": key[2]})

    def _new_key(self, snapshot):
        """Return the snapshot's (session, expiry, range) after refusing the pooled name or a repeat."""
        if snapshot["range"] == _POOLED:
            raise ValueError(f"a range may not be named {_POOLED!r}: it names the pooled block")
        return _new_snapshot_key(snapshot, self._seen)

    @staticmethod
    def load_periods(path, sha256, pointer):
        """Return the regime periods {name: [first, last]} (inclusive) at a JSON pointer of a pinned file."""
        with open(path, "rb") as handle:
            raw = handle.read()
        if hashlib.sha256(raw).hexdigest() != sha256:
            raise ValueError(f"{path} does not match its pinned sha256")
        node = json_pointer(json.loads(raw), pointer, str(path))
        if not isinstance(node, dict):
            raise ValueError(f"{path}: the periods at {pointer!r} must be an object {{name: [first, last]}}")
        periods = {}
        for name, span in node.items():
            first, last = (iso_day(v, f"period {name}") for v in span)
            if first > last:
                raise ValueError(f"period {name} ends before it starts")
            periods[name] = (first, last)
        return periods

    def summary(self, periods=None):
        """Return {range or "all": {period or "all": block}}; see the class docstring for a block."""
        periods = dict(periods or {})
        if _POOLED in periods:
            raise ValueError(f"a period may not be named {_POOLED!r}: it names the pooled block")
        ranges = sorted({row["range"] for row in [*self.rows, *self.empty]})
        ordered = sorted(self.rows, key=lambda r: (r["session"], r["expiry"], r["range"]))
        out = {}
        for label in [_POOLED, *ranges]:
            out[label] = {}
            for name in [_POOLED, *periods]:
                def inside(r):
                    return ((label == _POOLED or r["range"] == label)
                            and (name == _POOLED or periods[name][0] <= r["session"] <= periods[name][1]))
                out[label][name] = self._block([r for r in ordered if inside(r)],
                                               sum(1 for r in self.empty if inside(r)))
        return out

    def _block(self, rows, empty):
        """Means, calibration and comparisons of one set of snapshots; ``empty`` counts the unscored ones."""
        block = {"snapshots": len(rows), "snapshots_empty": empty, "mean": {}, "calibration": {}, "comparisons": {}}
        for arm in self.arms:
            block["mean"][arm], block["calibration"][arm] = {}, {}
            for measure in _MEASURES:
                entries = [r["scores"][arm][measure] for r in rows]
                block["mean"][arm][measure] = {
                    key: (math.fsum(e[key] for e in entries) / len(entries) if entries else None)
                    for key in self._score_keys(measure)}
                pits = [e["pit"] for e in entries]
                block["calibration"][arm][measure] = {"pit_ks": self.calibration.evaluate(pits),
                                                      "berkowitz": BerkowitzTest().evaluate(pits)}
        for measure in _MEASURES:
            block["comparisons"][measure] = {}
            for key, (a, b) in self.comparisons.items():
                sums = {}
                for r in rows:
                    unit = _UNITS[self.unit](r["session"])
                    sums[unit] = sums.get(unit, 0.0) + (r["scores"][b][measure]["crps"]
                                                        - r["scores"][a][measure]["crps"])
                if len(sums) < MIN_INDEPENDENT_UNITS:
                    block["comparisons"][measure][key] = {
                        "key": key, "level": self.blocked.level, "n_units": len(sums), "mean": None,
                        "p_value": None, "bound": None, "rejects": None,
                        "reason": f"{len(sums)} {self.unit} units, fewer than {MIN_INDEPENDENT_UNITS}"}
                else:
                    block["comparisons"][measure][key] = {**self.blocked.test(sums, key), "reason": None}
        return block

    def _score_keys(self, measure):
        """Return the scores a measure carries: ``crps``, plus ``twcrps`` for the loss when intervals are declared."""
        return ("crps", "twcrps") if measure == "loss" and self.weighted is not None else ("crps",)


class PairCoItm:
    """Per pair of stocks: how often both finished in the money against how often the draws say so.

    A stock is in the money in a snapshot when any of its kept options finished in the money
    (realized) or crossed (a scenario). Pairs are grouped by ``stats.quantile_edges`` of the fitted
    correlations over every pair of the year's coordinates (``groups`` equal-count groups), fixed at
    construction, before any outcome; a pair's group is ``stats.quantile_bin`` of its rho. Tied
    correlations (zero links below the overlap rule tie at 0) or too few pairs leave fewer than
    ``groups`` distinct groups: :meth:`summary` reports that as ``groups_collapsed`` and lists every
    group, empty ones included. A (session, expiry, range) counted twice refuses.

    Params (:attr:`_PARAMS`): ``groups`` (an integer >= 2).
    """

    _PARAMS = ("groups",)

    def __init__(self, params, coordinates, rho):
        import numpy as np

        owner = type(self).__name__
        p = _checked(owner, params, self._PARAMS)
        self.groups = int_at_least(owner, "groups", p["groups"], 2)
        self.coordinates = distinct_names(list(coordinates), f"{owner}: coordinates")
        rho = np.asarray(rho, dtype=float)
        n = len(self.coordinates)
        if (rho.shape != (n, n) or not np.all(np.isfinite(rho))
                or not np.allclose(rho, rho.T, rtol=0, atol=_SYMMETRY_ATOL)):
            raise ValueError(f"{owner}: rho must be a finite symmetric {n} x {n} matrix")
        self.rho = rho
        self.edges = stats.quantile_edges(rho[np.triu_indices(n, 1)].tolist(), self.groups)
        self.collapsed = (len(self.edges) != self.groups - 1
                          or any(a >= b for a, b in zip(self.edges, self.edges[1:])))
        self._index = {c: i for i, c in enumerate(self.coordinates)}
        self._pairs, self._seen = {}, set()

    def add(self, snapshot, simulated, realized):
        """Count one snapshot. ``simulated``: stock -> in the money per scenario; ``realized``: stock -> bool."""
        import numpy as np

        key = _new_snapshot_key(snapshot, self._seen)
        if set(simulated) != set(realized):
            raise ValueError("simulated and realized must name the same stocks")
        stray = sorted(set(simulated) - set(self._index))
        if stray:
            raise ValueError(f"stocks {stray} are not among the fitted coordinates")
        stocks = sorted(simulated, key=self._index.get)
        self._seen.add(key)
        if len(stocks) < 2:
            return
        draws = np.vstack([np.asarray(simulated[s], dtype=bool) for s in stocks]).astype(float)
        together = draws @ draws.T / draws.shape[1]
        for i, j in zip(*np.triu_indices(len(stocks), 1)):
            a, b = stocks[i], stocks[j]
            entry = self._pairs.setdefault((a, b), {"snapshots": 0, "simulated": 0.0, "realized": 0})
            entry["snapshots"] += 1
            entry["simulated"] += float(together[i, j])
            entry["realized"] += int(bool(realized[a]) and bool(realized[b]))

    def pairs(self):
        """Return one row per pair seen: a, b, rho, group, snapshots, simulated (expected) and realized counts."""
        rows = []
        for (a, b), entry in sorted(self._pairs.items(), key=lambda kv: (self._index[kv[0][0]],
                                                                          self._index[kv[0][1]])):
            rho = float(self.rho[self._index[a], self._index[b]])
            rows.append({"a": a, "b": b, "rho": rho, "group": stats.quantile_bin(rho, self.edges), **entry})
        return rows

    def summary(self):
        """Return the edges, ``groups_collapsed`` and {group: pairs, pair_snapshots, simulated, realized}.

        Every group 0 .. groups - 1 is listed, an empty one with zeros.
        """
        out = {str(g): {"pairs": 0, "pair_snapshots": 0, "simulated": 0.0, "realized": 0}
               for g in range(self.groups)}
        for row in self.pairs():
            group = out[str(row["group"])]
            group["pairs"] += 1
            group["pair_snapshots"] += row["snapshots"]
            group["simulated"] += row["simulated"]
            group["realized"] += row["realized"]
        return {"edges": list(self.edges), "groups_collapsed": self.collapsed, "groups": out}
