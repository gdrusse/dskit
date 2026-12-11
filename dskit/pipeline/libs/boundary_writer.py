"""The Python writers of a declared update chain's boundary tables (ADR-0334 D3, addendum 1 item 5).

A chain run reads four kinds of declared table, one Arrow IPC file plus manifest per window: the
forecasts, the settlements, the session calendar and the book tables. This module writes them for
one window under a required ``read_bound``, from a :class:`BoundarySource`, the hook a project
subclasses for its own data. ``ChainBoundary.write_quarter`` calls the source's four methods and
never asks which source it holds.

The bound is pushed into every read and re-checked. Every session, d* included, is dated by one
:class:`SessionCalendar`, read under the bound, and nothing else:

* d* session = settlement session + the availability lag; its date comes from the bounded calendar.
* settlement dated under the bound, d* undated there: not written, counted ``deferred_past_bound``.
* settlement date at or past the bound: a source never returns one; if one arrives, the window refuses.
* d* dated under the bound but past the window: written with the next window, counted here as
  ``carried_forward``.

Rows from a source name their cell by its roster label (``chain.cells``) and their sessions by date;
:class:`ChainBoundary` turns both into the roster positions and session indices the files carry.
pyarrow is imported only by the writers (:mod:`dskit.pipeline.libs.parquet`).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from dskit.pipeline.formulation import load_declaration
from dskit.pipeline.libs.parquet import ArrowBoundaryFile
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL

__all__ = ["AuthorisedReaderSource", "AvailabilityRule", "BookFile", "BoundaryFrames", "BoundarySource",
           "BoundaryTableFile", "BoundaryWindow", "ChainBoundary", "MixtureForecastFile", "PERIOD_LABELS",
           "RealDataAuthorisation", "SEAL", "SessionCalendar", "SessionFile", "SettlementFile", "SyntheticSource",
           "WindowBatch", "iso_day", "sealed_day"]

#: The seal every manifest carries: DEVELOPMENT_SEAL, by import; this module restates none.
SEAL = DEVELOPMENT_SEAL
_QUARTER_NAME = re.compile(r"^([0-9]{4})Q([1-4])$")


def iso_day(value, where="date"):
    """Return ``value`` as a canonical ``YYYY-MM-DD`` string (a ``datetime.date`` or such a string)."""
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        return value.isoformat()
    try:
        if isinstance(value, str) and datetime.date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f"{where} must be a YYYY-MM-DD date, got {value!r}")


def sealed_day(value, where="date"):
    """Return ``value`` as :func:`iso_day` does; a day past the development seal refuses (the seal day passes)."""
    day = iso_day(value, where)
    if day > SEAL:
        raise ValueError(f"{where} {day} is past the development seal {SEAL}")
    return day


@dataclass(frozen=True)
class BoundaryWindow:
    """One window a boundary file covers: dates in ``[start, end_before)``."""

    name: str
    start: str
    end_before: str

    def __post_init__(self):
        """Refuse a malformed or empty window."""
        iso_day(self.start, f"window {self.name}: start")
        iso_day(self.end_before, f"window {self.name}: end_before")
        if self.start >= self.end_before:
            raise ValueError(f"window {self.name}: start {self.start} is not before end_before {self.end_before}")

    @property
    def last_day(self):
        """The window's last calendar day."""
        return (datetime.date.fromisoformat(self.end_before) - datetime.timedelta(days=1)).isoformat()

    def holds(self, day):
        """Say whether ``day`` lies in the window."""
        return self.start <= day < self.end_before

    @staticmethod
    def quarter_bounds(year, number):
        """Return ``(start, after)`` of calendar quarter ``number`` (1 to 4) of ``year``: the one owner."""
        if type(year) is not int or number not in (1, 2, 3, 4):
            raise ValueError(f"no calendar quarter {year!r}Q{number!r}")
        month = 3 * number - 2
        after = f"{year + 1}-01-01" if number == 4 else f"{year}-{month + 3:02d}-01"
        return f"{year}-{month:02d}-01", after

    @staticmethod
    def quarter_name(day):
        """Return the ``YYYYQn`` name of the calendar quarter holding ``day``."""
        day = iso_day(day)
        return f"{day[:4]}Q{(int(day[5:7]) - 1) // 3 + 1}"

    @classmethod
    def calendar_quarter(cls, name):
        """Return the window of a ``YYYYQn`` calendar quarter; any other name refuses."""
        found = _QUARTER_NAME.match(name) if isinstance(name, str) else None
        if not found:
            raise ValueError(f"{name!r} is not a calendar quarter name YYYYQn")
        return cls(name, *cls.quarter_bounds(int(found.group(1)), int(found.group(2))))


