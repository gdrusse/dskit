"""Dated cash dividends known point in time, and the discrete-dividend forward (ADR-0336).

A cash dividend is a dated payment: the holder at the close before its ex-date
is owed ``amount`` per share, paid in cash on its pay date. What a decision may
use is only what had been declared by then, so every event carries the date it
became known (``known_at``) and :meth:`DividendSchedule.known` filters on it.

A source that records no declaration dates cannot be point in time by itself.
It must state the assumption instead: ``assume_known_sessions_before_ex`` = N
places each such event's ``known_at`` N sessions before its ex-date on a stated
session calendar, and flags the event ``declaration_assumed`` so a reader can
tell an assumed date from a recorded one. Without the param such a source
refuses; it never silently becomes "known forever".

:func:`discrete_dividend_forward` is the forward of a share paying known
discrete cash: ``F = (S - PV(D)) * exp(r * T)``. Dates are ISO
``YYYY-MM-DD`` strings throughout; discounting is continuous at act/365
(:data:`~dskit.pipeline.option_exposure.DAYS_PER_YEAR`). Every refusal is a
``ValueError`` whose message starts with a stable code; a params problem is a
:class:`~dskit.pipeline.base.ConfigError`. Import cost: stdlib only.
"""

import math
from dataclasses import dataclass, replace
from datetime import date

from dskit.pipeline.base import ConfigError
from dskit.pipeline.node import check_int_param, reject_unknown_params
from dskit.pipeline.option_exposure import DAYS_PER_YEAR
from dskit.pipeline.records import number_ok, price_ok

__all__ = ["DividendEvent", "DividendSchedule", "canonical_date", "discrete_dividend_forward"]

#: The row fields every event needs, and the ones it may also carry.
EVENT_FIELDS = ("symbol", "ex_date", "pay_date", "amount")
OPTIONAL_EVENT_FIELDS = ("record_date", "known_at")


def canonical_date(value):
    """Return ``value`` as a ``date`` if it is a canonical ISO ``YYYY-MM-DD`` string, else ``None``.

    The one owner of the canonical-date test; callers phrase their own refusal.
    """
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None
        if parsed.isoformat() == value:
            return parsed
    return None


def _iso(value, what):
    """Return ``value`` if it is a canonical ISO date string, else refuse."""
    if canonical_date(value) is None:
        raise ValueError(f"dividend_date_invalid: {what} must be an ISO YYYY-MM-DD date, got {value!r}")
    return value


def _days(start, end):
    """Return the calendar days from one ISO date to another."""
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _rate(rate):
    """Return ``rate`` if it is a finite real number, else refuse."""
    if not number_ok(rate):
        raise ValueError(f"dividend_rate_invalid: rate must be a finite number, got {rate!r}")
    return rate


