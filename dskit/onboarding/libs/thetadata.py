"""ThetaData daily option chains and underlying bars through the onboarding contract.

ThetaData serves OPRA-derived history from a local Theta Terminal (a Java
process that logs in on its own and answers REST on loopback). A project that
wants the whole market's daily chains as WORM evidence needs thousands of
roots times ten years of days pulled resumably; this pack owns that stack once
(ADR-0263). A child declares roots in priority order, the data window, the
fields it wants, and how many requests may run at once.

What the pack decides, and why:

- One unit of work is one (root, trade date). The whole chain is one
  ``expiration=*`` request per endpoint, merged on (expiration, strike, right):
  the end-of-day report (``greeks/eod``, or plain ``eod`` where the plan has no
  greeks) and open interest. A contract that has open interest but no trade is
  still emitted, with its trade fields null. Vendor fields ride through
  verbatim; the known ones are always present so the table has fixed columns.
- Dates run NEWEST to OLDEST per root, roots in declared order, and the cursor
  is the oldest date done: a month that ends early still holds the recent
  years of the roots that matter. A pull does at most ``batch_units`` units, so
  one ``acquire backfill`` is bounded and the caller repeats it until a pull
  emits nothing.
- ``end`` is REQUIRED and exclusive. A pull always declares its data cut; none
  can run "up to now" by omission.
- Retry is the shared policy: 429, 5xx and transport faults wait
  ``Retry-After`` or ``backoff``; 570 (``LARGE_REQUEST``) splits the request by
  expiration; 204 and 472 are an empty day (a holiday or a root with no chain);
  any other status refuses naming the status and path. The connector holds no
  secret: the Terminal logs in itself.
- ``concurrency`` fetches units in parallel with ORDERED output, so the cursor
  stays contiguous whatever the speed.
- ``option_trade_quote`` (ADR-0343) is the exception to whole-chain units: one
  unit is one declared (root, trade date, expiration, right) from ``units``,
  fetched as one ``strike=*`` request; its cursor counts units done in declared
  order, and a 570 refuses (one expiration and right cannot be split).

Import cost: stdlib only; the default transport is ``urllib``.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import threading
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from statistics import median

from ..base import AssetError, MODES, parse_utc
from ..connector import PROTOCOL, Connector, backoff, retry_after
from .parquet_export import SnapshotParquetExport

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_BATCH_UNITS",
    "DEFAULT_CONCURRENCY",
    "DEFAULT_EMPTY_GUARD",
    "DEFAULT_OI_WINDOW_DAYS",
    "EMPTY_GUARD_ACTIONS",
    "DEFAULT_RETRIES",
    "DEFAULT_TIMEOUT_S",
    "EMPTY_STATUSES",
    "LARGE_REQUEST_STATUS",
    "MAX_CONCURRENCY",
    "OPTION_EOD_STREAM",
    "OPTION_QUOTE_AT_STREAM",
    "OPTION_TRADE_QUOTE_STREAM",
    "QUOTE_AT_FIELDS",
    "QUOTE_AT_KEY_FIELDS",
    "TRADE_QUOTE_FIELDS",
    "TRADE_QUOTE_KEY_FIELDS",
    "UNIT_RIGHTS",
    "OPTION_FIELDS",
    "OPTION_KEY_FIELDS",
    "UNDERLYING_FIELDS",
    "UNDERLYING_KEY_FIELDS",
    "UNDERLYING_STREAM",
    "ThetaDataConnector",
    "ThetaOptionEodExport",
    "ThetaTradeQuoteExport",
    "urllib_get",
]

OPTION_EOD_STREAM = "option_eod"
UNDERLYING_STREAM = "underlying_eod"
OPTION_QUOTE_AT_STREAM = "option_quote_at"
QUOTE_AT_KEY_FIELDS = ("symbol", "expiration", "strike", "right", "date", "time_of_day")
QUOTE_AT_FIELDS = (
    "symbol", "expiration", "strike", "right", "date", "time_of_day", "timestamp",
    "bid_size", "bid_exchange", "bid", "bid_condition",
    "ask_size", "ask_exchange", "ask", "ask_condition",
)
OPTION_TRADE_QUOTE_STREAM = "option_trade_quote"
#: Each trade print with the NBBO in force: the vendor's names verbatim, plus ``date``.
TRADE_QUOTE_FIELDS = (
    "symbol", "expiration", "strike", "right", "date", "trade_timestamp", "quote_timestamp",
    "sequence", "size", "price", "condition", "exchange",
    "ext_condition1", "ext_condition2", "ext_condition3", "ext_condition4",
    "bid", "bid_size", "bid_exchange", "bid_condition",
    "ask", "ask_size", "ask_exchange", "ask_condition",
)
TRADE_QUOTE_KEY_FIELDS = ("symbol", "expiration", "strike", "right", "date",
                          "trade_timestamp", "sequence")
#: Rights a declared ``units`` entry may name; also the value sent to the Terminal.
UNIT_RIGHTS = ("call", "put")
_UNIT_KEYS = ("root", "date", "expiration", "right")
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
#: The LOG tag of a unit the Terminal answered with no data, followed by the unit as JSON.
_EMPTY_UNIT_TAG = "empty_unit"
OPTION_KEY_FIELDS = ("symbol", "expiration", "strike", "right", "date")
UNDERLYING_KEY_FIELDS = ("symbol", "date")
OPTION_FIELDS = (
    "symbol", "expiration", "strike", "right", "date", "created", "last_trade",
    "timestamp", "open", "high", "low", "close", "volume", "count",
    "bid_size", "bid_exchange", "bid_condition", "bid",
    "ask_size", "ask_exchange", "ask_condition", "ask", "open_interest",
    "delta", "theta", "vega", "rho", "epsilon", "lambda", "gamma",
    "vanna", "charm", "vomma", "veta", "vera", "speed", "zomma", "color",
    "ultima", "d1", "d2", "dual_delta", "dual_gamma", "implied_vol",
    "iv_error", "underlying_timestamp", "underlying_price",
)
UNDERLYING_FIELDS = (
    "symbol", "date", "created", "last_trade", "open", "high", "low", "close",
    "volume", "count", "bid_size", "bid_exchange", "bid_condition", "bid",
    "ask_size", "ask_exchange", "ask_condition", "ask",
)

DEFAULT_BASE_URL = "http://127.0.0.1:25503"
DEFAULT_BATCH_UNITS = 500
DEFAULT_CONCURRENCY = 1
MAX_CONCURRENCY = 8
DEFAULT_RETRIES = 5
DEFAULT_EMPTY_GUARD = 20
DEFAULT_OI_WINDOW_DAYS = 1
EMPTY_GUARD_ACTIONS = ("refuse", "scan")
DEFAULT_EMPTY_GUARD_ACTION = "refuse"
_OI_CACHE_BLOCKS = 6
DEFAULT_RETRY_BASE_S = 1.0
DEFAULT_TIMEOUT_S = 300
#: A day with no data: 204 No Content, and the Terminal's 472 "no data".
EMPTY_STATUSES = (204, 472)
LARGE_REQUEST_STATUS = 570

_EOD_PATH = "/v3/option/history/eod"
_GREEKS_PATH = "/v3/option/history/greeks/eod"
_OI_PATH = "/v3/option/history/open_interest"
_EXPIRATIONS_PATH = "/v3/option/list/expirations"
_STOCK_EOD_PATH = "/v3/stock/history/eod"
_INDEX_EOD_PATH = "/v3/index/history/eod"
_AT_TIME_PATH = "/v3/option/at_time/quote"
_TRADE_QUOTE_PATH = "/v3/option/history/trade_quote"
_UNDERLYING_PATHS = {"stock": _STOCK_EOD_PATH, "index": _INDEX_EOD_PATH}
_PROBE_PATH = "/v3/stock/list/symbols"
#: Flat one-record-per-line output; the default JSON nests rows under contracts.
_FORMAT = "ndjson"
_UNKNOWN_SYMBOL = b"Unknown symbol"
_STREAMS = (OPTION_EOD_STREAM, UNDERLYING_STREAM, OPTION_QUOTE_AT_STREAM,
            OPTION_TRADE_QUOTE_STREAM)
#: The one cursor entry of the trade-quote stream (state values are dicts of dicts).
_UNITS_CURSOR = "units"
_RIGHTS = {"C": "call", "CALL": "call", "P": "put", "PUT": "put"}
_EXCERPT_CHARS = 200
_THROTTLED = 429
_SERVER_FAULT = 500
_WINDOW_FACTOR = 2


def urllib_get(url, params, timeout):
    """Perform one HTTP GET over stdlib urllib — the default getter.

    Parameters
    ----------
    url : str
        Scheme, host and path — no query string.
    params : dict
        Query parameters, URL-encoded here.
    timeout : float
        Socket timeout in seconds.

    Returns
    -------
    tuple
        ``(status, headers, body)``; non-2xx statuses are RETURNED, only a
        transport fault raises.

    Raises
    ------
    OSError
        On a refused connection, DNS failure or timeout.
    """
    full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    try:
        with urllib.request.urlopen(full, timeout=timeout) as response:
            return response.getcode(), dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        found = dict(exc.headers.items()) if exc.headers is not None else {}
        return exc.code, found, exc.read()


class _TooLarge(Exception):
    """The Terminal refused a request as too large (570)."""


def _compact(day):
    """``YYYYMMDD`` for a ``date``."""
    return day.strftime("%Y%m%d")


def _weekdays_descending(first, last):
    """Weekdays from ``last`` down to ``first``, both inclusive."""
    day = last
    while day >= first:
        if day.weekday() < 5:
            yield day
        day -= timedelta(days=1)


def _iso_date(value):
    """Return ``YYYY-MM-DD`` for an ISO string, a ``YYYYMMDD`` string or an int."""
    text = str(value)
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise AssetError([f"Theta Terminal returned an unusable date {value!r}"]) from exc


def _parse(body):
    """Parse a body: a JSON array, ``{"response": [...]}``, or one record per line."""
    text = body.decode("utf-8").strip()
    if text.startswith("[") or text.startswith('{"response"'):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _rows(payload):
    """Return the record list of a JSON body: a bare list or ``{"response": [...]}``."""
    if isinstance(payload, dict) and "response" in payload:
        payload = payload["response"]
    if not isinstance(payload, list) or not all(isinstance(r, dict) for r in payload):
        raise AssetError([f"Theta Terminal returned {type(payload).__name__} that is "
                          "not a list of records (expected a list or {'response': [...]})"])
    return payload


def _ordered(work, items, workers):
    """Yield ``work(item)`` in ITEM order, ``workers`` at a time."""
    if workers == 1:
        for item in items:
            yield work(item)
        return
    window = workers * _WINDOW_FACTOR
    pool = ThreadPoolExecutor(max_workers=workers)
    pending = deque()
    try:
        for item in items:
            pending.append(pool.submit(work, item))
            if len(pending) >= window:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()
    finally:
        # An error or a closed generator must not wait on up to ``window``
        # in-flight units that can each retry for minutes.
        pool.shutdown(wait=False, cancel_futures=True)


class ThetaDataConnector(Connector):
    """ThetaData daily option chains and underlying bars, cursored per root.

    Parameters
    ----------
    getter : callable or None
        ``getter(url, params, timeout) -> (status, headers, body)``; default
        :func:`urllib_get`. Injected in tests.
    sleeper : callable or None
        ``sleeper(seconds)``; default ``time.sleep``.

    Examples
    --------
    ::

        connector = ThetaDataConnector()
        connector.discover({"symbols": ["SPY"], "start": "2016-01-04",
                            "end": "2026-01-01"})
    """

    def __init__(self, getter=None, sleeper=None):
        self._getter = urllib_get if getter is None else getter
        self._sleeper = time.sleep if sleeper is None else sleeper
        self._expirations_by_root = {}
        self._oi_blocks = OrderedDict()
        self._oi_lock = threading.Lock()

    def spec(self):
        """Declare the default-deny configuration catalogue.

        Returns
        -------
        dict
            Connector knob declarations.
        """
        return {"params": {
            "symbols": {
                "required": True,
                "notes": "Option roots in PULL ORDER; each has its own cursor, "
                         "so a root added later backfills while the rest resume.",
            },
            "start": {
                "required": True,
                "notes": "Earliest trade date (inclusive).",
            },
            "end": {
                "required": True,
                "notes": "EXCLUSIVE upper bound on trade dates. Required: a pull "
                         "always declares its data cut.",
            },
            "base_url": {
                "notes": f"Theta Terminal REST address; default {DEFAULT_BASE_URL}. "
                         "Use one spelling consistently (127.0.0.1, not localhost).",
            },
            "greeks": {
                "notes": "True (default) pulls greeks/eod (Standard plan and up); "
                         "False pulls plain eod, which the free plan allows.",
            },
            "open_interest": {
                "notes": "True (default) also pulls open interest and merges it.",
            },
            "batch_units": {
                "notes": "Most (root, date) units one pull does; default "
                         f"{DEFAULT_BATCH_UNITS}. Repeat the pull until it emits nothing.",
            },
            "concurrency": {
                "notes": f"Parallel requests, 1..{MAX_CONCURRENCY}; default "
                         f"{DEFAULT_CONCURRENCY}. Stay at or below the plan's limit.",
            },
            "oi_window_days": {
                "notes": "Calendar days of open interest fetched per request (one range "
                         "request answers every unit in its aligned window); default "
                         f"{DEFAULT_OI_WINDOW_DAYS} = one request per unit. 20 roughly halves "
                         "the request count of a pull. A window the Terminal calls too "
                         "large falls back to one request per day for that window.",
            },
            "empty_guard_action": {
                "notes": "refuse (default): a root with no chain in its first empty_guard "
                         "weekdays from the newest end is refused. scan: never refuse on "
                         "recent emptiness (a delisted root has old history but empty recent "
                         "days); scan the whole window and LOG a root that never returned a "
                         "chain. Use scan for vendor-listed roots.",
            },
            "empty_guard": {
                "notes": "Refuse a root whose first N consecutive weekdays (newest "
                         "first) return no chain and which has never returned one; "
                         f"default {DEFAULT_EMPTY_GUARD}. Catches a misspelled root, an "
                         "index, or a plan or session fault answering 'no data'.",
            },
            "quote_times": {
                "notes": "Clock times HH:MM:SS (US Eastern, as the Terminal reads them) "
                         "for the option_quote_at stream: the whole chain's last NBBO at "
                         "or before each time, one request per (root, date, time).",
            },
            "units": {
                "notes": "Chains for the option_trade_quote stream, in PULL ORDER: a list of "
                         "{root, date, expiration, right} (ISO dates, right call or put, "
                         "unique, every date before end). One request per unit returns every "
                         "trade of that expiration and right on that date with the quote in "
                         "force. The cursor counts units done, so units may be appended later "
                         "but not edited or reordered.",
            },
            "underlying_kind": {
                "notes": "stock (default) or index: which history endpoint the "
                         "underlying_eod stream reads. Stock bars need a Stock plan; "
                         "index prices work on the free Index plan.",
            },
            "retries": {
                "notes": f"Attempts per request; default {DEFAULT_RETRIES}.",
            },
            "retry_base_s": {
                "notes": f"First retry wait in seconds; default {DEFAULT_RETRY_BASE_S}.",
            },
            "timeout_s": {
                "notes": f"Socket timeout per request; default {DEFAULT_TIMEOUT_S}.",
            },
        }}

    def resolve_knobs(self, config):
        """Validate config and apply the pack's defaults.

        Parameters
        ----------
        config : dict
            Connector configuration after platform-reserved keys are removed.

        Returns
        -------
        dict
            Fully resolved knobs, dates as ``date`` objects.

        Raises
        ------
        AssetError
            Listing all malformed values.
        """
        if not isinstance(config, dict):
            raise AssetError([f"config must be a dict, got {type(config).__name__}"])
        problems = []
        symbols = config.get("symbols")
        if (not isinstance(symbols, list) or not symbols
                or not all(isinstance(s, str) and s for s in symbols)
                or len(set(symbols)) != len(symbols)):
            problems.append("config.symbols must be a non-empty list of unique strings")
        dates = {}
        for name in ("start", "end"):
            value = config.get(name)
            try:
                dates[name] = parse_utc(value).date()
            except Exception:
                problems.append(f"config.{name} must be an ISO date, got {value!r}")
        if len(dates) == 2 and dates["end"] <= dates["start"]:
            problems.append("config.end must be after config.start")
        flags = {}
        for name in ("greeks", "open_interest"):
            flags[name] = config.get(name, True)
            if not isinstance(flags[name], bool):
                problems.append(f"config.{name} must be a boolean")
        ints = {}
        for name, default, low, high in (
            ("batch_units", DEFAULT_BATCH_UNITS, 1, None),
            ("concurrency", DEFAULT_CONCURRENCY, 1, MAX_CONCURRENCY),
            ("retries", DEFAULT_RETRIES, 1, None),
            ("empty_guard", DEFAULT_EMPTY_GUARD, 1, None),
            ("oi_window_days", DEFAULT_OI_WINDOW_DAYS, 1, 366),
        ):
            value = config.get(name, default)
            ints[name] = value
            if (isinstance(value, bool) or not isinstance(value, int)
                    or value < low or (high is not None and value > high)):
                bound = f"{low}..{high}" if high else f">= {low}"
                problems.append(f"config.{name} must be an int {bound}, got {value!r}")
        floats = {}
        for name, default in (("retry_base_s", DEFAULT_RETRY_BASE_S),
                              ("timeout_s", DEFAULT_TIMEOUT_S)):
            value = config.get(name, default)
            floats[name] = value
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                problems.append(f"config.{name} must be a positive number, got {value!r}")
        times = config.get("quote_times", [])
        if (not isinstance(times, list) or len(set(map(str, times))) != len(times)
                or not all(isinstance(t, str) and len(t) == 8 and t[2] == ":" and t[5] == ":"
                           and t.replace(":", "").isdigit() for t in times)):
            problems.append(f"config.quote_times must be a list of unique HH:MM:SS, got {times!r}")
        units = config.get("units", [])
        problems.extend(self._unit_problems(units, dates.get("end")))
        kind = config.get("underlying_kind", "stock")
        if kind not in _UNDERLYING_PATHS:
            problems.append(f"config.underlying_kind must be one of {sorted(_UNDERLYING_PATHS)}")
        action = config.get("empty_guard_action", DEFAULT_EMPTY_GUARD_ACTION)
        if action not in EMPTY_GUARD_ACTIONS:
            problems.append(f"config.empty_guard_action must be one of {EMPTY_GUARD_ACTIONS}")
        base_url = config.get("base_url", DEFAULT_BASE_URL)
        if not isinstance(base_url, str) or not base_url.startswith("http"):
            problems.append(f"config.base_url must be an http URL, got {base_url!r}")
        if problems:
            raise AssetError(problems)
        return {
            "symbols": list(symbols), "start": dates["start"], "end": dates["end"],
            "base_url": base_url.rstrip("/"), "quote_times": list(times), "empty_guard_action": action,
            "underlying_kind": kind, "units": [dict(unit) for unit in units],
            **flags, **ints, **floats,
        }

    @staticmethod
    def _unit_problems(units, end):
        """Return every problem with the ``units`` knob.

        Parameters
        ----------
        units : object
            The configured value: a list of ``{root, date, expiration, right}``.
        end : date or None
            The exclusive data cut; ``None`` when ``end`` itself is malformed.

        Returns
        -------
        list of str
            Empty when every unit is well formed, unique and dated before ``end``.
        """
        if not isinstance(units, list):
            return [f"config.units must be a list of {{{', '.join(_UNIT_KEYS)}}}, got {units!r}"]
        problems, seen = [], set()
        for index, unit in enumerate(units):
            where = f"config.units[{index}]"
            if not isinstance(unit, dict) or set(unit) != set(_UNIT_KEYS):
                problems.append(f"{where} must have exactly the keys {list(_UNIT_KEYS)}, got {unit!r}")
                continue
            if not isinstance(unit["root"], str) or not unit["root"]:
                problems.append(f"{where}.root must be a non-empty string")
            if unit["right"] not in UNIT_RIGHTS:
                problems.append(f"{where}.right must be one of {UNIT_RIGHTS}, got {unit['right']!r}")
            days = {}
            for name in ("date", "expiration"):
                value = unit[name]
                try:
                    if not isinstance(value, str) or not _ISO_DAY.fullmatch(value):
                        raise ValueError
                    days[name] = date.fromisoformat(value)
                except ValueError:
                    problems.append(f"{where}.{name} must be an ISO date YYYY-MM-DD, got {value!r}")
            if len(days) == 2 and days["expiration"] < days["date"]:
                problems.append(f"{where} expires ({unit['expiration']}) before it trades ({unit['date']})")
            if "date" in days and end is not None and days["date"] >= end:
                problems.append(f"{where}.date {unit['date']} is on or after config.end {end} (exclusive)")
            key = tuple(str(unit[name]) for name in _UNIT_KEYS)
            if key in seen:
                problems.append(f"{where} repeats an earlier unit {dict(unit)!r}")
            seen.add(key)
        return problems

    # ------------------------------------------------------------------
    # transport

    def _get_json(self, knobs, path, params):
        """One request with the shared retry policy; the record list or ``[]``."""
        url = knobs["base_url"] + path
        attempts = knobs["retries"]
        for attempt in range(1, attempts + 1):
            last = attempt == attempts
            try:
                status, headers, body = self._getter(url, params, knobs["timeout_s"])
            except OSError as exc:
                if last:
                    raise AssetError([
                        f"Theta Terminal unreachable at {knobs['base_url']} after "
                        f"{attempts} attempt(s); is it running and logged in?"]) from exc
                self._sleeper(backoff(attempt, knobs["retry_base_s"]))
                continue
            if status in EMPTY_STATUSES:
                if _UNKNOWN_SYMBOL in body:
                    raise AssetError([f"Theta Terminal {path}: "
                                      f"{body[:_EXCERPT_CHARS].decode('utf-8', 'replace')}"])
                return []
            if status == LARGE_REQUEST_STATUS:
                raise _TooLarge(path)
            if status == _THROTTLED or status >= _SERVER_FAULT:
                if last:
                    raise AssetError([
                        f"Theta Terminal {path} still answering {status} after "
                        f"{attempts} attempt(s)"])
                wait = backoff(attempt, knobs["retry_base_s"])
                self._sleeper(retry_after(headers, wait))
                continue
            if status != 200:
                excerpt = body[:_EXCERPT_CHARS].decode("utf-8", "replace")
                raise AssetError([f"Theta Terminal {path} answered {status}: {excerpt}"])
            if not body.strip():
                return []
            try:
                return _rows(_parse(body))
            except ValueError as exc:
                raise AssetError([f"Theta Terminal {path} returned invalid JSON"]) from exc
        raise AssetError([f"Theta Terminal {path}: no attempt was made"])

    def _chain(self, knobs, path, symbol, day, ranged, extra=None):
        """Every contract of ``symbol`` on ``day`` from one endpoint.

        ``ranged`` endpoints take start/end dates; open interest takes ``date``.
        """
        def params(expiration):
            base = {"symbol": symbol, "expiration": expiration, "format": _FORMAT}
            if ranged:
                base.update(start_date=_compact(day), end_date=_compact(day))
            else:
                base["date"] = _compact(day)
            base.update(extra or {})
            return base

        try:
            return self._get_json(knobs, path, params("*"))
        except _TooLarge:
            pass
        rows = []
        for expiration in self._expirations(knobs, symbol):
            if expiration < day.isoformat():
                continue
            try:
                rows.extend(self._get_json(knobs, path, params(expiration)))
            except _TooLarge as exc:
                raise AssetError([f"Theta Terminal {path} {symbol} {day} expiration "
                                  f"{expiration} is too large even alone"]) from exc
        return rows

    def _expirations(self, knobs, symbol):
        """Return the root's listed expirations as ISO dates, cached per root."""
        if symbol not in self._expirations_by_root:
            listed = self._get_json(knobs, _EXPIRATIONS_PATH,
                                    {"symbol": symbol, "format": _FORMAT})
            self._expirations_by_root[symbol] = sorted(
                {_iso_date(item.get("expiration")) for item in listed})
        return self._expirations_by_root[symbol]

    # ------------------------------------------------------------------
    # normalization

    @staticmethod
    def _contract(row, where):
        right = _RIGHTS.get(str(row.get("right", "")).upper())
        if right is None:
            raise AssetError([f"Theta Terminal {where} row has unknown right "
                              f"{row.get('right')!r}"])
        try:
            return (_iso_date(row["expiration"]), float(row["strike"]), right)
        except (KeyError, TypeError, ValueError) as exc:
            raise AssetError([f"Theta Terminal {where} row lacks a usable expiration "
                              f"or strike: {str(row)[:_EXCERPT_CHARS]}"]) from exc

    @staticmethod
    def _latest_interest(rows, where):
        """Return {contract: (stamp, open_interest)}: OPRA re-sends, the latest stamp wins."""
        found = {}
        for row in rows:
            key = ThetaDataConnector._contract(row, where)
            stamp = str(row.get("timestamp") or "")
            if key not in found or stamp >= found[key][0]:
                found[key] = (stamp, row.get("open_interest"))
        return found

    def _interest(self, knobs, symbol, day):
        """Return one day's open interest, from a window request when the knob asks."""
        where = f"{symbol} {day} {_OI_PATH}"
        window = knobs["oi_window_days"]
        if window == 1:
            return self._latest_interest(self._chain(knobs, _OI_PATH, symbol, day, False), where)
        first = date.fromordinal(day.toordinal() // window * window)
        start = max(first, knobs["start"])
        stop = min(first + timedelta(days=window - 1), knobs["end"] - timedelta(days=1))
        with self._oi_lock:
            if (symbol, start) not in self._oi_blocks:
                self._oi_blocks[(symbol, start)] = self._interest_block(
                    knobs, symbol, start, stop)
                while len(self._oi_blocks) > _OI_CACHE_BLOCKS:
                    self._oi_blocks.popitem(last=False)
            block = self._oi_blocks[(symbol, start)]
        if block is None:                     # the Terminal refused the window as too large
            return self._latest_interest(self._chain(knobs, _OI_PATH, symbol, day, False), where)
        return block.get(day.isoformat(), {})

    def _interest_block(self, knobs, symbol, start, stop):
        """Return {date: {contract: (stamp, oi)}} for a window, or None when too large."""
        try:
            rows = self._get_json(knobs, _OI_PATH, {
                "symbol": symbol, "expiration": "*", "start_date": _compact(start),
                "end_date": _compact(stop), "format": _FORMAT})
        except _TooLarge:
            return None
        by_day = {}
        for row in rows:
            stamp = str(row.get("timestamp") or "")
            if len(stamp) < 10:
                raise AssetError([f"Theta Terminal {_OI_PATH} {symbol} {start}..{stop} row "
                                  "has no timestamp to date it"])
            by_day.setdefault(stamp[:10], []).append(row)
        return {day: self._latest_interest(group, f"{symbol} {day} {_OI_PATH}")
                for day, group in by_day.items()}

    def _day(self, knobs, unit):
        """Return the merged, ordered rows of one (root, date) unit."""
        symbol, day = unit
        path = _GREEKS_PATH if knobs["greeks"] else _EOD_PATH
        merged = {}
        for row in self._chain(knobs, path, symbol, day, True):
            key = self._contract(row, f"{symbol} {day} {path}")
            if key in merged:
                raise AssetError([f"Theta Terminal {path} {symbol} {day} repeats "
                                  f"contract {key}"])
            merged[key] = dict(row)
        interest = self._interest(knobs, symbol, day) if knobs["open_interest"] else {}
        out = []
        for key in sorted(set(merged) | set(interest)):
            data = {name: None for name in OPTION_FIELDS}
            data.update(merged.get(key, {}))
            data.update(symbol=symbol, expiration=key[0], strike=key[1],
                        right=key[2], date=day.isoformat())
            if key in interest:
                data["open_interest"] = interest[key][1]
            out.append(data)
        return unit, out

    def _quote_day(self, knobs, unit):
        """Return the NBBO snapshots of one (root, date) unit at every declared time."""
        symbol, day = unit
        out = []
        for moment in knobs["quote_times"]:
            seen = set()
            batch = []
            for row in self._chain(knobs, _AT_TIME_PATH, symbol, day, True,
                                   {"time_of_day": moment}):
                key = self._contract(row, f"{symbol} {day} {moment} {_AT_TIME_PATH}")
                if key in seen:
                    raise AssetError([f"Theta Terminal {_AT_TIME_PATH} {symbol} {day} "
                                      f"{moment} repeats contract {key}"])
                seen.add(key)
                data = {name: None for name in QUOTE_AT_FIELDS}
                data.update(row)
                data.update(symbol=symbol, expiration=key[0], strike=key[1], right=key[2],
                            date=day.isoformat(), time_of_day=moment)
                batch.append((key, data))
            out.extend(data for _key, data in sorted(batch, key=lambda item: item[0]))
        return unit, out

    def _trade_quote_unit(self, knobs, unit):
        """Return every trade, with its quote, of one declared unit, in vendor order.

        Parameters
        ----------
        knobs : dict
            Resolved knobs.
        unit : dict
            One ``{root, date, expiration, right}`` entry of ``knobs["units"]``.

        Returns
        -------
        tuple
            ``(unit, rows)``; ``rows`` is empty for a 204/472 answer.

        Raises
        ------
        AssetError
            On a 570 (one expiration and right is the floor: nothing to split), or
            a row whose contract is not the unit's expiration and right.
        """
        symbol, day = unit["root"], date.fromisoformat(unit["date"])
        expiration = date.fromisoformat(unit["expiration"])
        where = f"{symbol} {unit['date']} {unit['expiration']} {unit['right']} {_TRADE_QUOTE_PATH}"
        try:
            rows = self._get_json(knobs, _TRADE_QUOTE_PATH, {
                "symbol": symbol, "expiration": _compact(expiration), "strike": "*",
                "right": unit["right"], "date": _compact(day), "format": _FORMAT})
        except _TooLarge as exc:
            raise AssetError([f"Theta Terminal {where} is too large even for one expiration "
                              "and right; it cannot be split further"]) from exc
        out = []
        for row in rows:
            key = self._contract(row, where)
            if (key[0], key[2]) != (unit["expiration"], unit["right"]):
                raise AssetError([f"Theta Terminal {where} returned a row for another "
                                  f"contract {key}"])
            traded = str(row.get("trade_timestamp") or "")[:len(unit["date"])]
            if traded != unit["date"]:
                raise AssetError([f"Theta Terminal {where} returned a trade stamped "
                                  f"{row.get('trade_timestamp')!r}, not on {unit['date']}"])
            data = {name: None for name in TRADE_QUOTE_FIELDS}
            data.update(row)
            data.update(symbol=symbol, expiration=key[0], strike=key[1], right=key[2],
                        date=day.isoformat())
            out.append(data)
        return unit, out

    @staticmethod
    def _units_digest(units):
        """Return the SHA-256 of a list of units, the identity a cursor resumes on."""
        text = json.dumps([[unit[name] for name in _UNIT_KEYS] for unit in units])
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _trade_quote_messages(self, knobs, stream, cursors):
        """Emit the trade-quote records of the next ``batch_units`` pending units.

        The cursor is ``cursors["units"]``: ``done`` (units completed in declared
        order), ``digest`` (of those ``done`` units, so appended units resume and
        an edited or reordered list refuses), ``seen`` (any unit returned rows)
        and ``empty`` (units answered with no data). Each empty unit is also
        LOGged as ``<stream>: empty_unit <unit JSON>``, so the list of units with
        no data can be rebuilt from the acquire output.
        """
        units = knobs["units"]
        if not units:
            raise AssetError([f"{OPTION_TRADE_QUOTE_STREAM} needs config.units"])
        cursor = cursors.setdefault(_UNITS_CURSOR, {})
        done = cursor.get("done", 0)
        if done > len(units) or (done and cursor.get("digest") != self._units_digest(units[:done])):
            raise AssetError([
                f"{OPTION_TRADE_QUOTE_STREAM}: config.units no longer begins with the {done} "
                "unit(s) this store has pulled; units may be appended, never edited or "
                "reordered, so register a new store instead"])
        pending = units[done:done + knobs["batch_units"]]
        empties = 0
        for unit, rows in _ordered(lambda item: self._trade_quote_unit(knobs, item),
                                   pending, knobs["concurrency"]):
            for data in rows:
                yield self._record(stream, data)
            if rows:
                cursor["seen"] = True
            else:
                cursor["empty"] = cursor.get("empty", 0) + 1
                empties += 1
                yield {"protocol": PROTOCOL, "type": "LOG", "level": "info",
                       "message": f"{stream}: {_EMPTY_UNIT_TAG} "
                                  f"{json.dumps({k: unit[k] for k in _UNIT_KEYS}, sort_keys=True)}"}
                if (not cursor.get("seen") and empties >= knobs["empty_guard"]
                        and knobs["empty_guard_action"] == "refuse"):
                    raise AssetError([
                        f"{OPTION_TRADE_QUOTE_STREAM}: {empties} consecutive units up to "
                        f"{unit} returned no trades and none ever has; check the roots, "
                        "the plan and the Terminal session"])
            done += 1
            cursor["done"] = done
            cursor["digest"] = self._units_digest(units[:done])
        cursor.setdefault("empty", 0)
        if pending and done == len(units) and not cursor.get("seen"):
            yield {"protocol": PROTOCOL, "type": "LOG", "level": "warning",
                   "message": f"{OPTION_TRADE_QUOTE_STREAM}: none of the {done} declared "
                              "units returned a trade; recorded as done with none"}

    def _underlying(self, knobs, symbol):
        """Return the underlying daily rows of ``symbol`` over ``[start, end)``."""
        last = knobs["end"] - timedelta(days=1)
        try:
            path = _UNDERLYING_PATHS[knobs["underlying_kind"]]
            rows = self._get_json(knobs, path, {
                "symbol": symbol, "start_date": _compact(knobs["start"]),
                "end_date": _compact(last), "format": _FORMAT})
        except _TooLarge as exc:
            raise AssetError([f"Theta Terminal {path} {symbol} is too large; "
                              "narrow start/end"]) from exc
        if not rows:
            raise AssetError([f"Theta Terminal returned no stock bars for {symbol}; an "
                              "index or unsupported symbol, or a plan without stock data"])
        out = {}
        for row in rows:
            if not row.get("created"):
                raise AssetError([f"Theta Terminal {symbol} stock row has no `created` "
                                  "report date"])
            day = str(row["created"])[:10]
            if not knobs["start"].isoformat() <= day < knobs["end"].isoformat():
                continue
            if day in out:
                raise AssetError([f"Theta Terminal repeats {symbol} stock bar {day}"])
            data = {name: None for name in UNDERLYING_FIELDS}
            data.update(row)
            data.update(symbol=symbol, date=day)
            out[day] = data
        return [out[day] for day in sorted(out)]

    # ------------------------------------------------------------------
    # the four verbs

    def check(self, config):
        """Validate config and probe the Terminal; move no data.

        Raises
        ------
        AssetError
            If config is invalid or the Terminal does not answer.
        """
        knobs = self.resolve_knobs(config)
        self._get_json({**knobs, "retries": 1}, _PROBE_PATH, {"format": _FORMAT})

    def discover(self, config):
        """Describe the streams without touching the Terminal.

        Returns
        -------
        list of dict
            ``option_eod``, ``underlying_eod``, ``option_quote_at`` and
            ``option_trade_quote`` declarations.
        """
        self.resolve_knobs(config)
        return [
            {"stream": OPTION_EOD_STREAM, "schema": {"fields": list(OPTION_FIELDS)},
             "primary_key": list(OPTION_KEY_FIELDS)},
            {"stream": UNDERLYING_STREAM, "schema": {"fields": list(UNDERLYING_FIELDS)},
             "primary_key": list(UNDERLYING_KEY_FIELDS)},
            {"stream": OPTION_QUOTE_AT_STREAM, "schema": {"fields": list(QUOTE_AT_FIELDS)},
             "primary_key": list(QUOTE_AT_KEY_FIELDS)},
            {"stream": OPTION_TRADE_QUOTE_STREAM, "schema": {"fields": list(TRADE_QUOTE_FIELDS)},
             "primary_key": list(TRADE_QUOTE_KEY_FIELDS)},
        ]

    def read(self, config, streams, state, mode):
        """Emit schema, records and one checkpoint per call.

        Parameters
        ----------
        config : dict
            Connector configuration.
        streams : list of str
            Any of ``option_eod``, ``underlying_eod``, ``option_quote_at`` and
            ``option_trade_quote``.
        state : dict
            Prior checkpoint: ``state[option_eod][root] = {"oldest": ISO date}``,
            ``state[underlying_eod][root] = {"end": ISO date}``,
            ``state[option_trade_quote]["units"] = {"done": int, "digest": str, ...}``.
        mode : str
            Only ``backfill``: a live capture of a delayed history vendor
            would stamp yesterday as today.

        Yields
        ------
        dict
            Onboarding protocol messages.

        Raises
        ------
        AssetError
            On a bad argument, config, or Terminal failure.
        """
        if not isinstance(state, dict):
            raise AssetError([f"state must be a dict, got {state!r}"])
        if not isinstance(streams, list) or not streams:
            raise AssetError([f"streams must be a non-empty list, got {streams!r}"])
        if mode not in MODES:
            raise AssetError([f"mode must be one of {MODES}, got {mode!r}"])
        if mode != MODES[0]:
            raise AssetError(["thetadata supports backfill only"])
        for stream in streams:
            if stream not in _STREAMS:
                raise AssetError([f"unknown stream {stream!r}; discovered: {list(_STREAMS)}"])
        knobs = self.resolve_knobs(config)
        new_state = {key: {sym: dict(cur) for sym, cur in value.items()}
                     for key, value in state.items()}
        for stream in streams:
            fields = {OPTION_EOD_STREAM: OPTION_FIELDS, OPTION_QUOTE_AT_STREAM: QUOTE_AT_FIELDS,
                      UNDERLYING_STREAM: UNDERLYING_FIELDS,
                      OPTION_TRADE_QUOTE_STREAM: TRADE_QUOTE_FIELDS}[stream]
            yield {"protocol": PROTOCOL, "type": "SCHEMA", "stream": stream,
                   "schema": {"fields": list(fields)}}
            emit = {UNDERLYING_STREAM: self._underlying_messages,
                    OPTION_TRADE_QUOTE_STREAM: self._trade_quote_messages}.get(
                        stream, self._option_messages)
            yield from emit(knobs, stream, new_state.setdefault(stream, {}))
        yield {"protocol": PROTOCOL, "type": "STATE", "state": new_state}

    @staticmethod
    def _record(stream, data):
        return {"protocol": PROTOCOL, "type": "RECORD", "stream": stream,
                "effective_date": data["date"], "kind": "observation", "data": data}

    def _units(self, knobs, cursors):
        """Pending (root, date) units, roots in order, dates newest first."""
        last = knobs["end"] - timedelta(days=1)
        count = 0
        for symbol in knobs["symbols"]:
            top = last
            cursor = cursors.get(symbol, {})
            if cursor.get("newest") and last.isoformat() > cursor["newest"]:
                raise AssetError([
                    f"{symbol}: end {knobs['end']} is later than this store's pulled "
                    f"window (newest {cursor['newest']}); extending a store would leave "
                    "a gap, so register a new store instead"])
            if cursor.get("oldest"):
                top = min(top, date.fromisoformat(cursor["oldest"]) - timedelta(days=1))
            for day in _weekdays_descending(knobs["start"], top):
                if count >= knobs["batch_units"]:
                    return
                count += 1
                yield symbol, day

    @staticmethod
    def _window_exhausted(knobs, day):
        """Return True when no weekday remains on or after ``start`` below ``day``."""
        prev = day - timedelta(days=1)
        while prev.weekday() >= 5:
            prev -= timedelta(days=1)
        return prev < knobs["start"]

    def _option_messages(self, knobs, stream, cursors):
        units = self._units(knobs, cursors)
        newest = (knobs["end"] - timedelta(days=1)).isoformat()
        empties = {}
        day_rows = self._day if stream == OPTION_EOD_STREAM else self._quote_day
        if stream == OPTION_QUOTE_AT_STREAM and not knobs["quote_times"]:
            raise AssetError(["option_quote_at needs config.quote_times"])
        for (symbol, day), rows in _ordered(
                lambda unit: day_rows(knobs, unit), units, knobs["concurrency"]):
            cursor = cursors.setdefault(symbol, {})
            for data in rows:
                yield self._record(stream, data)
            if rows:
                cursor["seen"] = True
            elif not cursor.get("seen"):
                empties[symbol] = empties.get(symbol, 0) + 1
                if empties[symbol] >= knobs["empty_guard"] and knobs["empty_guard_action"] == "refuse":
                    raise AssetError([
                        f"{symbol}: {empties[symbol]} consecutive weekdays from "
                        f"{day.isoformat()} upward returned no chain and none ever "
                        "has; check the symbol, the plan and that it is an option root"])
            cursor.setdefault("newest", newest)
            cursor["oldest"] = day.isoformat()
            if not cursor.get("seen") and self._window_exhausted(knobs, day):
                cursor["no_chain"] = True
                yield {"protocol": PROTOCOL, "type": "LOG", "level": "warning",
                       "message": f"{symbol}: no option chain on any weekday in "
                                  f"{knobs['start']}..{knobs['end']}; recorded as done with none"}

    def _underlying_messages(self, knobs, stream, cursors):
        for symbol in knobs["symbols"]:
            if cursors.get(symbol, {}).get("end") == knobs["end"].isoformat():
                continue
            for data in self._underlying(knobs, symbol):
                yield self._record(stream, data)
            cursors[symbol] = {"end": knobs["end"].isoformat()}


def _weekdays_between(first, last) -> int:
    """Weekdays from ``first`` to ``last``, both included."""
    full, extra = divmod((last - first).days + 1, 7)
    day = first + timedelta(days=7 * full)
    return 5 * full + sum((day + timedelta(days=i)).weekday() < 5 for i in range(extra))


class ThetaOptionEodExport(SnapshotParquetExport):
    """Parquet export of ``option_eod`` snapshots, with the ThetaData quality checks.

    The schema follows :data:`OPTION_FIELDS`: dates ``date32``, report
    timestamps ``timestamp[ms]`` (naive: the vendor's US/Eastern wall clock, declared in
    the footer), sizes ``int32``, exchange and condition codes ``int16``, ``created`` and
    ``last_trade`` strings (null today, kept), every other field ``float64``. All columns
    are kept and NO value is changed. Vendor ``implied_vol``, ``d1`` and ``d2`` carry the
    sentinel 214748.36 (an int32 overflow) on some rows; features must not read vendor
    ``implied_vol``.

    Checks (alarm name: rule). Defaults were chosen from the owner's census of seven
    landed roots (2026-10-12) and the first 24 snapshots of ``options-tested``, so a
    normal root passes with margin and a broken pull does not; each is a ``_PARAMS`` entry
    that ``--params`` overrides. The base class adds ``row_count_mismatch``,
    ``expected_rows_unavailable`` and ``overlapping_symbol_window``.

    - ``duplicate_keys``: rows repeating a (symbol, expiration, strike, right, date) key,
      more than ``max_duplicate_keys`` (0). A (symbol, date) unit is written contiguously;
      one that reappears apart is counted in ``reappeared_units`` and its keys compared
      exactly in a second pass.
    - ``crossed_quotes``: share of rows with bid > ask and ask > 0 above 1e-4.
    - ``locked_quotes``: share with bid == ask > 0 above 1e-3.
    - ``null_quotes``: share of rows with bid AND ask null above 0.10, measured ONLY on or
      after each symbol's first quoted date (the earliest date with bid > 0 in any
      converted snapshot, kept in ``first_quote.json``; the vendor has no quotes before a
      symbol's first quoted date). Landing is newest first, so quoted-era snapshots arrive
      before the pre-quote ones; a symbol with no known first quote counts every row.
      ``pre_quote_rows`` is recorded. In the first 24 snapshots the quoted-era maximum was
      0.022.
    - ``zero_bid``: share with bid == 0 above 0.60.
    - ``iv_error_100``: share with ``iv_error`` == 100 above 0.15.
    - ``sentinel_values``: share of rows where |implied_vol|, |d1| or |d2| >= 1e5 above 0.10
      (the count is always recorded as ``sentinel_rows`` and ``sentinel_share``).
    - ``future_dates``: any row dated on or after ``sealed_from`` (2026-01-01, the sealed
      year; a hard alarm).
    - ``date_coverage``: within a symbol holding at least ``min_coverage_span_weekdays``
      (20) weekdays between its first and last date, the share of those weekdays with no
      row above 0.08 (holidays are about 0.04).
    - ``rows_per_date_jump``: a symbol whose median rows per date differs from its previous
      snapshot's by more than a factor of 10, only when both medians exceed 50 rows. A gross
      liquidity-regime guard: it cannot see a 2x loss of rows (the largest ratio seen so far
      is 6.37, a chain growing after a listing).
    """

    SCHEMA_VERSION = 2
    STATE_FILE = "first_quote.json"
    _PARAMS = (
        ("max_duplicate_keys", 0),
        ("max_crossed_share", 1e-4),
        ("max_locked_share", 1e-3),
        ("max_null_quote_share", 0.10),
        ("max_zero_bid_share", 0.60),
        ("max_iv_error_100_share", 0.15),
        ("sentinel_abs", 1e5),
        ("max_sentinel_share", 0.10),
        ("sealed_from", "2026-01-01"),
        ("max_missing_weekday_share", 0.08),
        ("min_coverage_span_weekdays", 20),
        ("max_rows_per_date_ratio", 10),
        ("min_rows_per_date_for_ratio", 50),
    )
    _INT32 = ("volume", "count", "bid_size", "ask_size", "open_interest")
    _INT16 = ("bid_exchange", "ask_exchange", "bid_condition", "ask_condition")
    _STRINGS = ("symbol", "right", "created", "last_trade")
    _DATES = ("expiration", "date")
    _MILLIS = ("timestamp", "underlying_timestamp")
    _SENTINELS = ("implied_vol", "d1", "d2")
    _CARRY = "median_rows_per_date:"

    def param_problems(self):
        """Return the base problems plus an unparseable ``sealed_from``."""
        problems = super().param_problems()
        if isinstance(self.params["sealed_from"], str):
            try:
                date.fromisoformat(self.params["sealed_from"])
            except ValueError:
                problems.append(f"param 'sealed_from' must be an ISO date, got {self.params['sealed_from']!r}")
        return problems

    def schema(self):
        """Return the ordered Arrow types of ``OPTION_FIELDS``."""
        import pyarrow as pa
        fixed = {**dict.fromkeys(self._INT32, pa.int32()), **dict.fromkeys(self._INT16, pa.int16()),
                 **dict.fromkeys(self._STRINGS, pa.string()), **dict.fromkeys(self._DATES, pa.date32()),
                 **dict.fromkeys(self._MILLIS, pa.timestamp("ms"))}
        return OrderedDict((name, fixed.get(name, pa.float64())) for name in OPTION_FIELDS)

    def key_fields(self):
        """Return the contract key; a row without one refuses the conversion."""
        return OPTION_KEY_FIELDS

    def window_fields(self):
        """Return the group and date fields whose windows must not overlap between files."""
        return ("symbol", "date")

    def timezone_notes(self):
        """Declare how to read each instant."""
        wall = "America/New_York wall clock as the vendor reports it (naive)"
        return {**dict.fromkeys(self._MILLIS, wall), "acquired_at": "UTC"}

    def check_columns(self):
        """Return the columns the checks read back."""
        return ["symbol", "expiration", "strike", "right", "date", "bid", "ask", "iv_error",
                *self._SENTINELS]

    def checks(self, batches, report):
        """Run the ThetaData quality checks over the written file; return alarm names."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc
        p, q, detail = report["thresholds"], report["quality"], report["detail"]
        sealed = pa.scalar(date.fromisoformat(p["sealed_from"]), pa.date32())
        keys = ["symbol", "expiration", "strike", "right", "date"]
        total = dict.fromkeys(("rows", "crossed", "locked", "zero_bid", "iv100", "future", "sentinel"), 0)
        per_unit, unit_dups = {}, {}   # (symbol, date) -> [rows, null quotes, quoted rows]; -> repeated keys

        def hits(mask):
            return int(pc.sum(pc.cast(pc.fill_null(mask, False), pa.int64())).as_py() or 0)

        def absorb(table):
            """Count one run of COMPLETE (symbol, date) units."""
            bid, ask = table["bid"], table["ask"]
            total["rows"] += table.num_rows
            total["crossed"] += hits(pc.and_kleene(pc.greater(bid, ask), pc.greater(ask, 0)))
            total["locked"] += hits(pc.and_kleene(pc.equal(bid, ask), pc.greater(ask, 0)))
            total["zero_bid"] += hits(pc.equal(bid, 0))
            total["iv100"] += hits(pc.equal(table["iv_error"], 100))
            total["future"] += hits(pc.greater_equal(table["date"], sealed))
            odd = None
            for name in self._SENTINELS:
                big = pc.fill_null(pc.greater_equal(pc.abs(table[name]), p["sentinel_abs"]), False)
                odd = big if odd is None else pc.or_(odd, big)
            total["sentinel"] += hits(odd)
            pairs = table.select(keys).group_by(keys, use_threads=False).aggregate([([], "count_all")])
            repeated = pairs.filter(pc.greater(pairs["count_all"], 1))
            for symbol, day, count in zip(repeated["symbol"].to_pylist(), repeated["date"].to_pylist(),
                                          repeated["count_all"].to_pylist()):
                unit_dups[(symbol, day)] = unit_dups.get((symbol, day), 0) + count - 1
            frame = table.select(["symbol", "date"])
            frame = frame.append_column("n", pc.cast(pc.and_kleene(pc.is_null(bid), pc.is_null(ask)), pa.int64()))
            frame = frame.append_column("q", pc.cast(pc.fill_null(pc.greater(bid, 0), False), pa.int64()))
            units = frame.group_by(["symbol", "date"], use_threads=False).aggregate(
                [([], "count_all"), ("n", "sum"), ("q", "sum")])
            for symbol, day, count, null, quoted in zip(
                    units["symbol"].to_pylist(), units["date"].to_pylist(), units["count_all"].to_pylist(),
                    units["n_sum"].to_pylist(), units["q_sum"].to_pylist()):
                seen = per_unit.setdefault((symbol, day), [0, 0, 0, 0])
                seen[0] += count
                seen[1] += null
                seen[2] += quoted
                seen[3] += 1   # runs the unit appeared in

        pending = None
        for batch in batches:
            work = batch if pending is None else pa.concat_tables([pending, batch])
            last = work.slice(work.num_rows - 1, 1)
            same = pc.and_kleene(pc.equal(work["symbol"], last["symbol"][0]),
                                 pc.equal(work["date"], last["date"][0]))
            other = np.flatnonzero(~pc.fill_null(same, False).to_numpy(zero_copy_only=False))
            start = int(other[-1]) + 1 if len(other) else 0  # the last unit may continue in the next row group
            if start:
                absorb(work.slice(0, start))
            pending = work.slice(start)
        if pending is not None and pending.num_rows:
            absorb(pending)

        reappeared = sorted(unit for unit, seen in per_unit.items() if seen[3] > 1)
        if reappeared:   # a unit written apart: its keys are compared across the pieces, exactly
            wanted = set(reappeared)
            pieces = []
            for batch in report["reread"]():
                inside = pc.and_(pc.is_in(batch["symbol"], pa.array(sorted({u[0] for u in wanted}))),
                                 pc.is_in(batch["date"], pa.array(sorted({u[1] for u in wanted}), pa.date32())))
                pieces.append(batch.select(keys).filter(inside))
            joined = pa.concat_tables(pieces)
            pairs = joined.group_by(keys, use_threads=False).aggregate([([], "count_all")])
            exact = {unit: 0 for unit in wanted}
            for symbol, day, count in zip(pairs["symbol"].to_pylist(), pairs["date"].to_pylist(),
                                          pairs["count_all"].to_pylist()):
                if (symbol, day) in wanted:
                    exact[(symbol, day)] += count - 1
            unit_dups.update(exact)
            for unit in wanted - set(exact):
                unit_dups.pop(unit, None)
        duplicates = sum(unit_dups.values())

        state = report["state"]
        eligible = nulls = pre_quote = 0
        for symbol in {unit[0] for unit in per_unit}:
            quoted = [str(day) for (sym, day), seen in per_unit.items() if sym == symbol and seen[2] > 0]
            known = state.get(symbol)
            first = min(quoted + ([known] if known else [])) if (quoted or known) else None
            if first is not None:
                state[symbol] = first
        for (symbol, day), (count, null, _quoted, _runs) in per_unit.items():
            first = state.get(symbol)
            if first is not None and str(day) < first:
                pre_quote += count
            else:
                eligible += count
                nulls += null
        rows = total["rows"]
        share = lambda hit, whole=rows: hit / whole if whole else 0.0  # noqa: E731
        q.update(rows=rows, duplicate_keys=duplicates, reappeared_units=len(reappeared),
                 crossed_share=share(total["crossed"]), locked_share=share(total["locked"]),
                 null_quote_share=share(nulls, eligible), null_quote_eligible_rows=eligible,
                 pre_quote_rows=pre_quote, zero_bid_share=share(total["zero_bid"]),
                 iv_error_100_share=share(total["iv100"]), sentinel_rows=total["sentinel"],
                 sentinel_share=share(total["sentinel"]), future_date_rows=total["future"])
        rules = (
            ("duplicate_keys", duplicates > p["max_duplicate_keys"],
             f"{duplicates} rows repeat a (symbol, expiration, strike, right, date) key"),
            ("crossed_quotes", q["crossed_share"] > p["max_crossed_share"],
             f"crossed share {q['crossed_share']:.2e} > {p['max_crossed_share']}"),
            ("locked_quotes", q["locked_share"] > p["max_locked_share"],
             f"locked share {q['locked_share']:.2e} > {p['max_locked_share']}"),
            ("null_quotes", q["null_quote_share"] > p["max_null_quote_share"],
             f"null bid and ask share {q['null_quote_share']:.3f} of {eligible} quoted-era rows "
             f"> {p['max_null_quote_share']}"),
            ("zero_bid", q["zero_bid_share"] > p["max_zero_bid_share"],
             f"zero bid share {q['zero_bid_share']:.3f} > {p['max_zero_bid_share']}"),
            ("iv_error_100", q["iv_error_100_share"] > p["max_iv_error_100_share"],
             f"iv_error == 100 share {q['iv_error_100_share']:.3f} > {p['max_iv_error_100_share']}"),
            ("sentinel_values", q["sentinel_share"] > p["max_sentinel_share"],
             f"|implied_vol|, |d1| or |d2| >= {p['sentinel_abs']:g} on {q['sentinel_share']:.3f} of rows "
             f"> {p['max_sentinel_share']}"),
            ("future_dates", total["future"] > 0,
             f"{total['future']} rows dated on or after {p['sealed_from']}"),
        )
        return self._fire(detail, rules) + self._per_symbol(per_unit, report)

    @staticmethod
    def _fire(detail, rules):
        fired = []
        for name, tripped, text in rules:
            if tripped:
                detail[name] = text
                fired.append(name)
        return fired

    def _per_symbol(self, per_unit, report):
        """Date coverage and the rows-per-date jump, from the (symbol, date) -> rows table."""
        p, q, detail = report["thresholds"], report["quality"], report["detail"]
        by_symbol = {}
        for (symbol, day), seen in per_unit.items():
            by_symbol.setdefault(symbol, []).append((day, seen[0]))
        worst, worst_symbol, over, jumped, ratio_seen = 0.0, None, [], [], 0.0
        for symbol, days in sorted(by_symbol.items()):
            dates = [d for d, _ in days]
            span = _weekdays_between(min(dates), max(dates))
            if span >= p["min_coverage_span_weekdays"]:
                missing = (span - sum(d.weekday() < 5 for d in dates)) / span
                if missing > p["max_missing_weekday_share"]:
                    over.append(symbol)
                if missing > worst:
                    worst, worst_symbol = missing, symbol
            current = float(median(c for _, c in days))
            before = report["carried"].get(self._CARRY + symbol)
            report["carry"][self._CARRY + symbol] = current
            if before:
                ratio = max(before, current) / max(min(before, current), 1e-9)
                ratio_seen = max(ratio_seen, ratio)
                floor = p["min_rows_per_date_for_ratio"]
                if ratio > p["max_rows_per_date_ratio"] and before > floor and current > floor:
                    jumped.append(symbol)
        q.update(worst_missing_weekday_share=worst, worst_missing_symbol=worst_symbol,
                 coverage_symbols_over=over[:20], symbols=len(by_symbol),
                 max_rows_per_date_ratio_seen=ratio_seen, jumped_symbols=jumped[:20])
        return self._fire(detail, (
            ("date_coverage", bool(over),
             f"{len(over)} symbol(s) miss more than {p['max_missing_weekday_share']} of their "
             f"weekdays (worst {worst_symbol}: {worst:.3f})"),
            ("rows_per_date_jump", bool(jumped),
             f"median rows per date moved more than {p['max_rows_per_date_ratio']}x since the "
             f"previous snapshot for {jumped[:5]}"),
        ))


class ThetaTradeQuoteExport(SnapshotParquetExport):
    """Parquet export of ``option_trade_quote`` snapshots (ADR-0343).

    The schema follows :data:`TRADE_QUOTE_FIELDS`, typed the way
    :class:`ThetaOptionEodExport` types the same vendor fields: dates ``date32``,
    ``trade_timestamp`` and ``quote_timestamp`` ``timestamp[ms]`` (naive: the vendor's
    US/Eastern wall clock, declared in the footer), ``sequence`` ``int64``, sizes
    ``int32``, exchange and condition codes (``ext_condition1``-``4`` too) ``int16``,
    ``symbol`` and ``right`` strings, every other field ``float64``. All columns are kept
    and NO value is changed.

    A row lacking a :data:`TRADE_QUOTE_KEY_FIELDS` value refuses the conversion. No
    per-group date window is recorded: one (root, date) can hold several units (other
    expirations or rights) that a batch boundary puts in different snapshots, so the
    base class's overlap rule would fire on a correct pull. Instead the checks guard
    against the same trades landing twice (a crash between a committed snapshot and the
    connector's saved cursor re-pulls its units into a new snapshot):

    - ``duplicate_keys``: rows repeating a :data:`TRADE_QUOTE_KEY_FIELDS` key within the
      file, more than ``max_duplicate_keys`` (0).
    - ``repeated_unit``: a unit (symbol, expiration, right, date) present in an earlier
      snapshot. Each unit's first snapshot is kept in ``units.json``; the same snapshot
      checked again (a crash before its verify line) is not a repeat. A unit with no rows
      never appears in a snapshot, so an empty unit is never counted.
    """

    STATE_FILE = "units.json"
    _PARAMS = (("max_duplicate_keys", 0),)
    _UNIT_FIELDS = ("symbol", "expiration", "right", "date")
    _SAMPLE = 5

    _INT64 = ("sequence",)
    _INT32 = ("size", "bid_size", "ask_size")
    _INT16 = ("condition", "exchange", "ext_condition1", "ext_condition2", "ext_condition3",
              "ext_condition4", "bid_exchange", "bid_condition", "ask_exchange", "ask_condition")
    _STRINGS = ("symbol", "right")
    _DATES = ("expiration", "date")
    _MILLIS = ("trade_timestamp", "quote_timestamp")

    def schema(self):
        """Return the ordered Arrow types of ``TRADE_QUOTE_FIELDS``."""
        import pyarrow as pa
        fixed = {**dict.fromkeys(self._INT64, pa.int64()), **dict.fromkeys(self._INT32, pa.int32()),
                 **dict.fromkeys(self._INT16, pa.int16()), **dict.fromkeys(self._STRINGS, pa.string()),
                 **dict.fromkeys(self._DATES, pa.date32()),
                 **dict.fromkeys(self._MILLIS, pa.timestamp("ms"))}
        return OrderedDict((name, fixed.get(name, pa.float64())) for name in TRADE_QUOTE_FIELDS)

    def key_fields(self):
        """Return the fields every trade row must carry; a row without one refuses."""
        return TRADE_QUOTE_KEY_FIELDS

    def timezone_notes(self):
        """Declare how to read each instant."""
        wall = "America/New_York wall clock as the vendor reports it (naive)"
        return {**dict.fromkeys(self._MILLIS, wall), "acquired_at": "UTC"}

    def check_columns(self):
        """Return the columns the checks read back: the row key."""
        return list(TRADE_QUOTE_KEY_FIELDS)

    def checks(self, batches, report):
        """Alarm on repeated row keys in the file and on units seen in an earlier snapshot.

        Parameters
        ----------
        batches : iterable of pyarrow.Table
            The written file's key columns, one table per row group.
        report : dict
            The base class's report (see :meth:`SnapshotParquetExport.checks`).

        Returns
        -------
        list of str
            The alarm names that fired.
        """
        import pyarrow as pa
        import pyarrow.compute as pc
        p, q, detail, state = report["thresholds"], report["quality"], report["detail"], report["state"]
        tables = list(batches)
        table = pa.concat_tables(tables) if tables else None
        duplicates, units = 0, []
        if table is not None and table.num_rows:
            keys = list(TRADE_QUOTE_KEY_FIELDS)
            pairs = table.group_by(keys, use_threads=False).aggregate([([], "count_all")])
            duplicates = int(pc.sum(pc.subtract(pairs["count_all"], 1)).as_py() or 0)
            found = table.select(list(self._UNIT_FIELDS)).group_by(
                list(self._UNIT_FIELDS), use_threads=False).aggregate([])
            units = sorted({"|".join(str(found[name][i].as_py()) for name in self._UNIT_FIELDS)
                            for i in range(found.num_rows)})
        acq_id = report["acq_id"]
        repeated = [unit for unit in units if state.get(unit, acq_id) != acq_id]
        for unit in units:
            state.setdefault(unit, acq_id)
        q.update(duplicate_keys=duplicates, units=len(units), repeated_units=len(repeated))
        fired = []
        if duplicates > p["max_duplicate_keys"]:
            detail["duplicate_keys"] = (f"{duplicates} rows repeat a "
                                        f"{TRADE_QUOTE_KEY_FIELDS} key")
            fired.append("duplicate_keys")
        if repeated:
            detail["repeated_unit"] = (
                f"{len(repeated)} unit(s) already landed in an earlier snapshot, e.g. "
                + "; ".join(f"{unit} in {state[unit]}" for unit in repeated[:self._SAMPLE]))
            fired.append("repeated_unit")
        return fired
