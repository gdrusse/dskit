"""Greeks diagnostics over a SAVED, closed MIO run (ADR-0310 stage 2).

Diagnostics, never accounting: the books were held to expiry, so nothing here
prices, marks, sizes or reserves anything. :class:`MIOGreeksDiagnostics` is a thin
child of :class:`dskit.pipeline.option_exposure.BookGreeksReport`: it maps the
saved files to the generic inputs (the three hooks), derives the A0006 cell,
enforces the data window, and writes four new files elsewhere. All pricing, beta,
split and aggregation arithmetic is the core's.

It opens only ``result.json``, ``trades.csv``, ``daily-account.csv`` and the pinned
chain and bar parquet the result names, read-only, and writes only under
``out_dir``. It never opens ``run.log`` (RE-ENTRY "Do not"), and imports no solver,
no study or option replay. The opt-in MIODailyStockHedge adapter reuses this
read path and the core stock ledger; it derives daily inputs without writing files. Every date it may touch lies below ``sealed_from`` (and
below Path A0003's protected start): the seal is checked on the books' dates and
again by the chain reader, and bars are read only below it.

``result.json`` holds every method's P&L and cannot be read in part with the stdlib,
so the whole file is parsed; the seal and date check on the requested methods' trades
therefore runs first, before any P&L field is used (the recompute gate included).

Refusals carry stable codes (:class:`GreeksRefusal`): ``window_outside_data_rights``,
``development_seal_exceeded`` (a config's ``sealed_from`` later than
:data:`DEVELOPMENT_SEAL`), ``bad_date``, ``trades_schema``, ``out_dir_inside_run_dir``,
``input_not_closed``, ``pnl_recompute_mismatch``, ``beta_lookback_mismatch``,
``beta_min_pairs_mismatch`` (the run's ``correlation_min_pairs``), ``symbols_missing`` and
``multiplier_mismatch`` (the config's ``multiplier`` must equal the run's own solver
multiplier), (ADR-0310 A2.11) ``quote_params_missing`` and ``chain_columns_absent`` (every forward passes
:func:`~index_options.contracts.usable_parity_rows`), and (ADR-0310 A2) ``quarter_mismatch``, ``dividend_column_absent`` and
``cell_by_incomplete``; every output row carries the run's ``quarter`` and each method's summary
carries ``direction_read`` (:meth:`MIOGreeksDiagnostics._direction_read`); ``seal_crossing`` ``exclude`` drops, by dates alone, books that settle past
the seal. The per-book and per-day codes are the core's, hedge flags included. The static delta-hedge column's dividends come from the pinned bar
files' ``dividend_amount`` column when it exists (:meth:`MIOGreeksDiagnostics._hedge_dividend`
through :func:`~index_options.contracts.dividends_paid`), else every row is flagged
``dividends_absent``. Import cost: stdlib, plus pyarrow when a chain or bar file is read.
"""

import csv
import hashlib
import io
import calendar
import json
import math
import os
import re
from collections import Counter, OrderedDict
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from dskit.onboarding.artifacts import PinnedPayloadSource
from dskit.pipeline.libs.option_ledger import DailyStockHedge
from dskit.pipeline.node import JsonArtifact, atomic_write, check_int_param
from dskit.pipeline.hedge_overlay import forward_leg_net_settle, forward_leg_spot_delta
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL
from dskit.pipeline.option_exposure import (
    STOCK_HEDGE_NOTE, BookGreeks, BookGreeksReport, LegGreeks, ParityForward, StaticDeltaHedge)
from dskit.pipeline.records import number_ok
from dskit.pipeline.option_structures import structure_payoff

from .contracts import _charge_index, _charge_slice, dividends_paid, session_dividends, usable_parity_rows
from .mio_run_events import MioBookOutcomes

__all__ = ["AttestedMIOGreeksDiagnostics", "ChainQuotes", "CellRank",
           "GreeksRefusal", "MIOGreeksDiagnostics", "MIODailyStockHedge"]

#: Path A0003: the holdout opens on this session; no seal may lie beyond it.
PROTECTED_FROM = "2024-01-02"
#: The ADR's exact-match gate between a saved P&L and its recomputation, in dollars.
PNL_GATE_USD = 0.005
#: A0006 / ADR-0310 A1: a cell rank is the book expiry's position among the listed slots; weekly
#: names rank 1..8, monthly-only names 1..3. The classification horizon is
#: ``WEEKLY_MAX_RANK x WEEKLY_WINDOW_DAYS`` days.
WEEKLY_WINDOW_DAYS, WEEKLY_MAX_RANK, MONTHLY_MAX_POSITION = 7, 8, 3
#: Owner option (a): a name is weekly with at least this many non-monthly slots in the horizon.
WEEKLY_MIN_NONSTANDARD = 2
#: The ``rank_reason`` codes of a book row.
RANK_OK, RANK_NON_SLOT, RANK_OUT_OF_RANGE, RANK_NOT_LISTED = (
    "ok", "non_slot_expiry", "rank_out_of_range", "expiry_not_listed")
#: The saved files read (``run.log`` is deliberately absent).
INPUT_FILES = ("result.json", "trades.csv", "daily-account.csv")
#: The files written, under ``out_dir``.
OUTPUT_FILES = ("books.csv", "cells.csv", "exposure.csv", "greeks-summary.json")
#: Default size of the chain day cache (a node sets it by ``chain_cache_days``).
DEFAULT_CACHE_DAYS = 8
#: Chain columns read when present (``iv`` may be absent: every leg is then ``leg_no_iv``).
CHAIN_COLUMNS = ("date", "expiration", "type", "strike_raw", "bid", "ask", "iv",
                 "bid_size", "ask_size", "basis_factor")
#: The columns the shared quote filter reads: a chain file without one refuses ``chain_columns_absent``.
FILTER_COLUMNS = ("bid_size", "ask_size", "basis_factor")
#: ``seal_crossing`` values: refuse a book that settles past the seal (default), or exclude it.
SEAL_CROSSING_MODES = ("refuse", "exclude")
#: ``dividends`` values: ``required`` refuses a bar file with no ``dividend_amount``.
DIVIDEND_MODES = ("required", "optional")
_QUARTER = re.compile(r"^(\d{4})Q([1-4])$")
_DATE_FIELDS = ("decision_date", "fill_date", "expiry")
_PLACEMENT = ("run_dir", "out_dir")
#: The run's own quote params, read from ``result.json``'s bridge (never a config key).
_QUOTE_PARAMS = ("min_quote_size", "max_relative_spread")
#: The per-method counts of the parity filter, written to the summary.
_PARITY_COUNTS = ("forwards", "rows_dropped", "fell_to_spot", "fell_to_spot_by_filter")
#: Params that do not change the arithmetic, so stay out of the identity hash.
_NON_IDENTITY = (*_PLACEMENT, "chain_cache_days")


class GreeksRefusal(ValueError):
    """A refusal with a stable ``code`` (message ``"<code>: <detail>"``).

    Examples
    --------
    Raise and read a code::

        try:
            raise GreeksRefusal("input_not_closed", "result.json is absent")
        except GreeksRefusal as refusal:
            refusal.code    # -> "input_not_closed"
    """

    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code = code