#: The label of each clock period a sessions table may flag: a session starts a period when its
#: label differs from the previous session's (the calendar's first session starts every period).
PERIOD_LABELS = {"quarter": BoundaryWindow.quarter_name}


class SessionCalendar:
    """The bounded session calendar: the only object that dates a session.

    ``dates`` are the session dates in order; a session index is the 1-based position. It holds no
    date at or past ``read_bound``, so no method can return a later date.
    """

    def __init__(self, dates, read_bound):
        self.read_bound = iso_day(read_bound, "read_bound")
        days = [iso_day(d, "a session date") for d in dates]
        late = [d for d in days if d >= self.read_bound]
        if late:
            raise ValueError(f"the calendar holds {late[0]}, at or past read_bound {self.read_bound}")
        for before, after in zip(days, days[1:]):
            if after <= before:
                raise ValueError(f"session dates must increase: {after} follows {before}")
        self.dates = tuple(days)
        self._index = {d: i + 1 for i, d in enumerate(days)}

    @property
    def last_session(self):
        """The last session dated under the bound (0 for an empty calendar)."""
        return len(self.dates)

    def date_of(self, session):
        """Return the date of ``session``, or None when the bounded calendar does not date it."""
        return self.dates[session - 1] if 1 <= session <= len(self.dates) else None

    def session_of(self, day):
        """Return the session index of ``day``; a date that is not a session refuses."""
        if day not in self._index:
            raise ValueError(f"{day} is not a session of the bounded calendar")
        return self._index[day]

    def sessions_in(self, window):
        """Return ``[(session, date)]`` of the sessions inside ``window``, in order."""
        return [(i + 1, d) for i, d in enumerate(self.dates) if window.holds(d)]


@dataclass(frozen=True)
class AvailabilityRule:
    """When a settled outcome becomes usable: ``lag_sessions`` after its settlement session."""

    lag_sessions: int

    def __post_init__(self):
        """Refuse a lag that is not a whole number >= 0."""
        if type(self.lag_sessions) is not int or self.lag_sessions < 0:
            raise ValueError(f"lag_sessions must be a whole number >= 0, got {self.lag_sessions!r}")

    def known_at(self, settlement_session):
        """Return the session d* from which an outcome settled at ``settlement_session`` is usable."""
        return settlement_session + self.lag_sessions

    def settled_at(self, known_session):
        """Return the settlement session whose d* is ``known_session``."""
        return known_session - self.lag_sessions


@dataclass(frozen=True)
class RealDataAuthorisation:
    """The owner's written authorisation to read real data for named windows under one bound."""

    granted_by: str
    granted_on: str
    reference: str
    quarters: tuple
    read_bound: str

    FIELDS = ("granted_by", "granted_on", "reference", "quarters", "read_bound")

    @classmethod
    def from_config(cls, value):
        """Return None for a null, else the authorisation; a partial or malformed object refuses."""
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) - set(cls.FIELDS):
            raise ValueError(f"real_data_authorisation must be null or an object of exactly {list(cls.FIELDS)}")
        missing = [k for k in cls.FIELDS if value.get(k) in (None, "", [])]
        if missing:
            raise ValueError(f"real_data_authorisation is missing {missing}: only the owner fills it, whole")
        quarters = value["quarters"]
        if not isinstance(quarters, list) or not all(isinstance(q, str) and q for q in quarters):
            raise ValueError("real_data_authorisation.quarters must be a list of window names")
        if not all(isinstance(value[k], str) for k in ("granted_by", "reference")):
            raise ValueError("real_data_authorisation.granted_by and reference must be text")
        return cls(value["granted_by"], iso_day(value["granted_on"], "granted_on"), value["reference"],
                   tuple(quarters), iso_day(value["read_bound"], "real_data_authorisation.read_bound"))

    def problems(self, window_name, read_bound):
        """Return why this authorisation does not cover ``window_name`` under ``read_bound`` ([] when it does).

        ``window_name`` None asks only whether the run's bound is covered.
        """
        out = []
        if read_bound != self.read_bound:
            out.append(f"the authorisation is for read_bound {self.read_bound}, not {read_bound}")
        if window_name is not None and window_name not in self.quarters:
            out.append(f"the authorisation does not list {window_name} (it lists {list(self.quarters)})")
        return out


