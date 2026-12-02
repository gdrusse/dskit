"""Matched control arms built on the treatment's own entry dates (ADR-0337 item 3).

An implemented book can look good for reasons that have nothing to do with
its choices: it reserved capital that would have earned interest anyway, it
was sized larger in a calm stretch, or it simply carried more tail risk than
a plainer rule. :class:`ControlArms` asks the plainer rules the same question
on the same dates. From each realized treatment entry (its P&L, its maximum
loss and the capital it reserved) it builds four arms:

* ``cash`` — the reserved capital earning ``cash_rate`` (act/365 simple, the
  divisor of :data:`~dskit.pipeline.option_exposure.DAYS_PER_YEAR`) over the
  calendar days the entry was held;
* ``fixed`` — every entry resized to the same maximum loss
  ``fixed_max_loss``: the treatment's P&L times ``fixed_max_loss / max_loss``;
* ``cvar_matched`` — the fixed arm scaled by ``k = CVaR(treatment) /
  CVaR(fixed)``, both by :func:`~dskit.pipeline.stats.lower_tail_mean` at
  ``cvar_alpha``, so its tail loss equals the treatment's; the equality is
  checked to the printed cent and refused otherwise;
* ``capital_matched`` — the fixed arm scaled so that the capital it reserves
  in total equals the treatment's.

It reports treatment minus each arm, in total and per entry on average, with
a session-block interval: entries on one date share a session, consecutive
``block_sessions`` sessions form one unit, and
:class:`~dskit.pipeline.mean_interval.ClusterBootstrapInterval` (the
clustered-mean owner) resamples whole units. When that owner refuses (too few
units, no spread) the interval is ``None`` and the refusal is stated beside
it. Nothing here ranks the arms or names a winner: the comparison is
descriptive, and the owner's economic protocol decides what it means.

When ``attempts`` names a ledger, the comparison is recorded through
:class:`~dskit.pipeline.attempts.AttemptRegistry` under its family, keyed by
the knobs, so a re-run updates the cell and does not add one.

Import cost: stdlib plus pipeline core modules.
"""

import math
from datetime import date

from dskit.pipeline.attempts import AttemptRegistry
from dskit.pipeline.mean_interval import (
    DEFAULT_LEVEL,
    DEFAULT_REPLICATES,
    DEFAULT_SEED,
    ClusterBootstrapInterval,
    MeanEvidence,
)
from dskit.pipeline.node import Node, check_int_param, check_number_param, reject_unknown_params
from dskit.pipeline.option_exposure import DAYS_PER_YEAR
from dskit.pipeline.records import number_ok
from dskit.pipeline.stats import lower_tail_mean

__all__ = ["ControlArms"]