class CellRank:
    """The A0006 cell rank of a book, from the expiries listed on its decision day (ADR-0310 A1).

    Slots are the listed expiries with DTE >= 1 that are a Friday, or a Thursday whose ISO
    week lists no Friday (the holiday expiry). The rank is the 1-based position of the book's
    expiry among the sorted slots, ``None`` past :data:`WEEKLY_MAX_RANK` (weekly) or
    :data:`MONTHLY_MAX_POSITION` (monthly-only). A name is weekly when at least
    :data:`WEEKLY_MIN_NONSTANDARD` slots within ``WEEKLY_MAX_RANK x WEEKLY_WINDOW_DAYS`` days
    are not standard monthly expiries (Friday on day 15-21, or Thursday on day 14-20).
    Nothing but ``listed`` is read, so no later day can change a rank.

    Examples
    --------
    A weekly name and a monthly-only name::

        CellRank().of("2021-04-05", "2021-04-16", ["2021-04-09", "2021-04-16", "2021-04-23"])
        # -> ("weekly", 2, "ok")
        CellRank().of("2021-04-05", "2021-05-21", ["2021-04-16", "2021-05-21"])
        # -> ("monthly", 2, "ok")
    """

    def of(self, decision_date, expiry, listed):
        """Return ``(cadence, rank, rank_reason)``; ``rank`` is ``None`` unless the reason is ``ok``.

        Parameters
        ----------
        decision_date, expiry : str
            ISO dates.
        listed : list of str
            The expiries listed on the decision day (and only that day).

        Returns
        -------
        tuple
            ``("weekly" | "monthly", int or None, reason)``; reason is ``ok``,
            ``non_slot_expiry``, ``rank_out_of_range`` or ``expiry_not_listed``.

        Raises
        ------
        GreeksRefusal
            ``bad_date`` when ``decision_date``, ``expiry`` or a listed entry is not a canonical
            ISO date.
        """
        start = self._day(decision_date)
        slots = self._slots(start, [self._day(e) for e in listed])
        horizon = start + timedelta(days=WEEKLY_MAX_RANK * WEEKLY_WINDOW_DAYS)
        stray = sum(not self._standard(d) for d in slots if d <= horizon)
        if stray >= WEEKLY_MIN_NONSTANDARD:
            cadence, cap = "weekly", WEEKLY_MAX_RANK
        else:
            cadence, cap = "monthly", MONTHLY_MAX_POSITION
        book = self._day(expiry)
        if expiry not in listed:
            return cadence, None, RANK_NOT_LISTED
        if book not in slots:
            return cadence, None, RANK_NON_SLOT
        position = slots.index(book) + 1
        if position > cap:
            return cadence, None, RANK_OUT_OF_RANGE
        return cadence, position, RANK_OK

    @staticmethod
    def _day(text):
        """Return ``text`` as a date, or refuse ``bad_date`` (never a bare ``ValueError``)."""
        if MIOGreeksDiagnostics._iso(text) is None:
            raise GreeksRefusal(MIOGreeksDiagnostics.BAD_DATE, f"{text!r} is not an ISO date")
        return date.fromisoformat(text)

    @staticmethod
    def _slots(start, listed):
        """Return the sorted slots: Fridays, plus a Thursday when its ISO week lists no Friday."""
        ahead = [d for d in set(listed) if d > start]
        fridays = {d.isocalendar()[:2] for d in ahead if d.weekday() == 4}
        return sorted(d for d in ahead if d.weekday() == 4
                      or (d.weekday() == 3 and d.isocalendar()[:2] not in fridays))

    @staticmethod
    def _standard(day):
        """Return whether ``day`` is a standard monthly: third Friday, or its holiday Thursday."""
        return 15 <= day.day <= 21 if day.weekday() == 4 else 14 <= day.day <= 20

class ChainQuotes:
    """Read-only per-day view of the pinned chain parquet, never at or past ``end_before``.

    Parameters
    ----------
    binding : dict
        The plan's ``source_pins.chain``: ``pin`` and ``files`` (symbol -> file).
    end_before : str
        ISO date; a day on or after it refuses ``window_outside_data_rights``.
    cache_days : int
        Most (name, session) days kept; the least recently used is evicted, so
        memory is bounded however many days are read.

    Examples
    --------
    One expiry's rows for a name on a day::

        quotes = ChainQuotes(binding, "2021-07-01")
        rows = quotes.chain("BLK", "2021-04-06", "2021-04-16")   # right, strike, bid, ask, iv
    """

    def __init__(self, binding, end_before, cache_days=DEFAULT_CACHE_DAYS, iv_field="iv"):
        if iv_field not in ("iv", "implied_volatility"):
            raise ValueError("unsupported IV column")
        self.iv_field = iv_field
        self.binding, self.end_before, self.cache_days = binding, end_before, cache_days
        self._source = PinnedPayloadSource(binding["pin"])
        self._paths, self._days = {}, OrderedDict()
        #: Relative file -> its pinned sha256, for every file opened.
        self.files = {}

    def _day(self, symbol, day):
        """Return ``{expiry: rows}`` for one name and session, read once."""
        if day >= self.end_before:
            raise GreeksRefusal(MIOGreeksDiagnostics.WINDOW,
                                f"chain day {day} is on or after {self.end_before}")
        if (symbol, day) in self._days:
            self._days.move_to_end((symbol, day))
        else:
            import pyarrow.parquet as pq

            if symbol not in self._paths:
                if symbol not in self.binding["files"]:
                    raise GreeksRefusal(MIOGreeksDiagnostics.SYMBOLS_MISSING,
                                        f"no chain file for {symbol}")
                relative = self.binding["files"][symbol]
                self._paths[symbol] = self._source.file(relative, verify=True)
                self.files[relative] = self.binding["pin"]["files"][relative]
            path = self._paths[symbol]
            names = pq.read_schema(path).names
            absent = [c for c in FILTER_COLUMNS if c not in names]
            if absent:
                raise GreeksRefusal(MIOGreeksDiagnostics.CHAIN_COLUMNS_ABSENT,
                                    f"{symbol} chain file lacks {absent}, which the quote filter reads")
            columns = [c for c in CHAIN_COLUMNS if c in names]
            if self.iv_field != "iv":
                if self.iv_field not in names:
                    raise GreeksRefusal(MIOGreeksDiagnostics.CHAIN_COLUMNS_ABSENT, "selected IV column absent")
                columns.append(self.iv_field)
            rows = pq.read_table(path, columns=columns, filters=[("date", "=", day)]).to_pylist()
            by_expiry = {}
            for r in rows:
                by_expiry.setdefault(r["expiration"], []).append(
                    {"right": r["type"], "strike": r["strike_raw"], "bid": r["bid"],
                     "ask": r["ask"], "iv": r.get(self.iv_field), "bid_size": r["bid_size"],
                     "ask_size": r["ask_size"], "basis_factor": r["basis_factor"]})
            self._days[symbol, day] = by_expiry
            while len(self._days) > self.cache_days:
                self._days.popitem(last=False)
        return self._days[symbol, day]

    def chain(self, symbol, day, expiry):
        """Return the rows of one expiry on ``day`` (empty when none are saved)."""
        return self._day(symbol, day).get(expiry, [])

    def expiries(self, symbol, day):
        """Return the sorted expiries listed for ``symbol`` on ``day``.

        The listing is that session's own data: the expiries the chain quoted on ``day``, which
        for a book's decision day is day-of-decision data and never a later day's. A ``day`` on
        or after the seal refuses ``window_outside_data_rights`` like any other read.
        """
        return sorted(self._day(symbol, day))