@dataclass(frozen=True)
class BoundaryFrames:
    """What a source returns for one window: rows as dicts, cells by roster label, sessions by date.

    ``forecasts`` rows carry ``origin_date`` and ``cell`` and the forecast table's other fields
    (the forecast file's own hook reads the parameters); ``settlements`` rows carry ``origin_date``,
    ``cell``, ``outcome`` and ``settle_date``; ``books`` maps a book table id to its rows, each with
    the table's bounded date field.
    """

    forecasts: tuple = ()
    settlements: tuple = ()
    books: dict = field(default_factory=dict)


class BoundarySource(ABC):
    """The hook a project subclasses: which windows it serves and what it reads for one."""

    @abstractmethod
    def window(self, name):
        """Return the :class:`BoundaryWindow` called ``name``; refuse a name this source does not serve."""

    @abstractmethod
    def calendar(self, read_bound):
        """Return the :class:`SessionCalendar` of every session dated before ``read_bound``.

        It always starts at the source's one first session, so a session index means the same thing
        in every window.
        """

    @abstractmethod
    def frames(self, window, read_bound, settled_from):
        """Return the :class:`BoundaryFrames` of ``window``, bounded where they are read.

        Forecasts and book rows have origin or session date in the window and before
        ``read_bound``; settlements are of forecasts the source serves, with settlement date in
        ``[settled_from, min(window.end_before, read_bound))``.
        """

    @abstractmethod
    def authorisation_problems(self, authorisation, window, read_bound):
        """Return why this source may not read ``window`` (None: the run as a whole) under ``read_bound``."""


class SyntheticSource(BoundarySource):
    """Synthetic frames passed in, served for the calendar quarters named in ``names``.

    ``sessions`` are all session dates; ``forecasts``, ``settlements`` and ``books`` are rows in the
    :class:`BoundaryFrames` layout; ``book_dates`` names each book table's date field. ``calendar``
    and ``frames`` filter by the bounds they are given. No authorisation is needed.
    """

    def __init__(self, sessions, forecasts, settlements, books=None, book_dates=None, names=()):
        self.sessions = tuple(iso_day(d, "a session date") for d in sessions)
        self.forecasts, self.settlements = tuple(forecasts), tuple(settlements)
        self.books = {table: tuple(rows) for table, rows in (books or {}).items()}
        self.book_dates = dict(book_dates or {})
        if set(self.books) - set(self.book_dates):
            raise ValueError(f"book_dates must name the date field of {sorted(set(self.books) - set(self.book_dates))}")
        self.names = tuple(names)

    def window(self, name):
        """Return the calendar quarter ``name`` when this source serves it."""
        if name not in self.names:
            raise ValueError(f"this synthetic source does not serve {name!r} (it serves {list(self.names)})")
        return BoundaryWindow.calendar_quarter(name)

    def calendar(self, read_bound):
        """Return the sessions dated before ``read_bound``."""
        return SessionCalendar([d for d in self.sessions if d < read_bound], read_bound)

    def frames(self, window, read_bound, settled_from):
        """Return the held rows inside the bounds given."""
        end = min(window.end_before, read_bound)
        served = {(row["origin_date"], row["cell"]) for row in self.forecasts}
        return BoundaryFrames(
            forecasts=tuple(dict(r) for r in self.forecasts if window.start <= r["origin_date"] < end),
            settlements=tuple(dict(r) for r in self.settlements if settled_from <= r["settle_date"] < end
                              and (r["origin_date"], r["cell"]) in served),
            books={table: tuple(dict(r) for r in rows if window.start <= r[self.book_dates[table]] < end)
                   for table, rows in self.books.items()})

    def authorisation_problems(self, authorisation, window, read_bound):
        """Return no problem: synthetic frames need no authorisation."""
        return []