@dataclass(frozen=True)
class DividendEvent:
    """One cash dividend: who pays, when it goes ex, when it pays and when it was known.

    Parameters
    ----------
    symbol : str
        The paying name (non-empty).
    ex_date : str
        ISO date. A holder at the close before ``ex_date`` is owed the cash.
    pay_date : str or None
        ISO date the cash is paid, ``ex_date <= pay_date``; ``None`` means the
        pay date is not announced (owner answer of 2026-12-01): the event is
        owed but not dated, and :meth:`DividendSchedule.present_value` refuses it.
    amount : float
        Cash per share, finite and ``>= 0``. ``None`` refuses
        (``dividend_amount_missing``); it is never read as zero.
    record_date : str, optional
        ISO date with ``ex_date <= record_date <= pay_date``.
    known_at : str, optional
        ISO date the event was declared (first knowable), ``<= ex_date``
        (``dividend_declared_after_ex`` otherwise). ``None`` only
        before a :class:`DividendSchedule` places it by its policy.
    declaration_assumed : bool, optional
        True when ``known_at`` was placed by the schedule's
        ``assume_known_sessions_before_ex`` policy, not recorded by the source.

    Examples
    --------
    A declared 0.50 dividend::

        event = DividendEvent("AAA", "2026-03-10", "2026-03-31", 0.5,
                              known_at="2026-02-20")
        event.declaration_assumed   # False
    """

    symbol: str
    ex_date: str
    pay_date: str
    amount: float
    record_date: str = None
    known_at: str = None
    declaration_assumed: bool = False

    def __post_init__(self):
        """Refuse an event with any invalid field (stable code first)."""
        if not isinstance(self.symbol, str) or not self.symbol:
            raise ValueError(f"dividend_symbol_invalid: symbol must be a non-empty string, "
                             f"got {self.symbol!r}")
        _iso(self.ex_date, "ex_date")
        if self.pay_date is not None:
            _iso(self.pay_date, "pay_date")
        if self.amount is None:
            raise ValueError(f"dividend_amount_missing: {self.symbol} ex {self.ex_date} has no amount")
        if not number_ok(self.amount) or self.amount < 0:
            raise ValueError(f"dividend_amount_invalid: amount must be a finite number >= 0, "
                             f"got {self.amount!r}")
        record = self.ex_date if self.record_date is None else _iso(self.record_date, "record_date")
        if not self.ex_date <= record <= (record if self.pay_date is None else self.pay_date):
            raise ValueError(f"dividend_dates_out_of_order: need ex_date <= record_date <= pay_date, "
                             f"got {self.ex_date} / {self.record_date} / {self.pay_date}")
        if self.known_at is not None:
            if _iso(self.known_at, "known_at") > self.ex_date:
                raise ValueError(f"dividend_declared_after_ex: {self.symbol} ex {self.ex_date} "
                                 f"was declared {self.known_at}, after its ex-date")
        if not isinstance(self.declaration_assumed, bool):
            raise ValueError("dividend_row_invalid: declaration_assumed must be a bool")

    @classmethod
    def from_row(cls, row):
        """Build an event from one source row.

        Parameters
        ----------
        row : dict
            Exactly :data:`EVENT_FIELDS` (``amount`` may be absent, which
            refuses as a missing amount) plus any of
            :data:`OPTIONAL_EVENT_FIELDS`; any other key refuses.

        Returns
        -------
        DividendEvent
            The validated event, ``declaration_assumed`` False.

        Raises
        ------
        ValueError
            ``dividend_row_invalid`` for a non-mapping or a wrong key set, or
            any of the event's own field refusals.
        """
        if not isinstance(row, dict):
            raise ValueError(f"dividend_row_invalid: a row must be a mapping, got {type(row).__name__}")
        keys = set(row) | {"amount"}
        required = set(EVENT_FIELDS)
        if not required <= keys or keys - required - set(OPTIONAL_EVENT_FIELDS):
            raise ValueError(f"dividend_row_invalid: fields {sorted(row)}, need {list(EVENT_FIELDS)} "
                             f"and optionally {list(OPTIONAL_EVENT_FIELDS)}")
        return cls(**{k: row.get(k) for k in EVENT_FIELDS + OPTIONAL_EVENT_FIELDS})