class MIOGreeksDiagnostics(BookGreeksReport):
    """Greeks diagnostics over one saved closed MIO run; see the module docstring.

    Overrides only the three hooks and the data-window guard; :meth:`run` reads the
    saved files, calls the core once per method and writes the four files.

    Parameters
    ----------
    key : str
        Node key.
    params : dict
        Every :class:`BookGreeksReport` knob, plus ``run_dir`` (the closed run,
        read-only), ``out_dir`` (a new place outside it), ``methods`` (distinct
        result ids), ``window`` (``{start, end}`` ISO, inclusive) and ``sealed_from``
        (required ISO date: any book date on or after it refuses; ``window.end``
        must lie before it, and it may not exceed :data:`DEVELOPMENT_SEAL`),
        ``chain_cache_days`` (int >= 1: the chain day cache size; no effect on a result).
        ``beta_lookback`` must equal a method's ``shock.beta_lookback`` when it
        declares one; ``beta_min_pairs`` the run's ``correlation_min_pairs``;
        ``multiplier`` the run's solver multiplier.

    Examples
    --------
    Diagnose one saved run::

        node = MIOGreeksDiagnostics("greeks", params)    # see configs/mio-greeks-template.json
        out = node.run(None, {})                         # books, cells, exposure, summary
    """

    _CHILD_PARAMS = ("run_dir", "out_dir", "methods", "window", "sealed_from", "chain_cache_days",
                     "quarter", "dividends", "seal_crossing")
    _PARAMS = BookGreeksReport._PARAMS + _CHILD_PARAMS
    WINDOW = "window_outside_data_rights"
    DEVELOPMENT_SEAL_EXCEEDED = "development_seal_exceeded"
    BAD_DATE = "bad_date"
    TRADES_SCHEMA = "trades_schema"
    MIN_PAIRS_MISMATCH = "beta_min_pairs_mismatch"
    OUT_DIR_INSIDE = "out_dir_inside_run_dir"
    NOT_CLOSED = "input_not_closed"
    PNL_MISMATCH = "pnl_recompute_mismatch"
    BETA_MISMATCH = "beta_lookback_mismatch"
    SYMBOLS_MISSING = "symbols_missing"
    QUOTE_PARAMS_MISSING = "quote_params_missing"
    CHAIN_COLUMNS_ABSENT = "chain_columns_absent"
    PARITY_ROWS = "usable_quote"
    MULTIPLIER_MISMATCH = "multiplier_mismatch"
    QUARTER_MISMATCH = "quarter_mismatch"
    DIVIDEND_COLUMN_ABSENT = "dividend_column_absent"
    CELL_BY_INCOMPLETE = "cell_by_incomplete"
    FLAG_MATCHES, FLAG_CONFIG = "matches_shock", "config_value_no_shock"

    def __init__(self, key, params, *, mode=None, artifact=""):
        super().__init__(key, params, mode=mode, artifact=artifact)
        self._quote_params = None            # set by _domain from the run's bridge
        self._parity_counts = Counter()      # reset per method by run

    # -- config ------------------------------------------------------------

    @classmethod
    def validate_params(cls, params):
        """Return every problem ``params`` has: the core's, then the child's keys.

        Parameters
        ----------
        params : dict
            The node's declared params.

        Returns
        -------
        list of str
            Empty when valid.
        """
        problems = super().validate_params(params)
        if not isinstance(params, dict):
            return problems
        for name in ("run_dir", "out_dir"):
            if name in params and not (isinstance(params[name], str) and params[name]):
                problems.append(f"{name} must be a non-empty path string, got {params[name]!r}")
        if all(isinstance(params.get(n), str) and params[n] for n in _PLACEMENT) and (
                cls._inside(params["run_dir"], params["out_dir"])):
            problems.append(f"{cls.OUT_DIR_INSIDE}: out_dir {params['out_dir']!r} is inside "
                            f"run_dir {params['run_dir']!r}")
        methods = params.get("methods")
        if "methods" in params and (not isinstance(methods, list) or not methods or not all(
                isinstance(m, str) and m for m in methods) or len(set(methods)) != len(methods)):
            problems.append(f"methods must be a non-empty list of distinct ids, got {methods!r}")
        if "chain_cache_days" in params:
            check_int_param(problems, "chain_cache_days", params["chain_cache_days"], ge=1)
        problems += cls._window_problems(params)
        problems += cls._a2_problems(params)
        missing = [n for n in cls._CHILD_PARAMS if n not in params]
        if missing:
            problems.append(f"missing required param(s) {missing}")
        return problems

    @classmethod
    def _a2_problems(cls, params):
        """Return the problems of ``quarter``, ``dividends``, ``seal_crossing`` and ``cell_by`` (A2)."""
        problems = []
        if "quarter" in params and not (isinstance(params["quarter"], str)
                                        and _QUARTER.match(params["quarter"])):
            problems.append(f"quarter must be 'YYYYQn' with n in 1-4, got {params['quarter']!r}")
        for name, allowed in (("dividends", DIVIDEND_MODES), ("seal_crossing", SEAL_CROSSING_MODES)):
            if name in params and params[name] not in allowed:
                problems.append(f"{name} must be one of {list(allowed)}, got {params[name]!r}")
        by = params.get("cell_by")
        if isinstance(by, list) and not {"rank", "cadence"} <= set(by):
            problems.append(f"{cls.CELL_BY_INCOMPLETE}: cell_by must contain rank and cadence "
                            f"(A0006's two rank scales), got {by!r}")
        return problems

    @staticmethod
    def _quarter_bounds(quarter):
        """Return ``(first, last)`` ISO dates of a ``YYYYQn`` calendar quarter."""
        year, number = (int(g) for g in _QUARTER.match(quarter).groups())
        last_month = 3 * number
        return (f"{year:04d}-{last_month - 2:02d}-01",
                f"{year:04d}-{last_month:02d}-{calendar.monthrange(year, last_month)[1]:02d}")

    @staticmethod
    def _iso(value):
        """Return ``value`` when it is a canonical ISO date string, else ``None``."""
        try:
            return value if isinstance(value, str) and len(value) == 10 and date.fromisoformat(
                value) else None
        except ValueError:
            return None

    @classmethod
    def _window_problems(cls, params):
        """Return the problems of ``window`` and ``sealed_from`` (the data-rights pair)."""
        problems, window = [], params.get("window")
        if "window" in params:
            if not isinstance(window, dict) or set(window) != {"start", "end"} or not all(
                    cls._iso(v) for v in window.values()) or window["start"] > window["end"]:
                problems.append(f"window must be {{start, end}} ISO dates, start <= end, got {window!r}")
                window = None
        if "sealed_from" in params:
            seal = params["sealed_from"]
            if not cls._iso(seal) or seal > PROTECTED_FROM:
                problems.append(f"sealed_from must be an ISO date no later than {PROTECTED_FROM}, "
                                f"got {seal!r}")
            elif seal > DEVELOPMENT_SEAL:
                problems.append(f"{cls.DEVELOPMENT_SEAL_EXCEEDED}: sealed_from {seal} is after "
                                f"{DEVELOPMENT_SEAL}, the development seal the owner has not lifted")
            elif window and window["end"] >= seal:
                problems.append(f"window.end {window['end']} must be before sealed_from {seal} "
                                f"({cls.WINDOW})")
        return problems

    @staticmethod
    def _inside(run_dir, out_dir):
        """Say whether ``out_dir`` is ``run_dir`` or below it, resolving symlinks."""
        run, out = Path(os.path.realpath(run_dir)), Path(os.path.realpath(out_dir))
        return out == run or run in out.parents

    # -- the hooks ---------------------------------------------------------

    def _load_books(self, raw):
        """Return one method's filled books (``raw``: method, trades, bars, multiplier)."""
        books = []
        for t in raw["trades"]:
            books.append({
                "key": f"{raw['method']}|{t['id']}", "symbol": t["symbol"],
                "decision_date": t["decision_date"], "fill_date": t["fill_date"],
                "expiry": t["expiry"], "pnl": t["pnl"], "factor": float(t["factor"]),
                "end_factor": float(t.get("active_factor", t["factor"])),
                "legs": [{"right": leg["right"], "strike": float(leg["strike"]),
                          "sign": leg["sign"], "quantity": leg["quantity"]} for leg in t["legs"]],
                "tags": {"method": raw["method"]}, "credit": t["credit"],
                "forward_leg": t.get("hedge") if (t.get("hedge") or {}).get("units") else None})
        self._forward_pnl = {}
        for book in books:
            self._recompute(book, raw["bars"], raw["multiplier"])
        return [{k: v for k, v in b.items() if k not in ("credit", "forward_leg")} for b in books]

    def _recompute(self, book, bars, multiplier):
        """Refuse a saved P&L that its credit and the bar settlement do not reproduce.

        A hedged arm's saved P&L also holds its recorded forward leg (``hedge_overlay.forward_leg_net_settle`` of the trade's
        ``hedge`` record at the settlement level). The recompute adds it, then hands the core the OPTION legs'
        P&L alone and keeps the leg in :attr:`_forward_pnl` for its own column; a trade with no ``hedge`` units
        takes the unchanged path.
        """
        close = bars.get(book["symbol"], {}).get(book["expiry"])
        if close is None or book["factor"] != book["end_factor"]:
            return                          # the core lists these under their own codes
        payoff = structure_payoff([(leg["right"], leg["sign"] * leg["quantity"])
                                   for leg in book["legs"]], close / book["factor"],
                                  [leg["strike"] for leg in book["legs"]])
        expected = book["credit"] + multiplier * payoff
        leg_pnl = 0.0
        if book["forward_leg"] is not None:
            leg_pnl = forward_leg_net_settle(book["forward_leg"], close / book["factor"])
            expected += leg_pnl
        pnl = book["pnl"]
        if not (isinstance(pnl, (int, float)) and not isinstance(pnl, bool)
                and abs(pnl - expected) < PNL_GATE_USD):
            raise GreeksRefusal(self.PNL_MISMATCH, f"{book['key']}: saved pnl {book['pnl']!r}, "
                                                    f"credit + payoff gives {expected!r}")
        if book["forward_leg"] is not None:
            self._forward_pnl[book["key"]] = leg_pnl
            book["pnl"] = pnl - leg_pnl

    def _load_quotes(self, raw):
        """Return the :class:`ChainQuotes` view itself."""
        return raw

    def _cell_key(self, book, quotes):
        """Return ``symbol``, the A0006 ``rank``, its ``cadence`` and the ``rank_reason``."""
        cadence, rank, reason = CellRank().of(
            book["decision_date"], book["expiry"],
            quotes.expiries(book["symbol"], book["decision_date"]))
        return {"symbol": book["symbol"], "rank": rank, "cadence": cadence, "rank_reason": reason}

    def _seal(self):
        """Return the effective first sealed date."""
        return min(self.params["sealed_from"], PROTECTED_FROM)

    def _guard_window(self, books):
        """Refuse a book dated on or after the seal or outside ``window``."""
        self._guard_dates((b["key"], b) for b in books)

    def _guard_dates(self, named):
        """Refuse ``(name, record)`` pairs with a non-ISO date, or one sealed or outside ``window``."""
        window, seal = self.params["window"], self._seal()
        for name, record in named:
            for field in ("decision_date", "fill_date", "expiry"):
                day = record.get(field)
                if self._iso(day) is None:
                    raise GreeksRefusal(self.BAD_DATE, f"{name} {field} {day!r} is not an ISO date")
                if day >= seal or not window["start"] <= day <= window["end"]:
                    raise GreeksRefusal(self.WINDOW, f"{name} {field} {day} is outside "
                                                     f"[{window['start']}, {window['end']}] or on or "
                                                     f"after {seal}")

    # -- the date census (A2.6): dates only, never an economic field ---------

    def _census(self, table):
        """Return ``{method: [crossing, ...]}`` after the dates-only census of every requested method.

        Reads only ``id``, ``decision_date``, ``fill_date`` and ``expiry`` of each requested
        trade. A date that is not ISO refuses ``bad_date``; a decision or any date outside
        ``window`` that is not a seal crossing, or any date on or after the protected start,
        refuses ``window_outside_data_rights``; a decision outside ``quarter`` refuses
        ``quarter_mismatch``. A *crossing* is a book decided inside the window whose fill or
        expiry lies on or after the seal (and before the protected start): ``seal_crossing``
        ``refuse`` raises with the census, ``exclude`` returns them for the caller to drop.
        """
        window, seal = self.params["window"], self._seal()
        crossing = {m: [] for m in self.params["methods"]}
        trades = {m: [t for r in table["results"] if r["id"] == m for t in r["result"]["trades"]]
                  for m in self.params["methods"]}
        for method, rows in trades.items():
            for t in rows:
                name = f"{method}|{t.get('id')}"
                for field in _DATE_FIELDS:
                    if self._iso(t.get(field)) is None:
                        raise GreeksRefusal(self.BAD_DATE, f"{name} {field} {t.get(field)!r} "
                                                           "is not an ISO date")
                past = [f for f in _DATE_FIELDS if t[f] >= seal]
                stray = [f for f in ("fill_date", "expiry")
                         if not (window["start"] <= t[f] <= window["end"] or f in past)]
                if (not window["start"] <= t["decision_date"] <= window["end"] or stray
                        or any(t[f] >= PROTECTED_FROM for f in _DATE_FIELDS)):
                    raise GreeksRefusal(self.WINDOW, f"{name} dates {[t[f] for f in _DATE_FIELDS]} are "
                                                     f"outside [{window['start']}, {window['end']}] "
                                                     f"and not a seal crossing (sealed_from {seal})")
                crossing[method] += [(t["id"], f, t[f]) for f in past]
        first, last = self._quarter_bounds(self.params["quarter"])
        for method, rows in trades.items():
            bad = [(method, t.get("id"), t["decision_date"]) for t in rows
                   if not first <= t["decision_date"] <= last]
            if bad:
                raise GreeksRefusal(self.QUARTER_MISMATCH, f"{len(bad)} book(s) decided outside "
                                                           f"{self.params['quarter']} [{first}, {last}]: {bad}")
        return crossing, trades

    def _apply_crossing(self, crossing, trades):
        """Return ``(kept trades, excluded rows)`` or refuse with the census (``seal_crossing``)."""
        total = {m: len({i for i, _, _ in found}) for m, found in crossing.items()}
        if self.params["seal_crossing"] == "refuse":
            if any(total.values()):
                detail = [(m, i, f, d) for m, found in crossing.items() for i, f, d in found]
                raise GreeksRefusal(self.WINDOW, f"{len(detail)} seal-crossing date(s) in "
                                                 f"n_crossing={sum(total.values())} book(s), per method "
                                                 f"{total}: {detail} (seal_crossing: refuse; sealed_from "
                                                 f"{self._seal()})")
            return trades, []
        names = {m: {i for i, _, _ in found} for m, found in crossing.items()}
        kept = {m: [t for t in rows if t["id"] not in names[m]] for m, rows in trades.items()}
        excluded = [{"method": m, "id": t["id"], **{f: t[f] for f in _DATE_FIELDS}}
                    for m, rows in trades.items() for t in rows if t["id"] in names[m]]
        return kept, excluded

    @staticmethod
    def _shared_book_count(kept):
        """Return how many books appear under more than one method, keyed on their identity."""
        seen = Counter()
        for rows in kept.values():
            keys = {(t["symbol"], t["decision_date"], t["expiry"], json.dumps(
                [[leg["right"], leg["strike"], leg["sign"], leg["quantity"]] for leg in t["legs"]]))
                    for t in rows}
            seen.update(keys)
        return sum(1 for n in seen.values() if n > 1)

    def _dividend_census(self, block, symbols):
        """Refuse ``dividend_column_absent`` listing every symbol whose bar file lacks the column."""
        import pyarrow.parquet as pq

        source = PinnedPayloadSource(block["pin"])
        lacking = []
        for symbol in sorted(set(symbols)):
            if symbol not in block["files"]:
                raise GreeksRefusal(self.SYMBOLS_MISSING, f"no bar file for {symbol}")
            path = source.file(block["files"][symbol], verify=True)
            if "dividend_amount" not in pq.read_schema(path).names:
                lacking.append(symbol)
        if lacking:
            raise GreeksRefusal(self.DIVIDEND_COLUMN_ABSENT, f"dividends: required, but the bar file of "
                                                             f"{lacking} has no dividend_amount column")

    # -- the saved run -----------------------------------------------------

    def _read_inputs(self, run_dir):
        """Return ``(table, shas)`` of a closed run; refuse ``input_not_closed`` otherwise.

        The whole ``result.json`` is parsed (the format cannot be read in part); no P&L
        field is used until :meth:`run` has checked the requested methods' dates.
        """
        shas, texts = {}, {}
        for name in INPUT_FILES:
            path = run_dir / name
            if not path.is_file():
                raise GreeksRefusal(self.NOT_CLOSED, f"{name} is absent from the run directory")
            data = path.read_bytes()
            shas[name], texts[name] = hashlib.sha256(data).hexdigest(), data.decode("utf-8")
        try:
            table = json.loads(texts["result.json"])
        except ValueError:
            raise GreeksRefusal(self.NOT_CLOSED, "result.json is not readable JSON") from None
        if not isinstance(table, dict) or table.get("complete") is not True or not isinstance(
                table.get("results"), list):
            raise GreeksRefusal(self.NOT_CLOSED, "result.json does not say the run is complete")
        saved = {(r["id"], t["id"]) for r in table["results"] for t in r["result"]["trades"]}
        reader = csv.DictReader(io.StringIO(texts["trades.csv"]))
        if not {"method", "id"} <= set(reader.fieldnames or ()):
            raise GreeksRefusal(self.TRADES_SCHEMA, f"trades.csv columns {reader.fieldnames!r} "
                                                    "lack method and id")
        listed = {(r["method"], r["id"]) for r in reader}
        if saved != listed or len(list(csv.reader(io.StringIO(texts["daily-account.csv"])))) < 2:
            raise GreeksRefusal(self.NOT_CLOSED, "trades.csv or daily-account.csv does not match "
                                                 "result.json")
        return table, shas

    def _domain(self, table):
        """Return ``(domain params, symbols, multiplier)`` or refuse."""
        try:
            domain = table["plan"]["study"]["domain"]["params"]
        except (KeyError, TypeError):
            raise GreeksRefusal(self.SYMBOLS_MISSING, "result.json carries no plan.study.domain") from None
        symbols = domain.get("symbols")
        if not isinstance(symbols, list) or not symbols:
            raise GreeksRefusal(self.SYMBOLS_MISSING, "result.json carries no symbol list")
        try:
            multiplier = domain["bridge"]["solver"]["multiplier"]
        except (KeyError, TypeError):
            raise GreeksRefusal(self.NOT_CLOSED, "result.json carries no solver multiplier") from None
        pairs = domain.get("correlation_min_pairs")
        if pairs is not None and pairs != self.params["beta_min_pairs"]:
            raise GreeksRefusal(self.MIN_PAIRS_MISMATCH, f"config {self.params['beta_min_pairs']!r}, "
                                                         f"run {pairs!r}")
        if multiplier != self.params["multiplier"]:
            raise GreeksRefusal(self.MULTIPLIER_MISMATCH, f"config {self.params['multiplier']!r}, "
                                                          f"run {multiplier!r}")
        bridge = domain.get("bridge")
        found = {k: bridge.get(k) for k in _QUOTE_PARAMS} if isinstance(bridge, dict) else {}
        if not (number_ok(found.get("min_quote_size")) and number_ok(found.get("max_relative_spread"))):
            raise GreeksRefusal(self.QUOTE_PARAMS_MISSING,
                                f"result.json's bridge carries no usable {list(_QUOTE_PARAMS)}")
        self._quote_params = (found["min_quote_size"], found["max_relative_spread"])
        return domain, symbols, multiplier

    def _parity_rows(self, book, day, rows):
        """Return the rows the forward is taken from: the usable quotes (ADR-0310 A2.11).

        The shared :func:`~index_options.contracts.usable_parity_rows` with the book's basis
        factor and the run's own quote params read from ``result.json``. Counts, per method,
        the forwards taken, the rows dropped and the forwards that fall to spot because of
        the filter (they would have been parity on the unfiltered rows).
        """
        if self._quote_params is None:
            raise GreeksRefusal(self.QUOTE_PARAMS_MISSING, "the run's quote params are not read yet")
        # Spot is close / factor and strikes are raw, so prices go over the factor (rescale).
        kept = usable_parity_rows(rows, book["factor"], *self._quote_params, rescale=True)
        need = self.params["min_pairs"]
        pairs = self._tools[ParityForward].pairs
        n_kept, n_all = len(pairs(kept, 1.0)), len(pairs(rows, 1.0))   # the count ignores the centre
        count = self._parity_counts
        count["forwards"] += 1
        count["rows_dropped"] += len(rows) - len(kept)
        count["fell_to_spot"] += n_kept < need
        count["fell_to_spot_by_filter"] += n_kept < need <= n_all
        return kept

    def _method_flags(self, domain, table):
        """Return ``{method: flag}`` after checking each method's shock lookback."""
        declared = {m.get("id"): m for m in domain.get("methods", []) if isinstance(m, dict)}
        have = {r["id"] for r in table["results"]}
        flags = {}
        for method in self.params["methods"]:
            if method not in have:
                raise GreeksRefusal(self.NOT_CLOSED, f"result.json holds no method {method!r}")
            shock = declared.get(method, {}).get("shock")
            if shock is None:
                flags[method] = self.FLAG_CONFIG
            elif shock.get("beta_lookback") != self.params["beta_lookback"]:
                raise GreeksRefusal(self.BETA_MISMATCH, f"{method}: shock {shock.get('beta_lookback')!r}"
                                                        f", config {self.params['beta_lookback']!r}")
            else:
                flags[method] = self.FLAG_MATCHES
        return flags

    def _read_dividends(self, block, symbols):
        """Return ``{symbol: rows}`` of the bar files that carry ``dividend_amount``.

        Rows are ``date, close, dividend_amount``, read below the seal from the pinned files
        (sha256 verified).

        Sets :attr:`hedge_dividend_source` to ``absent``, ``bars`` or ``partial``.
        """
        import pyarrow.parquet as pq

        source = PinnedPayloadSource(block["pin"])
        found = {}
        for symbol in sorted(symbols):
            if symbol not in block["files"]:
                raise GreeksRefusal(self.SYMBOLS_MISSING, f"no bar file for {symbol}")
            path = source.file(block["files"][symbol], verify=True)
            if "dividend_amount" in pq.read_schema(path).names:
                found[symbol] = pq.read_table(
                    path, columns=["date", "close", "dividend_amount"],
                    filters=[("date", "<", self._seal())]).to_pylist()
        self.hedge_dividend_source = ("absent" if not found else
                                      "bars" if len(found) == len(set(symbols)) else "partial")
        return found

    def _hedge_dividend(self, book):
        """Return ``(cash per share in (fill, expiry], hedge_status)`` from the pinned bars.

        ``dividends_absent`` when the name's bar file has no ``dividend_amount`` column;
        ``dividend_missing`` when :func:`dividends_paid` refuses a session in the window.
        """
        rows = self._dividend_rows.get(book["symbol"])
        if rows is None:
            return None, self.DIVIDENDS_ABSENT
        rows = _charge_slice(rows, self._dividend_dates[book["symbol"]], book["fill_date"], book["expiry"])
        try:
            schedule = session_dividends(rows, book["symbol"], book["fill_date"], book["expiry"])
            return (dividends_paid(schedule, book["symbol"], book["fill_date"], book["expiry"]),
                    self.HEDGE_OK)
        except ValueError:
            return None, self.DIVIDEND_MISSING

    def _read_bars(self, table, symbols):
        """Return ``(bars, shas)`` read below the seal through the one existing bar reader."""
        reader = MioBookOutcomes("bars", {"cohort": "greeks", "methods": ["_"], "end_before": self._seal(),
                                          "tolerance": PNL_GATE_USD})
        try:
            bars, audit = reader._bars(table["plan"]["source_pins"]["bars"], set(symbols))
        except KeyError as exc:
            raise GreeksRefusal(self.SYMBOLS_MISSING, f"no bar file for {exc}") from None
        return bars, {f"bars/{s}": a["sha256"] for s, a in audit.items()}

    # -- the run -----------------------------------------------------------

    def run(self, ctx, inputs):
        """Read the closed run, report per method and write the four files.

        Parameters
        ----------
        ctx : NodeContext
            Passed to the core.
        inputs : dict
            Unused: the inputs are the files under ``run_dir``.

        Returns
        -------
        dict
            ``books``, ``cells``, ``exposure`` (rows led by ``method``) and ``summary``.

        Raises
        ------
        GreeksRefusal
            With one of the module docstring's codes.
        """
        p = self.params
        run_dir, out_dir = Path(p["run_dir"]), Path(p["out_dir"])
        if self._inside(run_dir, out_dir):
            raise GreeksRefusal(self.OUT_DIR_INSIDE, f"{out_dir} is inside {run_dir}")
        table, shas = self._read_inputs(run_dir)
        domain, symbols, multiplier = self._domain(table)
        flags = self._method_flags(domain, table)
        crossing, trades = self._census(table)      # dates only: no P&L is used before it
        kept, excluded = self._apply_crossing(crossing, trades)
        if p["dividends"] == "required":            # before any P&L field is touched
            self._dividend_census(table["plan"]["source_pins"]["bars"],
                                  {t["symbol"] for rows in kept.values() for t in rows})
        bars, bar_shas = self._read_bars(table, symbols)
        self._dividend_rows = self._read_dividends(table["plan"]["source_pins"]["bars"], symbols)
        self._dividend_dates = {symbol: _charge_index(rows) for symbol, rows in self._dividend_rows.items()}
        quotes = ChainQuotes(table["plan"]["source_pins"]["chain"], self._seal(),
                             p["chain_cache_days"])
        merged = {"books": [], "cells": [], "exposure": []}
        summaries = {}
        for method in p["methods"]:
            raw = {"method": method, "trades": kept[method], "bars": bars, "multiplier": multiplier}
            self._parity_counts = Counter()
            out = super().run(ctx, {"books": raw, "quotes": quotes, "bars": bars})
            out["summary"]["parity_rows"] = self.PARITY_ROWS
            out["summary"]["parity_filter"] = {k: self._parity_counts[k] for k in _PARITY_COUNTS}
            out["cells"] = [c for c in out["cells"] if c["rank"] is not None]
            self._forward_hedge_columns(out)
            ranked = [r for r in out["books"] if "rank_reason" in r]
            out["summary"]["rank_reasons"] = dict(sorted(Counter(r["rank_reason"] for r in ranked).items()))
            out["summary"]["rank_null_pnl_usd"] = self._null_rank_pnl(ranked)
            for name in merged:
                merged[name] += [{"method": method, "quarter": p["quarter"], **row}
                                 if "method" not in row else {"quarter": p["quarter"], **row}
                                 for row in out[name]]
            out["summary"]["n_books_total"] = len(trades[method])
            out["summary"]["n_books_excluded"] = len(trades[method]) - len(kept[method])
            out["summary"]["direction_read"] = self._direction_read(method, out["books"], out["summary"])
            summaries[method] = out["summary"]
        summary = self._run_summary(summaries, flags, {**shas, **bar_shas, **{
            f"chain/{Path(f).stem}": d for f, d in quotes.files.items()}})
        summary.update(self._a2_summary(kept, excluded, trades))
        result = {**merged, "summary": summary}
        self._write(out_dir, result)
        return result

    def _forward_hedge_columns(self, out):
        """Add the recorded forward leg beside the option-leg attribution (nothing when no book carries one)."""
        if not self._forward_pnl:
            return
        for row in out["books"]:
            if row["id"] in self._forward_pnl:
                row["hedge_pnl_usd"] = self._forward_pnl[row["id"]]
        out["summary"]["forward_hedge_pnl_usd"] = math.fsum(self._forward_pnl.values())
        out["summary"]["n_forward_hedged"] = len(self._forward_pnl)

    def _direction_read(self, method, rows, summary):
        """Return the method x quarter block ADR-0312 reads (ADR-0310 A2.1.3).

        The core's :meth:`~dskit.pipeline.option_exposure.BookGreeksReport.direction_read` over
        the method's book rows, led by ``quarter`` and ``method``; its ``n_books_total`` is the
        method's requested books BEFORE any seal-crossing exclusion, beside ``n_books_excluded``.
        """
        read = self.direction_read(rows)
        read.update(n_books_total=summary["n_books_total"], n_books_excluded=summary["n_books_excluded"])
        return {"quarter": self.params["quarter"], "method": method, **read}

    @staticmethod
    def _unequal_by_exclusion(kept, trades):
        """Say whether the exclusion left the methods with different book sets (ADR-0310 A2.6).

        True when some book is kept by one method and absent from another's kept set although the
        other had requested it: a difference in the picks themselves is not an exclusion effect.
        """
        have = {m: {t["id"] for t in rows} for m, rows in kept.items()}
        asked = {m: {t["id"] for t in rows} for m, rows in trades.items()}
        everyone = set().union(*have.values()) if have else set()
        return any(i not in have[m] and i in asked[m] for m in have for i in everyone)

    def _a2_summary(self, kept, excluded, trades):
        """Return the run-level A2 keys: quarter, dividends mode, seal crossing and shared books."""
        return {"quarter": self.params["quarter"], "dividends": self.params["dividends"],
                "seal_crossing": self.params["seal_crossing"],
                "seal_crossing_excluded": excluded, "unequal_method_sets": bool(excluded) and self._unequal_by_exclusion(kept, trades),
                "total_excludes_seal_crossing": bool(excluded),
                "formulations_share_books": True, "methods_compared": list(self.params["methods"]),
                "shared_book_count": self._shared_book_count(kept)}

    @staticmethod
    def _null_rank_pnl(rows):
        """Return ``{rank_reason: P&L}`` of the attributed books with no rank (not in any cell)."""
        by_reason = {}
        for r in rows:
            if r["rank"] is None:
                by_reason.setdefault(r["rank_reason"], []).append(r["pnl"])
        return {k: math.fsum(v) for k, v in sorted(by_reason.items())}

    def _run_summary(self, summaries, flags, shas):
        """Return the run-level summary: inputs, params hash, per-method counts and totals."""
        identity = {k: v for k, v in self.params.items() if k not in _NON_IDENTITY}
        hedged = [s["hedged_pnl_usd"] for s in summaries.values() if s["hedged_pnl_usd"] is not None]
        return {
            "inputs": dict(sorted(shas.items())),
            "params_hash": hashlib.sha256(json.dumps(
                identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "window": self.params["window"], "sealed_from": self.params["sealed_from"],
            "rate": self.params["rate"], "iv_source": self.params.get("iv_source", "vendor"),
            "beta_lookback_flags": flags, "methods": summaries,
            "rank_reasons": dict(sorted(sum((Counter(s["rank_reasons"])
                                            for s in summaries.values()), Counter()).items())),
            "rank_null_pnl_usd": {k: math.fsum(s["rank_null_pnl_usd"].get(k, 0.0)
                                               for s in summaries.values())
                                  for k in sorted({k for s in summaries.values()
                                                   for k in s["rank_null_pnl_usd"]})},
            "refusals": dict(sorted(sum((Counter(s["refusals"]) for s in summaries.values()),
                                        Counter()).items())),
            "forward_spot": sum(s["forward_spot"] for s in summaries.values()),
            "parity_rows": self.PARITY_ROWS,
            "parity_filter": {k: sum(s["parity_filter"][k] for s in summaries.values())
                              for k in _PARITY_COUNTS},
            **({"forward_hedge_pnl_usd": math.fsum(s["forward_hedge_pnl_usd"] for s in summaries.values()
                                                  if "forward_hedge_pnl_usd" in s)}
               if any("forward_hedge_pnl_usd" in s for s in summaries.values()) else {}),
            "hedged_pnl_usd": math.fsum(hedged) if hedged else None,
            "n_stock_hedged": sum(s["n_stock_hedged"] for s in summaries.values()),
            "hedge_cost_source": self.params["hedge_cost_source"],
            "stock_hedge_note": STOCK_HEDGE_NOTE,
            "hedge_status": dict(sorted(sum((Counter(s["hedge_status"]) for s in summaries.values()),
                                            Counter()).items())),
            "htb_unreadable": sum(s["htb_unreadable"] for s in summaries.values()),
            "forward_hedge_status": dict(sorted(sum(
                (Counter(s["forward_hedge_status"]) for s in summaries.values()), Counter()).items())),
            "decision_greeks_refusals": dict(sorted(sum(
                (Counter(s["decision_greeks_refusals"]) for s in summaries.values()), Counter()).items())),
            "hedge_dividend_source": self.hedge_dividend_source,
            "hedge_params": {k: self.params[k] for k in StaticDeltaHedge._PARAMS},
            "open_leg_unmarked": sum(s["open_leg_unmarked"] for s in summaries.values()),
            "iv_disagree_legs": sum(s["iv_disagree_legs"] for s in summaries.values()),
            "beta_dropped_name_days": sum(s["beta_dropped_name_days"] for s in summaries.values()),
        }

    @staticmethod
    def _csv(rows, declared):
        """Return rows as CSV bytes: columns first-seen (``declared`` when no row), ``None`` empty."""
        columns = list(dict.fromkeys(k for row in rows for k in row)) or list(declared)
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(c) is None else
                             json.dumps(row[c], sort_keys=True) if isinstance(row[c], (dict, list))
                             else repr(row[c]) if isinstance(row[c], float) else row[c]
                             for c in columns])
        return stream.getvalue().encode("utf-8")

    def _declared(self):
        """Return the header each CSV has when it has no row."""
        cells = [*self.params["cell_by"], *BookGreeksReport.CELL_COLUMNS]
        books = ["method", "quarter", *BookGreeksReport.BOOK_COLUMNS, "rank", "cadence", "rank_reason"]
        return (books, ["method", "quarter", *cells],
                ["method", "quarter", *BookGreeksReport.EXPOSURE_COLUMNS])

    @staticmethod
    def _summary_bytes(summary):
        return (json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")

    def _write(self, out_dir, result):
        """Serialize all four outputs in memory, then land them under ``out_dir``, all or nothing.

        Each file lands atomically; the old summary is removed first and the new one written
        last, so a kill between files leaves no summary beside CSVs of another run.
        """
        payloads = {name: self._csv(rows, columns) for name, rows, columns in zip(
            OUTPUT_FILES, (result["books"], result["cells"], result["exposure"]),
            self._declared())}
        payloads[OUTPUT_FILES[3]] = self._summary_bytes(result["summary"])
        out_dir.mkdir(parents=True, exist_ok=True)
        summary = OUTPUT_FILES[3]
        (out_dir / summary).unlink(missing_ok=True)   # the summary vouches for its CSVs: none, until all land
        for name in (*OUTPUT_FILES[:3], summary):
            atomic_write(str(out_dir / name), payloads[name])


class AttestedMIOGreeksDiagnostics(MIOGreeksDiagnostics):
    """Publish a typed receipt for the exact summary bytes alongside the report."""

    outputs = (*MIOGreeksDiagnostics.outputs, "summary_receipt")

    def run(self, ctx, inputs):
        result = super().run(ctx, inputs)
        digest = hashlib.sha256(self._summary_bytes(result["summary"])).hexdigest()
        return {**result, "summary_receipt": JsonArtifact({"summary_sha256": digest})}


class MIODailyStockHedge(MIOGreeksDiagnostics):
    """Feed saved option books and lagged funding to the daily long-stock ledger.

    Saved option orders remain fixed. A funding conflict refuses the entire
    replay; it never revises an option order or retrospectively drops stock
    trades. This is a fixed-order research replay, not a deployable cash allocator.

    Parameters
    ----------
    params : dict
        MIOGreeksDiagnostics parameters plus stock_hedge (DailyStockHedge
        parameters). Exactly one method, vendor IV and seal_crossing="refuse"
        are required.
        out_dir retains inherited validation but no report files are written.
        Optional raw_stock enables raw shares against adjusted pinned bars and
        saved forward legs; quote_iv_field selects iv or implied_volatility.
        Raw mode requires basis_factor on every stock bar and SHA256 identities
        named stock, dividends and events in input_provenance. These identities
        are publisher attestations; the adapter hashes the full supplied projection.
        Optional explicit_availability requires raw_stock. Only absent held raw
        quotes withhold a close signal. Unsupported unanchored actions require
        explicit null price and factor fields and zero affected exposure.

    Examples
    --------
    Replay supplied raw stock bars against a sealed saved MIO account::

        node = MIODailyStockHedge("stock", params)
        result = node.run(None, {"stock_bars": rows, "dividends": [],
                                 "coverage": coverage})
    """

    _CHILD_PARAMS = (*MIOGreeksDiagnostics._CHILD_PARAMS, "stock_hedge")
    _PARAMS = (*MIOGreeksDiagnostics._PARAMS, "stock_hedge", "raw_stock", "quote_iv_field",
               "explicit_availability")
    outputs = DailyStockHedge.outputs

    @classmethod
    def validate_params(cls, params):
        """Validate inherited source guards and the explicit stock policy.

        Parameters
        ----------
        params : dict
            Diagnostic source configuration plus stock_hedge.

        Returns
        -------
        list of str
            Every configuration error.
        """
        problems = super().validate_params(params)
        if not isinstance(params, dict):
            return problems
        if not isinstance(params.get("methods"), list) or len(params["methods"]) != 1:
            problems.append("daily stock replay requires exactly one method")
        if params.get("seal_crossing") != "refuse":
            problems.append("daily stock replay cannot exclude seal-crossing books")
        if params.get("iv_source", "vendor") != "vendor":
            problems.append("daily stock replay requires vendor IV")
        if type(params.get("raw_stock", False)) is not bool:
            problems.append("raw_stock must be boolean")
        explicit = params.get("explicit_availability", False)
        if type(explicit) is not bool or (explicit and params.get("raw_stock") is not True):
            problems.append("explicit_availability requires boolean opt-in and raw_stock")
        if params.get("quote_iv_field", "iv") not in ("iv", "implied_volatility"):
            problems.append("unsupported quote_iv_field")
        if not isinstance(params.get("stock_hedge"), dict):
            problems.append("stock_hedge must be an explicit policy")
        else:
            problems += DailyStockHedge.validate_params(params["stock_hedge"])
            if "explicit_availability" in params["stock_hedge"]:
                problems.append("configure explicit_availability on the adapter")
        return problems

    def _stock_day(self, day):
        """Check a date against the inherited exclusive seal and window."""
        if self._iso(day) is None:
            raise GreeksRefusal(self.BAD_DATE, "daily stock date is not canonical ISO")
        if day >= self._seal() or not self.params["window"]["start"] <= day <= self.params["window"]["end"]:
            raise GreeksRefusal(self.WINDOW, "daily stock date is outside the permitted window")
        return day

    def _stock_account(self, table, trades):
        """Validate the saved account's calendar, held identities and reserves."""
        method = self.params["methods"][0]
        found = [row["result"] for row in table["results"] if row["id"] == method]
        if len(found) != 1:
            raise GreeksRefusal("stock_account", "method is missing or duplicated")
        result = found[0]
        curve, decisions = result.get("curve"), result.get("decisions")
        if not isinstance(curve, list) or not curve or not isinstance(decisions, list):
            raise GreeksRefusal("stock_account", "daily curve and decision calendar required")
        sessions = [self._stock_day(row.get("date")) for row in curve]
        if any(a >= b for a, b in zip(sessions, sessions[1:])):
            raise GreeksRefusal("stock_account", "curve dates must be strictly increasing")
        decision_days = [self._stock_day(row.get("date")) for row in decisions]
        if len(set(decision_days)) != len(decision_days) or not set(decision_days) <= set(sessions):
            raise GreeksRefusal("stock_account", "invalid decision calendar")
        ids = set()
        for trade in trades:
            if (not isinstance(trade.get("id"), str) or trade["id"] in ids
                    or not trade["decision_date"] < trade["fill_date"] < trade["expiry"]
                    or any(trade[k] not in sessions for k in _DATE_FIELDS)
                    or trade["decision_date"] not in decision_days
                    or not number_ok(trade.get("reserve")) or trade["reserve"] < 0
                    or not number_ok(trade.get("factor")) or trade["factor"] <= 0):
                raise GreeksRefusal("stock_account", "invalid held-book identity or chronology")
            if ((trade.get("hedge") and not self.params.get("raw_stock", False)) or trade.get("applied_adjustments")
                    or "active_legs" in trade or trade.get("active_factor", trade["factor"]) != trade["factor"]):
                raise GreeksRefusal("stock_unsupported_book", "existing hedge or adjustment")
            hedge = trade.get("hedge")
            if self.params.get("raw_stock", False) and hedge:
                if (not isinstance(hedge, dict) or not number_ok(hedge.get("units"))
                        or (hedge["units"] and (hedge.get("status") != "ok"
                            or not number_ok(hedge.get("reference")) or hedge["reference"] <= 0
                            or not number_ok(hedge.get("days")) or hedge["days"] < 0
                            or not isinstance(hedge.get("rates"), dict)
                            or any(not number_ok(hedge["rates"].get(k)) or hedge["rates"][k] < 0
                                   for k in ("hedge_fee_per_share", "hedge_half_spread_bps"))))):
                    raise GreeksRefusal("stock_unsupported_book", "invalid forward record")
            ids.add(trade["id"])
        for row in curve:
            day = row["date"]
            held = [t for t in trades if t["fill_date"] <= day < t["expiry"]]
            open_ids = row.get("open_ids")
            if (not isinstance(open_ids, list) or any(not isinstance(v, str) for v in open_ids)
                    or len(set(open_ids)) != len(open_ids)
                    or set(open_ids) != {t["id"] for t in held}
                    or any(not number_ok(row.get(k)) or row[k] < 0 for k in ("funding", "reserve"))
                    or not math.isclose(row["reserve"], math.fsum(t["reserve"] for t in held),
                                        rel_tol=1e-9, abs_tol=1e-5)):
                raise GreeksRefusal("stock_account", "curve held identities or reserves disagree")
        return curve, sessions, decision_days

    def _stock_input_dates(self, inputs, sessions):
        """Check supplied clocks before any pinned price/quote source is accessed."""
        required = {"stock_bars", "dividends", "coverage"}
        if self.params.get("raw_stock", False):
            required.add("input_provenance")
        allowed = required | {"settlement_sessions", "non_settlement_dates"} if self.params.get("raw_stock", False) else required
        if not isinstance(inputs, dict) or not required <= set(inputs) <= allowed:
            raise GreeksRefusal("stock_inputs", "invalid stock input keys")
        if self.params.get("raw_stock", False):
            provenance = inputs["input_provenance"]
            if (not isinstance(provenance, dict) or not {"stock", "dividends", "events"} <= set(provenance)
                    or any(not isinstance(k, str) or not k or not isinstance(v, str)
                           or re.fullmatch("[0-9a-f]{64}", v) is None for k, v in provenance.items())):
                raise GreeksRefusal("stock_inputs", "input provenance requires SHA256 identities")
            try:
                DailyStockHedge.settlement_calendar(inputs, sessions)
            except ValueError as exc:
                raise GreeksRefusal("stock_inputs", str(exc)) from exc
        coverage = inputs["coverage"]
        if not isinstance(coverage, dict):
            raise GreeksRefusal("stock_inputs", "invalid coverage")
        events = coverage.get("corporate_actions")
        if isinstance(events, list):
            for event in events:
                if (not isinstance(event, dict) or set(event) != {"symbol", "date", "kind"}
                        or not isinstance(event["symbol"], str) or not event["symbol"]
                        or not isinstance(event["kind"], str) or not event["kind"]):
                    raise GreeksRefusal("stock_inputs", "invalid corporate event")
                self._stock_day(event.get("date"))
        for name, fields in (("stock_bars", ("date",)), ("dividends", ("ex_date", "pay_date"))):
            if not isinstance(inputs[name], list):
                raise GreeksRefusal("stock_inputs", "stock inputs must be lists")
            for row in inputs[name]:
                if not isinstance(row, dict):
                    raise GreeksRefusal("stock_inputs", "stock inputs must be mapping rows")
                for field in fields:
                    if (field == "pay_date" and row.get(field) is None
                            and self.params["stock_hedge"].get("defer_unpaid_dividends", False)):
                        continue
                    self._stock_day(row.get(field))

    def _greeks_at(self, book, day, quotes, bars):
        """Screen held-leg quotes before the inherited forward and delta lookup."""
        rows = quotes.chain(book["symbol"], day, book["expiry"])
        explicit = self.params.get("explicit_availability", False)
        if explicit and any(
                not isinstance(r, dict) or r.get("right") not in ("call", "put")
                or not number_ok(r.get("strike")) or r["strike"] <= 0 for r in rows):
            return None, "malformed_quote_identity"
        if ParityForward.duplicates(rows):
            return None, self.DUPLICATE_QUOTE
        if explicit:
            return self._available_greeks(book, day, rows, bars)
        try:
            rows = usable_parity_rows(rows, book["factor"], *self._quote_params, rescale=True)
        except (TypeError, ValueError, ArithmeticError):
            return None, "unusable_quote"
        return super()._greeks_at(book, day, SimpleNamespace(chain=lambda *_: rows), bars)

    def _available_greeks(self, book, day, rows, bars):
        """Distinguish raw absence from a defect in any present held quote."""
        spot = self._spot(bars, book, day)
        if spot is None:
            return None, self.NO_SPOT
        try:
            screened = usable_parity_rows(rows, book["factor"], *self._quote_params, rescale=True)
        except (TypeError, ValueError, ArithmeticError):
            return None, "unusable_quote"

        def matches(leg, candidates):
            return [r for r in candidates if r["right"] == leg["right"] and
                    math.isclose(r["strike"], leg["strike"], rel_tol=1e-9, abs_tol=1e-12)]

        unavailable = set()
        factor = book["factor"]
        forward, source = self._tools[ParityForward].from_chain(screened, spot)
        found = []
        for leg in book["legs"]:
            raw = matches(leg, rows)
            if not raw:
                unavailable.add("absent_held_quote")
                continue
            if len(raw) != 1:
                return None, self.DUPLICATE_QUOTE
            quote = raw[0]
            if not number_ok(quote.get("basis_factor")) or not math.isclose(
                    quote["basis_factor"], factor, rel_tol=1e-9):
                return None, "held_quote_basis"
            bid, ask = quote.get("bid"), quote.get("ask")
            if (not number_ok(bid) or not number_ok(ask) or bid < 0 or ask <= 0 or ask < bid
                    or any(type(quote.get(k)) is not int or quote[k] < 0
                           for k in ("bid_size", "ask_size"))):
                return None, "unusable_quote"
            try:
                greek, code = self._tools[LegGreeks].of(
                    {**leg, "expiry": book["expiry"]},
                    {**quote, "bid": bid/factor, "ask": ask/factor}, forward, spot, day)
            except (TypeError, ValueError, ArithmeticError):
                return None, "unusable_quote"
            iv = quote.get("iv")
            if code == LegGreeks.NO_IV and number_ok(iv) and iv == 0:
                unavailable.add("zero_vendor_iv")
                continue
            if code:
                return None, code
            if not number_ok(greek["delta_sh"]):
                return None, "unusable_quote"
            found.append(greek)
        if unavailable:
            return None, tuple(sorted(unavailable))
        return BookGreeks.sum(found, forward, source), None

    def _parity_rows(self, book, day, rows):
        """Use the same screened and basis-scaled rows as the held-leg lookup."""
        return rows

    def _stock_market(self, inputs, sessions, symbols, books, bars, quotes):
        """Join raw execution bars with daily held-book Greeks without lookahead."""
        raw = self.params.get("raw_stock", False)
        rows = inputs["stock_bars"]
        if not isinstance(rows, list):
            raise GreeksRefusal("stock_inputs", "stock_bars must be rows")
        indexed = {}
        explicit = self.params.get("explicit_availability", False)
        actions = inputs["coverage"].get("corporate_actions")
        events = actions if isinstance(actions, list) else []
        unavailable = {(e["date"], e["symbol"]) for e in events
                       if e["kind"] == "unsupported_action_no_anchor"} if explicit else set()
        for row in rows:
            fields = {"date", "symbol", "execution_price", "close"} | ({"basis_factor"} if raw else set())
            if not isinstance(row, dict) or set(row) != fields:
                raise GreeksRefusal("stock_inputs", "invalid stock bar schema")
            day = self._stock_day(row["date"])
            symbol = row["symbol"]
            factor = row.get("basis_factor", 1.)
            if not isinstance(symbol, str) or symbol not in symbols or day not in sessions or (day, symbol) in indexed:
                raise GreeksRefusal("stock_inputs", "duplicate, missing or mismatched raw close")
            if (day, symbol) in unavailable:
                if any(row[k] is not None for k in ("basis_factor", "execution_price", "close")):
                    raise GreeksRefusal("stock_inputs", "inconsistent unavailable raw price")
                indexed[day, symbol] = row
                continue
            if not number_ok(factor) or factor <= 0:
                raise GreeksRefusal("stock_inputs", "invalid raw basis factor")
            if (not number_ok(row["close"]) or row["close"] <= 0
                    or not number_ok(bars.get(symbol, {}).get(day))
                    or (not raw and row["close"] != bars[symbol][day])
                    or (raw and not math.isclose(row["close"]*factor, bars[symbol][day],
                                                rel_tol=1e-10, abs_tol=1e-9))):
                raise GreeksRefusal("stock_inputs", "duplicate, missing or mismatched raw close")
            indexed[day, symbol] = row
        expected = {(day, symbol) for day in sessions for symbol in symbols}
        if set(indexed) != expected:
            raise GreeksRefusal("stock_inputs", "incomplete daily stock grid")
        for symbol in symbols:
            known_sessions = {d for d in bars[symbol] if sessions[0] <= d <= sessions[-1]}
            if known_sessions != set(sessions):
                raise GreeksRefusal("stock_account", "curve does not cover the pinned bar calendar")
        self._owned()
        market, fallback = [], 0
        self._stock_quote_days = self._stock_forward_days = 0
        for i, day in enumerate(sessions):
            prior = sessions[max(0, i-1)]
            changed = {symbol for symbol in symbols if raw and i and
                       indexed[day, symbol]["basis_factor"] is not None and
                       indexed[prior, symbol]["basis_factor"] is not None and
                       indexed[day, symbol]["basis_factor"] != indexed[prior, symbol]["basis_factor"]}
            event_names = {e.get("symbol") for e in events if e.get("date") == day} | changed
            if any(book["symbol"] in event_names and book["fill_date"] <= day
                   and book["expiry"] > prior for book in books):
                raise GreeksRefusal("stock_corporate_action", "held book crosses unsupported action")
            for symbol in changed:
                if not any(e.get("symbol") == symbol and e.get("date") == day for e in events):
                    raise GreeksRefusal("stock_corporate_action", "unattested basis change")

        for day in sessions:
            deltas = {symbol: [] for symbol in symbols}
            active, unknown = set(), {}
            for book in books:
                if book["fill_date"] <= day < book["expiry"]:
                    symbol = book["symbol"]
                    active.add(symbol)
                    factor = indexed[day, symbol].get("basis_factor", 1.)
                    if explicit and factor != book["factor"]:
                        raise GreeksRefusal("stock_inputs", "held quote and raw stock basis disagree")
                    greeks, reason = self._greeks_at(book, day, quotes, bars)
                    if explicit and isinstance(reason, tuple):
                        unknown.setdefault(symbol, set()).update(reason)
                        continue
                    if reason:
                        raise GreeksRefusal("stock_greeks", reason)
                    fallback += greeks.forward_source == "spot"
                    self._stock_quote_days += 1
                    if raw and factor != book["factor"]:
                        raise GreeksRefusal("stock_inputs", "held quote and raw stock basis disagree")
                    delta = greeks.delta_sh
                    if raw and book.get("forward_leg"):
                        delta += forward_leg_spot_delta(book["forward_leg"], greeks.forward,
                                                        self._spot(bars, book, day))
                        self._stock_forward_days += 1
                    deltas[book["symbol"]].append(delta*factor/book["factor"])
            for symbol in symbols:
                bar = {k: v for k, v in indexed[day, symbol].items() if k != "basis_factor"}
                signal = symbol not in unknown
                market.append({**bar, "delta_sh": math.fsum(deltas[symbol]) if signal else None,
                               "active": symbol in active, "known_at": day,
                               **({"signal_available": signal, "price_available": (day, symbol) not in unavailable,
                                   **({"unavailable_signal_reasons": sorted(unknown[symbol])}
                                      if not signal else {})}
                                  if explicit else {})})
        return market, fallback

    def run(self, ctx, inputs):
        """Derive daily exposures and lagged funding, then replay fixed option orders.

        Parameters
        ----------
        ctx : NodeContext
            Passed to the existing daily-stock ledger.
        inputs : dict
            Complete raw stock_bars, dividends with payment dates, and coverage.

        Returns
        -------
        dict
            Stock trades, daily incremental accounts and source-audited summary.

        Raises
        ------
        GreeksRefusal
            Source, calendar, quote, seal or frozen-order funding incompatibility.
        ValueError
            The core stock input or accounting contract is violated.
        """
        table, shas = self._read_inputs(Path(self.params["run_dir"]))
        _domain, symbols, multiplier = self._domain(table)
        crossing, by_method = self._census(table)
        kept, _excluded = self._apply_crossing(crossing, by_method)
        method = self.params["methods"][0]
        trades = kept[method]
        curve, sessions, decisions = self._stock_account(table, trades)
        self._stock_input_dates(inputs, sessions)
        bars, bar_shas = self._read_bars(table, symbols)
        books = self._load_books({"method": method, "trades": trades,
                                  "bars": bars, "multiplier": multiplier})
        if self.params.get("raw_stock", False):
            hedges = {f"{method}|{t['id']}": t.get("hedge") for t in trades}
            for book in books:
                book["forward_leg"] = hedges[book["key"]]
        quotes = ChainQuotes(table["plan"]["source_pins"]["chain"], self._seal(),
                             self.params["chain_cache_days"], self.params.get("quote_iv_field", "iv"))
        market, fallback = self._stock_market(inputs, sessions, symbols, books, bars, quotes)
        fill_days = {t["fill_date"] for t in trades}
        cash = [{"date": day, "free_cash": curve[max(0, i-1)]["funding"]-curve[max(0, i-1)]["reserve"]}
                for i, day in enumerate(sessions)]
        stock_policy = self.params["stock_hedge"]
        if self.params.get("explicit_availability", False):
            stock_policy = {**stock_policy, "explicit_availability": True}
        replay = DailyStockHedge(self.key, stock_policy).run(ctx, {
            "sessions": sessions, "symbols": symbols,
            "decision_dates": sorted(set(decisions) | fill_days),
            "cash": cash, "market": market,
            "dividends": inputs["dividends"], "coverage": inputs["coverage"],
            **{k: inputs[k] for k in ("settlement_sessions", "non_settlement_dates") if k in inputs}})
        for actual, row in zip(curve, replay["daily"], strict=True):
            spendable = actual["funding"]-actual["reserve"]+row["stock_cash"]
            if not math.isfinite(spendable) or spendable < 0:
                raise GreeksRefusal("stock_funding_conflict", "frozen option orders leave insufficient stock cash")
            row["actual_close_available_cash"] = spendable
        replay["summary"]["adapter"] = {
            "method": method, "option_orders": "fixed; no solver or funding feedback",
            "sizing_cash": "prior-session funding minus reserve",
            "mio_dates": decisions, "option_fill_dates": sorted(fill_days),
            "forward_spot_book_days": fallback, "sealed_from": self._seal(),
            "sources": {**shas, **bar_shas, **{f"chain/{f}": v for f, v in quotes.files.items()}}}
        if self.params.get("raw_stock", False):
            replay["summary"]["adapter"].update(
                input_provenance=dict(inputs["input_provenance"]),
                input_projection_sha256=hashlib.sha256(json.dumps(
                    inputs, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
                held_quote_book_days=self._stock_quote_days,
                forward_book_days=self._stock_forward_days,
                delta_basis="raw shares; options plus saved forwards",
                quote_iv_field=self.params.get("quote_iv_field", "iv"))
        return replay