class AuthorisedReaderSource(BoundarySource):
    """A source over real files: every read goes through ``reader`` and needs the owner's authorisation.

    ``reader(path, columns, bounds)`` has the signature of ``DateBoundedParquet`` (production) and
    returns an object whose ``read()`` gives a table with ``to_pylist()``. ``calendar_start`` is the
    source's one first session date (``boundary.calendar_start``). A subclass names its calendar
    file and column (:meth:`calendar_read`) and the column-name prefixes it must never read
    (``FORBIDDEN_PREFIXES``).
    """

    FORBIDDEN_PREFIXES = ()

    def __init__(self, reader, calendar_start):
        self.reader, self.calendar_start = reader, iso_day(calendar_start, "calendar_start")

    @abstractmethod
    def calendar_read(self):
        """Return ``(path, date column)`` of the file whose trade dates are the session calendar."""

    def read(self, path, columns, bounds):
        """Return the rows of one bounded read as dicts; a forbidden column refuses before the read."""
        forbidden = [c for c in columns if c.startswith(tuple(self.FORBIDDEN_PREFIXES))]
        if forbidden:
            raise ValueError(f"the read of {path} names forbidden columns {forbidden}")
        return self.reader(path, list(columns), bounds).read().to_pylist()

    def calendar(self, read_bound):
        """Read the trade-date column only, from ``calendar_start`` to ``read_bound``."""
        path, column = self.calendar_read()
        rows = self.read(path, [column], {column: {"start": self.calendar_start, "end_before": read_bound}})
        return SessionCalendar(sorted({iso_day(r[column], column) for r in rows}), read_bound)

    def authorisation_problems(self, authorisation, window, read_bound):
        """Refuse a null authorisation, or one that does not cover the window and bound."""
        if authorisation is None:
            return ["owner authorisation missing: boundary.real_data_authorisation is null, and only the owner fills it"]
        return authorisation.problems(None if window is None else window.name, read_bound)


@dataclass(frozen=True)
class WindowBatch:
    """One window's checked rows, ready for the table files: cells are roster positions, sessions indices."""

    window: BoundaryWindow
    calendar: SessionCalendar
    forecasts: tuple
    settlements: tuple
    books: dict
    deferred_past_bound: int
    carried_forward: int


class BoundaryTableFile(ABC):
    """One declared table a :class:`ChainBoundary` writes per window; a subclass says which rows."""

    def __init__(self, spec, read_bound, cells):
        self.spec = spec
        self.file = ArrowBoundaryFile(spec, read_bound, cells)

    @property
    def table_id(self):
        """The declared table id."""
        return self.spec["id"]

    @property
    def read_bound(self):
        """The bound this file is written under."""
        return self.file.read_bound

    @abstractmethod
    def window_rows(self, batch):
        """Return ``(rows, metadata)`` of this table for one :class:`WindowBatch`."""

    def columns(self, rows):
        """Return ``{declared field: values}`` of ``rows``; a row missing a declared field refuses."""
        out = {}
        for name in self.file.fields:
            absent = [i for i, row in enumerate(rows) if name not in row]
            if absent:
                raise ValueError(f"{self.table_id}: row {absent[0]} has no {name!r}")
            out[name] = [row[name] for row in rows]
        return out

    def prepare(self, rows, metadata=None):
        """Check rows and return the prepared table, writing nothing."""
        return self.file.prepare(self.columns(rows), metadata)

    def write(self, path, rows, metadata=None):
        """Check and write rows and their manifest at ``path``; return the manifest."""
        return self.file.commit(self.prepare(rows, metadata), path)