class ControlArms(Node):
    """Cash, fixed-size, CVaR-matched and capital-matched arms against the treatment (ADR-0337).

    See the module docstring for the arms, the session-block interval and the attempt record.
    A row whose P&L is null is not realized: it is counted in ``n_unrealized`` and left out.

    Parameters
    ----------
    key : str
        Pipeline node key.
    params : dict
        REQUIRED: ``fields`` (exactly :attr:`FIELD_ROLES` mapped to the row's column names:
        ``date`` and ``close_date`` ISO dates, ``pnl``, ``max_loss`` and ``capital`` in dollars),
        ``cash_rate`` (finite annual rate in ``[-1, 1]``), ``fixed_max_loss`` (positive dollars),
        ``cvar_alpha`` (in ``(0, 1)``) and ``block_sessions`` (int >= 1). Optional:
        ``replicates`` (int >= 1), ``seed`` (int) and ``level`` (in ``(0, 1)``), defaulting to
        :mod:`~dskit.pipeline.mean_interval`'s named defaults, and ``attempts``
        (``{"path", "family"}``, the attempt ledger and the family recorded in it).

    Inputs
    ------
    ``trades``
        The treatment's entries, one row each.

    Outputs
    -------
    ``arms``
        One row per realized entry, in input order: ``date``, ``close_date``, ``treatment`` and
        one P&L per arm in :attr:`ARMS`.
    ``summary``
        ``n_entries``, ``n_unrealized``, ``n_sessions``, ``n_units``, ``total_usd`` per arm and
        the treatment, ``scale`` (the fixed arm's per-entry factors and the two matching
        scalars), ``cvar_usd``, ``capital_usd``, ``comparisons`` (per arm:
        ``total_difference_usd``, ``mean_difference_usd``, ``interval`` and
        ``interval_refused``) and, with ``attempts``, ``attempt``.

    Raises
    ------
    ConfigError
        At construction, on any param problem.

    Examples
    --------
    Compare a ledger's closed trades with the four arms::

        node = ControlArms("arms", {
            "fields": {"date": "open_date", "close_date": "close_date", "pnl": "pnl_usd",
                       "max_loss": "max_loss_usd", "capital": "max_loss_usd"},
            "cash_rate": 0.04, "fixed_max_loss": 1000.0, "cvar_alpha": 0.9,
            "block_sessions": 5})
        out = node.run(None, {"trades": ledger_out["trades"]})
        out["summary"]["comparisons"]["cvar_matched"]["total_difference_usd"]
    """

    role = "transform"
    kind = "control_arms"
    outputs = ("arms", "summary")
    _REQUIRED = ("fields", "cash_rate", "fixed_max_loss", "cvar_alpha", "block_sessions")
    _OPTIONAL = ("replicates", "seed", "level", "attempts")
    _PARAMS = _REQUIRED + _OPTIONAL
    #: What each name in ``fields`` means.
    FIELD_ROLES = ("date", "close_date", "pnl", "max_loss", "capital")
    #: The arms, in report order.
    ARMS = ("cash", "fixed", "cvar_matched", "capital_matched")
    ATTEMPT_KEYS = ("path", "family")
    #: Largest annual cash rate magnitude accepted.
    MAX_CASH_RATE = 1.0
    NO_ENTRIES = "no_entries"
    PNL_NOT_FINITE = "pnl_not_finite"
    MAX_LOSS_NOT_POSITIVE = "max_loss_not_positive"
    CAPITAL_NEGATIVE = "capital_negative"
    DATE_MALFORMED = "date_malformed"
    CVAR_UNMATCHABLE = "cvar_unmatchable"
    CVAR_MISMATCH = "cvar_mismatch"
    CAPITAL_UNMATCHABLE = "capital_unmatchable"
    REFUSALS = (NO_ENTRIES, PNL_NOT_FINITE, MAX_LOSS_NOT_POSITIVE, CAPITAL_NEGATIVE, DATE_MALFORMED,
                CVAR_UNMATCHABLE, CVAR_MISMATCH, CAPITAL_UNMATCHABLE)

    @classmethod
    def validate_params(cls, params):
        """Return every problem ``params`` has (default-deny; see the class docstring)."""
        if not isinstance(params, dict):
            return [f"params must be a mapping, got {type(params).__name__}"]
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        missing = [name for name in cls._REQUIRED if name not in params]
        if missing:
            problems.append(f"missing required param(s) {missing}")
        fields = params.get("fields")
        if "fields" in params and (
                not isinstance(fields, dict) or set(fields) != set(cls.FIELD_ROLES)
                or any(not isinstance(v, str) or not v for v in fields.values())):
            problems.append(f"fields must map exactly {list(cls.FIELD_ROLES)} to column names, "
                            f"got {fields!r}")
        if "cash_rate" in params:
            check_number_param(problems, "cash_rate", params["cash_rate"],
                               lower=-cls.MAX_CASH_RATE, upper=cls.MAX_CASH_RATE)
        if "fixed_max_loss" in params:
            check_number_param(problems, "fixed_max_loss", params["fixed_max_loss"],
                               lower=0.0, upper=math.inf)
            if number_ok(params["fixed_max_loss"]) and not params["fixed_max_loss"] > 0:
                problems.append("fixed_max_loss must be positive")
        for name in ("cvar_alpha", "level"):
            if name in params:
                value = params[name]
                check_number_param(problems, name, value, lower=0.0, upper=1.0)
                if number_ok(value) and not 0.0 < value < 1.0:
                    problems.append(f"{name} must lie strictly inside (0, 1), got {value!r}")
        for name in ("block_sessions", "replicates"):
            if name in params:
                check_int_param(problems, name, params[name], ge=1)
        if "seed" in params and (type(params["seed"]) is not int):
            problems.append(f"seed must be an int, got {params['seed']!r}")
        attempts = params.get("attempts")
        if "attempts" in params and (
                not isinstance(attempts, dict) or set(attempts) != set(cls.ATTEMPT_KEYS)
                or any(not isinstance(v, str) or not v for v in attempts.values())):
            problems.append(f"attempts must hold exactly {list(cls.ATTEMPT_KEYS)} as non-empty "
                            f"strings, got {attempts!r}")
        return problems

    def run(self, ctx, inputs):
        """Build the arms, compare the treatment with each and record the attempt if asked.

        Raises
        ------
        ValueError
            Starting with a code of :attr:`REFUSALS`: no realized entry, a malformed entry, a P&L
            whose scaling to the fixed arm overflows (``pnl_not_finite``), a
            tail that cannot be matched (a CVaR that is not a loss), a treatment that reserved no
            capital in total (``capital_unmatchable``) or a match that misses the treatment's
            CVaR at the printed cent.
        """
        entries, unrealized = self._entries(inputs["trades"])
        p = self.params
        fixed_scale = [p["fixed_max_loss"] / e["max_loss"] for e in entries]
        treatment = [e["pnl"] for e in entries]
        fixed = [pnl * s for pnl, s in zip(treatment, fixed_scale, strict=True)]
        if not all(math.isfinite(v) for v in fixed):
            raise ValueError(f"{self.PNL_NOT_FINITE}: scaling the P&L to fixed_max_loss "
                             f"{p['fixed_max_loss']!r} overflows")
        k = self._cvar_scale(treatment, fixed)
        capital = math.fsum(e["capital"] for e in entries)
        fixed_capital = math.fsum(e["capital"] * s for e, s in zip(entries, fixed_scale, strict=True))
        c = self._capital_scale(capital, fixed_capital)
        arms = {"cash": [e["capital"] * p["cash_rate"] * e["days"] / DAYS_PER_YEAR for e in entries],
                "fixed": fixed, "cvar_matched": [k * v for v in fixed],
                "capital_matched": [c * v for v in fixed]}
        rows = [{"date": e["date"], "close_date": e["close_date"], "treatment": e["pnl"],
                 **{arm: arms[arm][i] for arm in self.ARMS}} for i, e in enumerate(entries)]
        units = self._units([e["date"] for e in entries])
        summary = {
            "n_entries": len(entries), "n_unrealized": unrealized,
            "n_sessions": len({e["date"] for e in entries}), "n_units": len(set(units)),
            "total_usd": {"treatment": math.fsum(treatment),
                          **{arm: math.fsum(arms[arm]) for arm in self.ARMS}},
            "scale": {"fixed": fixed_scale, "cvar_matched": k, "capital_matched": c},
            "cvar_usd": self._cvars(treatment, fixed, arms["cvar_matched"]),
            "capital_usd": {"treatment": capital, "fixed": fixed_capital,
                            "capital_matched": c * fixed_capital},
            "comparisons": {arm: self._compare(arm, treatment, arms[arm], units) for arm in self.ARMS},
        }
        if "attempts" in p:
            summary["attempt"] = self._record(summary)
        return {"arms": rows, "summary": summary}

    def _entries(self, trades):
        """Return the realized entries in input order and the count of unrealized ones."""
        f = self.params["fields"]
        entries, unrealized = [], 0
        for index, row in enumerate(trades):
            pnl = row.get(f["pnl"])
            if pnl is None:
                unrealized += 1
                continue
            if type(pnl) is bool or not number_ok(pnl):
                raise ValueError(f"{self.PNL_NOT_FINITE}: entry {index} pnl {pnl!r}")
            loss, capital = row.get(f["max_loss"]), row.get(f["capital"])
            if type(loss) is bool or not number_ok(loss) or not loss > 0:
                raise ValueError(f"{self.MAX_LOSS_NOT_POSITIVE}: entry {index} max loss {loss!r}")
            if type(capital) is bool or not number_ok(capital) or capital < 0:
                raise ValueError(f"{self.CAPITAL_NEGATIVE}: entry {index} capital {capital!r}")
            opened, closed = self._day(row.get(f["date"]), index), self._day(row.get(f["close_date"]), index)
            if closed < opened:
                raise ValueError(f"{self.DATE_MALFORMED}: entry {index} closes {closed} before it "
                                 f"opens {opened}")
            entries.append({"date": opened.isoformat(), "close_date": closed.isoformat(),
                            "days": (closed - opened).days, "pnl": float(pnl),
                            "max_loss": float(loss), "capital": float(capital)})
        if not entries:
            raise ValueError(f"{self.NO_ENTRIES}: no realized entry among {len(trades)} row(s)")
        return entries, unrealized

    def _day(self, value, index):
        """Parse one ISO date, refusing anything else."""
        try:
            return date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError(f"{self.DATE_MALFORMED}: entry {index} date {value!r}") from None

    def _cvar_scale(self, treatment, fixed):
        """Return ``CVaR(treatment) / CVaR(fixed)``, refusing a tail that is not a loss."""
        alpha = self.params["cvar_alpha"]
        target, base = lower_tail_mean(treatment, alpha), lower_tail_mean(fixed, alpha)
        if not (target < 0 and base < 0):
            raise ValueError(f"{self.CVAR_UNMATCHABLE}: CVaR treatment {target!r} and fixed "
                             f"{base!r} must both be losses to be matched")
        return target / base

    def _capital_scale(self, capital, fixed_capital):
        """Return ``capital / fixed_capital``, refusing a treatment that reserved no capital."""
        if not (capital > 0 and fixed_capital > 0):
            raise ValueError(f"{self.CAPITAL_UNMATCHABLE}: the treatment reserved {capital!r} in total "
                             f"(fixed arm {fixed_capital!r}); a capital-matched arm needs positive capital")
        return capital / fixed_capital

    def _cvars(self, treatment, fixed, matched):
        """Return the three CVaRs, refusing a matched arm off the treatment's at the printed cent."""
        alpha = self.params["cvar_alpha"]
        out = {"treatment": lower_tail_mean(treatment, alpha), "fixed": lower_tail_mean(fixed, alpha),
               "cvar_matched": lower_tail_mean(matched, alpha)}
        if f"{out['cvar_matched']:.2f}" != f"{out['treatment']:.2f}":
            raise ValueError(f"{self.CVAR_MISMATCH}: matched {out['cvar_matched']!r} against "
                             f"treatment {out['treatment']!r}")
        return out

    def _units(self, dates):
        """Label each entry by its block of ``block_sessions`` consecutive entry sessions."""
        order = {day: i for i, day in enumerate(sorted(set(dates)))}
        return [f"block-{order[day] // self.params['block_sessions']}" for day in dates]

    def _compare(self, arm, treatment, values, units):
        """Return treatment minus ``arm``: total, mean and the session-block interval or its refusal."""
        diffs = [t - v for t, v in zip(treatment, values, strict=True)]
        out = {"total_difference_usd": math.fsum(diffs), "mean_difference_usd": math.fsum(diffs) / len(diffs),
               "interval": None, "interval_refused": None}
        p = self.params
        estimator = ClusterBootstrapInterval(replicates=p.get("replicates", DEFAULT_REPLICATES),
                                             seed=p.get("seed", DEFAULT_SEED), label=arm)
        try:
            found = estimator.interval(MeanEvidence(diffs, units=units),
                                       level=p.get("level", DEFAULT_LEVEL))
        except ValueError as exc:
            out["interval_refused"] = str(exc)
            return out
        out["interval"] = {"low": found.low, "high": found.high, "mean": found.mean,
                           "standard_error": found.standard_error, "level": found.level,
                           "independent_units": found.independent_units}
        return out

    def _record(self, summary):
        """Record this comparison under its family; return the cell id and the family count."""
        attempts, p = self.params["attempts"], self.params
        registry = AttemptRegistry(attempts["path"])
        key = {"family": attempts["family"], "kind": self.kind, "arms": list(self.ARMS),
               "fields": p["fields"], **{k: p[k] for k in self._REQUIRED if k != "fields"}}
        cell = registry.record(key, n_entries=summary["n_entries"],
                               total_difference_usd={arm: summary["comparisons"][arm]["total_difference_usd"]
                                                     for arm in self.ARMS})
        return {"family": attempts["family"], "cell": cell,
                "family_count": registry.count(family=attempts["family"])}