class DividendSchedule:
    """Every dividend event of a source: validated, ordered and read point in time.

    Parameters
    ----------
    events : iterable of dict or DividendEvent
        Source rows (see :meth:`DividendEvent.from_row`) or built events.
        A duplicate ``(symbol, ex_date)`` refuses (``dividend_duplicate``).
    params : dict, optional
        ``assume_known_sessions_before_ex`` (int >= 0, optional): the
        declaration policy for events without ``known_at``. Required as soon
        as one such event exists (else ``declaration_policy_missing``, a
        ``ConfigError``).
    sessions : list of str, optional
        Strictly increasing ISO session dates the policy counts back on;
        required with the policy. An assumed event's ex-date must be one of
        them, with at least N sessions before it.

    Examples
    --------
    A source without declaration dates, assumed known two sessions early::

        schedule = DividendSchedule(
            [{"symbol": "AAA", "ex_date": "2026-03-10", "pay_date": "2026-03-31",
              "amount": 1.0}],
            {"assume_known_sessions_before_ex": 2},
            sessions=["2026-03-05", "2026-03-06", "2026-03-09", "2026-03-10"])
        schedule.events[0].known_at   # "2026-03-06"
        schedule.present_value("AAA", "2026-03-06", "2026-06-19", 0.0)   # 1.0
    """

    _PARAMS = ("assume_known_sessions_before_ex",)

    def __init__(self, events, params=None, sessions=None):
        params = {} if params is None else params
        problems = self.validate_params(params)
        if problems:
            raise ConfigError([f"{type(self).__name__}: {p}" for p in problems])
        self.params = dict(params)
        if isinstance(events, (str, bytes, dict)):
            raise ValueError("dividend_row_invalid: events must be a list of rows or events")
        built = [e if isinstance(e, DividendEvent) else DividendEvent.from_row(e) for e in events]
        undeclared = [e for e in built if e.known_at is None]
        if undeclared:
            self._require_policy(undeclared[0])
            calendar = self._sessions(sessions)     # validated once, not once per event
            built = [self._assume(e, calendar, sessions) if e.known_at is None else e for e in built]
        seen = set()
        for event in built:
            key = (event.symbol, event.ex_date)
            if key in seen:
                raise ValueError(f"dividend_duplicate: {event.symbol} goes ex twice on {event.ex_date}")
            seen.add(key)
        self.events = tuple(sorted(built, key=lambda e: (e.ex_date, e.symbol)))

    @classmethod
    def validate_params(cls, params):
        """Return every problem a params mapping has (default-deny; all optional)."""
        if not isinstance(params, dict):
            return [f"params must be a mapping, got {type(params).__name__}"]
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        if "assume_known_sessions_before_ex" in params:
            value = params["assume_known_sessions_before_ex"]
            if isinstance(value, float):
                problems.append(f"assume_known_sessions_before_ex must be an int >= 0, got {value!r}")
            else:
                check_int_param(problems, "assume_known_sessions_before_ex", value, ge=0)
        return problems

    def _require_policy(self, event):
        """Refuse an undeclared ``event`` when no declaration policy is stated."""
        if "assume_known_sessions_before_ex" not in self.params:
            raise ConfigError([f"{type(self).__name__}: declaration_policy_missing: {event.symbol} ex "
                               f"{event.ex_date} has no known_at; state assume_known_sessions_before_ex"])

    def _assume(self, event, calendar, sessions):
        """Place an undeclared event's ``known_at`` on the validated ``calendar`` by the policy and flag it."""
        if event.ex_date not in calendar:
            raise ValueError(f"dividend_ex_not_a_session: {event.symbol} ex {event.ex_date}")
        back = calendar[event.ex_date] - self.params["assume_known_sessions_before_ex"]
        if back < 0:
            raise ValueError(f"declaration_before_calendar: {event.symbol} ex {event.ex_date} needs "
                             f"{self.params['assume_known_sessions_before_ex']} earlier sessions")
        return replace(event, known_at=sessions[back], declaration_assumed=True)

    @staticmethod
    def _sessions(sessions):
        """Return ``{session: index}`` for a strictly increasing ISO calendar, else refuse."""
        if sessions is None:
            raise ValueError("dividend_sessions_missing: the declaration policy needs a session calendar")
        if not isinstance(sessions, (list, tuple)):
            raise ValueError("dividend_sessions_invalid: sessions must be a list of ISO dates")
        try:
            for day in sessions:
                _iso(day, "session")
        except ValueError as exc:
            raise ValueError(f"dividend_sessions_invalid: {exc}") from exc
        if any(a >= b for a, b in zip(sessions, sessions[1:])):
            raise ValueError("dividend_sessions_invalid: sessions must be strictly increasing")
        return {day: i for i, day in enumerate(sessions)}

    def known(self, asof):
        """Return the events declared by ``asof`` (``known_at <= asof``), in schedule order.

        Parameters
        ----------
        asof : str
            ISO date of the decision.

        Returns
        -------
        tuple of DividendEvent

        Raises
        ------
        ValueError
            ``dividend_date_invalid`` for a non-ISO ``asof``.
        """
        _iso(asof, "asof")
        return tuple(e for e in self.events if e.known_at <= asof)

    def in_window(self, symbol, after, through):
        """Return ``symbol``'s events with ``after < ex_date <= through``, known or not.

        Parameters
        ----------
        symbol : str
            The paying name.
        after, through : str
            ISO dates, ``after <= through``: a holder from the close of
            ``after`` to the close of ``through`` is owed exactly these.

        Returns
        -------
        tuple of DividendEvent

        Raises
        ------
        ValueError
            ``dividend_date_invalid``, or ``dividend_window_inverted`` when
            ``through`` precedes ``after``.
        """
        _iso(after, "after")
        _iso(through, "through")
        if through < after:
            raise ValueError(f"dividend_window_inverted: {after} > {through}")
        return tuple(e for e in self.events
                     if e.symbol == symbol and after < e.ex_date <= through)

    def present_value(self, symbol, asof, expiry, rate):
        """Return the value at ``asof`` of ``symbol``'s known dividends going ex by ``expiry``.

        Each event known at ``asof`` with ``asof < ex_date <= expiry`` is
        discounted from its pay date: ``amount * exp(-rate * days / 365)``.

        Parameters
        ----------
        symbol : str
            The paying name.
        asof, expiry : str
            ISO dates, ``asof <= expiry``.
        rate : float
            Continuously compounded rate (finite; 0 gives the plain sum).

        Returns
        -------
        float
            The present value per share, ``0.0`` when nothing is owed.

        Raises
        ------
        ValueError
            ``dividend_date_invalid``, ``dividend_window_inverted``,
            ``dividend_rate_invalid``, or ``dividend_pay_date_unknown`` when a
            due event's pay date is not announced (it cannot be discounted).
        """
        _rate(rate)
        known = {(e.symbol, e.ex_date) for e in self.known(asof)}
        due = [e for e in self.in_window(symbol, asof, expiry) if (e.symbol, e.ex_date) in known]
        for event in due:
            if event.pay_date is None:
                raise ValueError(f"dividend_pay_date_unknown: {event.symbol} ex {event.ex_date} has "
                                 f"no announced pay date to discount from")
        return math.fsum(e.amount * math.exp(-rate * _days(asof, e.pay_date) / DAYS_PER_YEAR)
                         for e in due)