class MixtureForecastFile(BoundaryTableFile):
    """The forecasts table: one row per origin and cell, a Gaussian mixture or a declared reason for none.

    The reason is chosen by the declared values' dispositions: ``dropped`` when the planned
    settlement (``settle_date``) is on or after the seal, ``held`` when :meth:`parameters` gives
    none, ``issued`` otherwise. The manifest counts ``planned_past_bound``: rows whose planned
    settlement is on or after the read bound (written and admitted; ADR-0334 addendum 1).
    """

    PARAMETERS = ("weights", "centres", "widths")
    REASON = "reason"

    def __init__(self, spec, read_bound, cells):
        super().__init__(spec, read_bound, cells)
        values = self.file.fields[self.REASON]["values"]
        self.reasons = {entry["disposition"]: entry["id"] for entry in values}

    @abstractmethod
    def parameters(self, row):
        """Return ``(weights, centres, widths)`` of a source row, or None when it has no inputs."""

    def metadata(self):
        """Return manifest entries of this file beyond the counts (hashes of what made it)."""
        return {}

    def rows(self, rows):
        """Return ``(table rows, planned_past_bound)`` of source rows that already carry ``origin``."""
        out, planned = [], 0
        for row in rows:
            planned += row["settle_date"] >= self.read_bound
            if row["settle_date"] >= SEAL:
                reason, parts = self.reasons["dropped"], None
            else:
                parts = self.parameters(row)
                reason = self.reasons["held" if parts is None else "issued"]
            kept = {k: v for k, v in row.items() if k in self.file.fields}
            out.append({**kept, self.REASON: reason,
                        **dict(zip(self.PARAMETERS, [list(p) for p in parts] if parts else ([], [], [])))})
        return out, planned

    def write(self, path, rows, metadata=None):
        """Write source rows (with ``origin``) as the forecasts table; the manifest has ``planned_past_bound``."""
        table, planned = self.rows(rows)
        return super().write(path, table, {**self.metadata(), "planned_past_bound": planned, **(metadata or {})})

    def window_rows(self, batch):
        """Return the window's forecast rows and ``planned_past_bound``."""
        table, planned = self.rows(batch.forecasts)
        return table, {**self.metadata(), "planned_past_bound": planned}


class SettlementFile(BoundaryTableFile):
    """The settlements table: rows that already carry ``known_session`` and ``known_date``, and the two counts."""

    def write(self, path, rows, deferred_past_bound, carried_forward):
        """Write settlement rows; a row without a ``known_date`` refuses and nothing is written."""
        return super().write(path, self.checked(rows), self.counts(deferred_past_bound, carried_forward))

    @staticmethod
    def checked(rows):
        """Return the rows; refuse one whose ``known_date`` is absent or None."""
        missing = [i for i, row in enumerate(rows) if row.get("known_date") is None]
        if missing:
            raise ValueError(f"settlement row {missing[0]} has no known_date: an undated d* is deferred, never written")
        return list(rows)

    @staticmethod
    def counts(deferred_past_bound, carried_forward):
        """Return the manifest's two counts."""
        return {"deferred_past_bound": deferred_past_bound, "carried_forward": carried_forward}

    def window_rows(self, batch):
        """Return the filed settlements and the two counts."""
        return self.checked(batch.settlements), self.counts(batch.deferred_past_bound, batch.carried_forward)


class SessionFile(BoundaryTableFile):
    """The sessions table: the window's sessions at their positions in the bounded calendar.

    Every bool field is a clock period named in :data:`PERIOD_LABELS`; it is true at a session that
    starts the period.
    """

    def __init__(self, spec, read_bound, cells):
        super().__init__(spec, read_bound, cells)
        self.periods = [f["id"] for f in spec["fields"] if f["type"] == "bool"]
        unknown = [p for p in self.periods if p not in PERIOD_LABELS]
        if unknown:
            raise ValueError(f"{self.table_id}: no period label for {unknown} (known: {sorted(PERIOD_LABELS)})")
        dates = [f["id"] for f in spec["fields"] if f["type"] == "date"]
        if len(dates) != 1:
            raise ValueError(f"{self.table_id}: a sessions table has one date field, found {dates}")
        self.date_field = dates[0]

    def window_rows(self, batch):
        """Return the window's sessions with their period flags."""
        calendar, rows = batch.calendar, []
        for session, day in calendar.sessions_in(batch.window):
            before = calendar.date_of(session - 1)
            flags = {p: before is None or PERIOD_LABELS[p](day) != PERIOD_LABELS[p](before) for p in self.periods}
            rows.append({"session": session, self.date_field: day, **flags})
        return rows, {}


class BookFile(BoundaryTableFile):
    """A book table: the rows the source returned for the window, with session index and cell position."""

    def __init__(self, spec, read_bound, cells):
        super().__init__(spec, read_bound, cells)
        if len(spec["bounded_date_fields"]) != 1:
            raise ValueError(f"{self.table_id}: a book table has one bounded date field")
        self.date_field = spec["bounded_date_fields"][0]

    def window_rows(self, batch):
        """Return the window's rows of this book table."""
        return list(batch.books.get(self.table_id, ())), {}


class ChainBoundary:
    """Write one window's four boundary tables from a :class:`BoundarySource` under ``read_bound``.

    ``files`` maps the roles ``forecasts``, ``settlements`` and ``sessions`` to one table file each
    and ``books`` to a list; each was built with this ``read_bound`` and roster ``cells``.
    """

    ROLES = ("forecasts", "settlements", "sessions", "books")

    def __init__(self, source, files, availability, read_bound, authorisation, cells):
        self.read_bound = iso_day(read_bound, "read_bound")
        if set(files) != set(self.ROLES):
            raise ValueError(f"files must map exactly {list(self.ROLES)}")
        self.files = {**files, "books": list(files["books"])}
        every = [files["forecasts"], files["settlements"], files["sessions"], *self.files["books"]]
        other = sorted({f.read_bound for f in every} - {self.read_bound})
        if other:
            raise ValueError(f"a table file was built under read_bound {other[0]}, not {self.read_bound}")
        self.source, self.availability, self.authorisation = source, availability, authorisation
        self.cells = list(cells)

    @classmethod
    def from_run_config(cls, path, source, forecast_file, book_files):
        """Build from a chain run config: its bound, lag, authorisation, roster, tables and pinned declaration.

        ``forecast_file(spec, read_bound, cells)`` builds the forecasts file; ``book_files`` maps each
        book table id of ``chain.tables.books`` to such a builder. A null ``read_bound``,
        ``availability_lag`` or roster refuses, as does a declaration whose sha256 differs, and the
        source's authorisation problems for the run as a whole.
        """
        path = Path(path)
        config = json.loads(path.read_text(encoding="utf-8"))
        boundary, chain = config["boundary"], config["chain"]
        for key in ("read_bound", "availability_lag"):
            if boundary.get(key) is None:
                raise ValueError(f"boundary.{key} is null: the run config does not set it")
        if chain.get("cells") is None:
            raise ValueError("chain.cells is null: the run config names no roster")
        read_bound = iso_day(boundary["read_bound"], "boundary.read_bound")
        authorisation = RealDataAuthorisation.from_config(boundary.get("real_data_authorisation"))
        problems = source.authorisation_problems(authorisation, None, read_bound)
        if problems:
            raise ValueError("; ".join(problems))
        reference = config["declaration"]
        target = path.parent / reference["path"]
        if hashlib.sha256(target.read_bytes()).hexdigest() != reference["sha256"]:
            raise ValueError(f"the declaration {target} is not the one the run config pins")
        specs = {entry["id"]: entry for entry in load_declaration(target).boundary}
        tables, cells = chain["tables"], chain["cells"]
        missing = sorted(set(tables["books"]) - set(book_files))
        if missing:
            raise ValueError(f"no book file for {missing}")
        files = {"forecasts": forecast_file(specs[tables["forecasts"]], read_bound, cells),
                 "settlements": SettlementFile(specs[tables["settlements"]], read_bound, cells),
                 "sessions": SessionFile(specs[tables["sessions"]], read_bound, cells),
                 "books": [book_files[t](specs[t], read_bound, cells) for t in tables["books"]]}
        return cls(source, files, AvailabilityRule(boundary["availability_lag"]), read_bound, authorisation, cells)

    def known_date(self, calendar, known_session):
        """Return the date of session d* on the bounded calendar, or None: the one way d* is dated."""
        return calendar.date_of(known_session)

    def _cell(self, label, what):
        if label not in self.cells:
            raise ValueError(f"{what} names cell {label!r}, not in the roster {self.cells}")
        return self.cells.index(label) + 1

    def _check_frames(self, frames, window, settled_from):
        """Refuse the window on a bounded date at or past the bound, or a row outside its window."""
        end = window.end_before
        checks = [("forecasts", r, "origin_date", window.start) for r in frames.forecasts]
        checks += [("settlements", r, "settle_date", settled_from) for r in frames.settlements]
        for book in self.files["books"]:
            checks += [(book.table_id, r, book.date_field, window.start) for r in frames.books.get(book.table_id, ())]
        unknown = sorted(set(frames.books) - {b.table_id for b in self.files["books"]})
        if unknown:
            raise ValueError(f"the source returned rows of undeclared book tables {unknown}")
        for table, row, name, start in checks:
            day = iso_day(row.get(name), f"{table}.{name}")
            if day >= self.read_bound:
                raise ValueError(f"{window.name}: a bounded date at or past read_bound {self.read_bound}: "
                                 f"{table}.{name} {day}")
            if not start <= day < end:
                raise ValueError(f"{window.name}: {table}.{name} {day} lies outside [{start}, {end})")

    def _batch(self, window, calendar, frames, settled_from):
        """Return the window's batch: cells and sessions numbered, every d* dated, each settlement filed (step 6)."""
        self._check_frames(frames, window, settled_from)
        forecasts = tuple({**r, "cell": self._cell(r["cell"], "a forecast"),
                           "origin": calendar.session_of(r["origin_date"])} for r in frames.forecasts)
        settlements, deferred, carried = [], 0, 0
        for r in frames.settlements:
            settle = calendar.session_of(r["settle_date"])
            known = self.availability.known_at(settle)
            day = self.known_date(calendar, known)
            if day is None:
                deferred += 1
            elif day >= window.end_before:
                carried += 1
            elif day >= window.start:
                settlements.append({"origin": calendar.session_of(r["origin_date"]),
                                    "cell": self._cell(r["cell"], "a settlement"), "outcome": r["outcome"],
                                    "settle_session": settle, "settle_date": r["settle_date"],
                                    "known_session": known, "known_date": day})
        books = {}
        for book in self.files["books"]:
            books[book.table_id] = tuple(
                {**r, "session": calendar.session_of(r[book.date_field]),
                 **({"cell": self._cell(r["cell"], book.table_id)} if "cell" in r else {})}
                for r in frames.books.get(book.table_id, ()))
        return WindowBatch(window, calendar, forecasts, tuple(settlements), books, deferred, carried)

    def write_quarter(self, name, root):
        """Write the window ``name`` under ``root``; return what was written and the counts.

        Refuses, writing nothing, a window whose last day is on or after the bound, a source the
        authorisation does not cover, and any bounded date at or past the bound in the frames.
        A table with no row for the window is not written and is listed under ``empty``.
        """
        window = self.source.window(name)
        if window.last_day >= self.read_bound:
            raise ValueError(f"{name}: its last day {window.last_day} is on or after read_bound {self.read_bound}")
        problems = self.source.authorisation_problems(self.authorisation, window, self.read_bound)
        if problems:
            raise ValueError(f"{name}: " + "; ".join(problems))
        calendar = self.source.calendar(self.read_bound)
        if not isinstance(calendar, SessionCalendar) or calendar.read_bound != self.read_bound:
            raise ValueError(f"{name}: the source's calendar is not a SessionCalendar under {self.read_bound}")
        inside = calendar.sessions_in(window)
        before = calendar.date_of(self.availability.settled_at(inside[0][0])) if inside else None
        settled_from = window.start if before is None else before
        frames = self.source.frames(window, self.read_bound, settled_from)
        batch = self._batch(window, calendar, frames, settled_from)
        every = [self.files["forecasts"], self.files["settlements"], self.files["sessions"], *self.files["books"]]
        prepared, empty = [], []
        for table in every:
            rows, metadata = table.window_rows(batch)
            if rows:
                prepared.append((table, table.prepare(rows, metadata)))
            else:
                empty.append(table.table_id)
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        written = {}
        try:
            for table, ready in prepared:
                target = root / f"{table.table_id}-{name}.arrow"
                written[table.table_id] = (target, table.file.commit(ready, str(target)))
        except BaseException:
            for target, _ in written.values():
                for stale in (target, target.with_suffix(".json")):
                    if stale.exists():
                        os.unlink(stale)
            raise
        return {"window": name, "settled_from": settled_from, "empty": empty,
                "manifests": {t: str(target.with_suffix(".json")) for t, (target, _) in written.items()},
                "deferred_past_bound": batch.deferred_past_bound, "carried_forward": batch.carried_forward}