def discrete_dividend_forward(spot, dividend_pv, rate, years):
    """Return the forward of a share paying known discrete cash: ``(S - PV(D)) * exp(r T)``.

    Parameters
    ----------
    spot : float
        Positive finite spot price.
    dividend_pv : float
        Present value of the dividends owed before expiry (finite, ``>= 0``,
        below ``spot``), e.g. :meth:`DividendSchedule.present_value`.
    rate : float
        Continuously compounded rate (finite).
    years : float
        Time to expiry in years (finite, ``>= 0``).

    Returns
    -------
    float
        The forward price.

    Raises
    ------
    ValueError
        ``forward_spot_invalid``, ``dividend_pv_invalid``,
        ``dividend_pv_exceeds_spot`` (``PV(D) >= S``), ``dividend_rate_invalid``
        or ``forward_years_invalid``.

    Examples
    --------
    A 2.00 dividend PV on a 100 spot, half a year at 5%::

        discrete_dividend_forward(100.0, 2.0, 0.05, 0.5)   # 100.4808818...
    """
    if not price_ok(spot):
        raise ValueError(f"forward_spot_invalid: spot must be a positive finite number, got {spot!r}")
    if not number_ok(dividend_pv) or dividend_pv < 0:
        raise ValueError(f"dividend_pv_invalid: dividend_pv must be a finite number >= 0, "
                         f"got {dividend_pv!r}")
    if dividend_pv >= spot:
        raise ValueError(f"dividend_pv_exceeds_spot: PV(D) {dividend_pv!r} >= spot {spot!r}")
    _rate(rate)
    if not number_ok(years) or years < 0:
        raise ValueError(f"forward_years_invalid: years must be a finite number >= 0, got {years!r}")
    return (spot - dividend_pv) * math.exp(rate * years)
