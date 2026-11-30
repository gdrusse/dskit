"""The index_options chain's boundary writers: thin subclasses of dskit's generic ones (ADR-0334 addendum 1, item 5).

The window, calendar, d* rule, settlement and session files, authorisation and ``ChainBoundary``
live in :mod:`dskit.pipeline.libs.boundary_writer`. This module adds only what is the child's:

* :class:`ForecastParameterFile`: the forecasts table from the recipe's joint mixture. The file
  carries a Gaussian mixture, so a recipe whose seed average has no mixture form refuses when the
  file is built, before any frame is read.
* :class:`QuoteFile`: the option book's quotes table.
* :class:`PipelineSource`: the quarterly retrains (2019Q4 on), and :class:`FoldForecastSource`: the
  pinned recipe's two-fold 2019 fits (ADR-0332 stage S), each a :class:`BoundarySource` over the same
  panel reads (one private base). Every read goes through the injected reader (``DateBoundedParquet``
  in production) with the bound in the call and an explicit column list that holds no score column.
  Both are wired and tested on stand-in readers only: each needs the owner's
  ``boundary.real_data_authorisation``, null in every committed config, and is never run here.
"""

import datetime
import json
import math
from abc import abstractmethod
from pathlib import Path

from dskit.pipeline.kinds_split import PinnedFoldTable
from dskit.pipeline.libs.boundary_writer import (AuthorisedReaderSource, BookFile, BoundaryFrames, BoundaryWindow,
                                                 MixtureForecastFile, iso_day)
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL

from .quarterly_forecasts import KEYS, MIXTURE_COLUMNS, Quarter, SeedAverage

__all__ = ["FoldForecastSource", "ForecastParameterFile", "PipelineSource", "QuoteFile", "SEAL"]

#: The manifest seal: DEVELOPMENT_SEAL, by import.
SEAL = DEVELOPMENT_SEAL


class ForecastParameterFile(MixtureForecastFile):
    """The forecasts table of one recipe's refit: a source row's joint mixture, through the seed average.

    A source row carries ``mixture`` = ``(weights, means, scales)`` of the joint fit, or None when an
    input was missing. The manifest names the recipe's identity and the fit's sha256.
    """

    def __init__(self, spec, read_bound, cells, recipe, fit_sha256):
        self.average = SeedAverage(recipe.average, len(recipe.seeds), None)
        self.average.require_mixture()
        super().__init__(spec, read_bound, cells)
        self.recipe, self.fit_sha256 = recipe, fit_sha256

    def parameters(self, row):
        """Return the joint mixture through the seed average, or None for a row without inputs."""
        mixture = row.get("mixture")
        return None if mixture is None else self.average.mixture(*mixture)

    def metadata(self):
        """Return the recipe identity and the fit hash."""
        return {"recipe": self.recipe.identity, "fit_sha256": self.fit_sha256}


class QuoteFile(BookFile):
    """The quotes table of the option book: a quote with bid above ask or a negative size refuses."""

    def window_rows(self, batch):
        """Return the window's quotes; refuse a crossed quote or a negative size."""
        rows, metadata = super().window_rows(batch)
        bad = [r for r in rows if r["bid"] > r["ask"] or r["bid_size"] < 0 or r["ask_size"] < 0]
        if bad:
            raise ValueError(f"{self.table_id}: a quote with bid above ask or a negative size: {bad[0]}")
        return rows, metadata


class _PanelSource(AuthorisedReaderSource):
    """What the two real sources share: the panel's keys, cells, forecast context and settled outcomes.

    Reads, each through ``reader`` with its bound:

    * calendar: the panel's trade-date column only, ``quote_date`` in ``[calendar_start, read_bound)``
      (:meth:`AuthorisedReaderSource.calendar`);
    * forecasts: the panel's keys and context, ``quote_date`` in ``[window.start, min(window.end_before,
      read_bound))``, and the per-row mixtures of :meth:`mixtures` under the same bound;
    * settlements: ``settlement_date`` in ``[settled_from, min(window.end_before, read_bound))`` and
      ``quote_date`` from :meth:`served_from`, so only forecasts this source serves settle.

    A cell is ``symbol:k``, ``k`` the 1-based rank of the expiry among the symbol's panel expiries at
    the origin (A0006); rows of cells outside ``cells`` are left out. The outcome is the expiry price
    ``spot * exp(terminal_return)``, the inverse of the scorer's log return. ``mixture_width`` is the
    joint fit's component count; ``sessions_column`` the panel column of sessions to expiry. Book rows
    are not read: no ADR names a quote file yet.
    """

    FORBIDDEN_PREFIXES = ("model_", "score")

    def __init__(self, reader, calendar_start, cells, mixture_width, sessions_column):
        super().__init__(reader, calendar_start)
        self.cells = list(cells)
        self.mixture_width, self.sessions_column = mixture_width, sessions_column

    @abstractmethod
    def panel(self):
        """Return the path of the panel whose rows are the forecasts' keys, context and outcomes."""

    @abstractmethod
    def mixtures(self, window, bounds):
        """Return ``{key: (weights, means, scales)}`` of the window's forecasts, read under ``bounds``."""

    @abstractmethod
    def served_from(self):
        """Return the first origin date this source serves."""

    def settlement_fields(self, origin_date):
        """Return fields a settlement row carries beyond the four the boundary reads (none here)."""
        return {}

    def calendar_read(self):
        """Return the panel and its trade-date column."""
        return self.panel(), KEYS[1]

    def mixture_columns(self):
        """Return the per-row mixture columns of ``mixture_width`` components."""
        return [f"{stem}{i}" for stem in MIXTURE_COLUMNS for i in range(self.mixture_width)]

    def mixture_of(self, row):
        """Return ``(weights, means, scales)`` of one row holding :meth:`mixture_columns`."""
        return tuple([row[f"{stem}{i}"] for i in range(self.mixture_width)] for stem in MIXTURE_COLUMNS)

    @staticmethod
    def _key(row):
        return tuple(iso_day(row[k], k) if k != KEYS[0] else row[k] for k in KEYS)

    @staticmethod
    def _labels(rows):
        """Return ``{key: "symbol:k"}``: ``k`` ranks the expiry among the symbol's expiries at the origin."""
        symbol, day, expiry = KEYS
        groups = {}
        for row in rows:
            groups.setdefault((row[symbol], iso_day(row[day], day)), set()).add(iso_day(row[expiry], expiry))
        return {(s, d, e): f"{s}:{k}" for (s, d), expiries in groups.items()
                for k, e in enumerate(sorted(expiries), start=1)}

    def frames(self, window, read_bound, settled_from):
        """Read the window's forecasts and the settlements from ``settled_from``, each read bounded."""
        day = KEYS[1]
        panel, end = self.panel(), min(window.end_before, read_bound)
        origins = {day: {"start": window.start, "end_before": end}}
        context = self.read(panel, [*KEYS, "spot", "reference_scale", "settlement_date", self.sessions_column], origins)
        labels, mixtures = self._labels(context), self.mixtures(window, origins)
        forecasts = []
        for row in context:
            key = self._key(row)
            if labels[key] in self.cells:
                forecasts.append({
                    "origin_date": key[1], "cell": labels[key], "expiry": key[2],
                    "settle_date": iso_day(row["settlement_date"], "settlement_date"),
                    "calendar_days": (datetime.date.fromisoformat(key[2]) - datetime.date.fromisoformat(key[1])).days,
                    "sessions_to_expiry": row[self.sessions_column], "level": row["spot"],
                    "scale": row["reference_scale"], "mixture": mixtures.get(key)})
        first = {"start": self.served_from(), "end_before": end}
        served = self._labels(self.read(panel, list(KEYS), {day: first}))
        outcomes = self.read(panel, [*KEYS, "spot", "terminal_return", "settlement_date"],
                             {"settlement_date": {"start": settled_from, "end_before": end}, day: first})
        settlements = [{"origin_date": self._key(row)[1], "cell": served[self._key(row)],
                        "outcome": row["spot"] * math.exp(row["terminal_return"]),
                        "settle_date": iso_day(row["settlement_date"], "settlement_date"),
                        **self.settlement_fields(self._key(row)[1])}
                       for row in outcomes if served[self._key(row)] in self.cells]
        return BoundaryFrames(forecasts=tuple(forecasts), settlements=tuple(settlements), books={})


class PipelineSource(_PanelSource):
    """The quarterly retrains of one ``Pipeline`` as a boundary source (real data; owner authorisation required).

    Windows are the pipeline's quarters (``Quarter.parse``: 2019Q4 on; 2019Q1-Q3 refuse). The per-row
    mixtures are the fit's (``Pipeline.score_files``); the reads are :class:`_PanelSource`'s. The column
    mapping is checked on stand-in readers only; it is confirmed against the panel before the owner
    authorises a read.
    """

    def __init__(self, pipeline, reader, calendar_start, cells, mixture_width, sessions_column):
        super().__init__(reader, calendar_start, cells, mixture_width, sessions_column)
        self.pipeline = pipeline

    def window(self, name):
        """Return the pipeline quarter ``name`` (2019Q4 on)."""
        quarter = Quarter.parse(name)
        return BoundaryWindow(quarter.name, quarter.start, quarter.end_before)

    def panel(self):
        """Return the pipeline's panel."""
        return self.pipeline.config["panel_open"]

    def served_from(self):
        """Return the first quarter's start."""
        return Quarter.all()[0].start

    def mixtures(self, window, bounds):
        """Read the quarter's score files' per-row mixtures."""
        out = {}
        for path in self.pipeline.score_files(Quarter.parse(window.name)):
            for row in self.read(str(path), [*KEYS, *self.mixture_columns()], bounds):
                out[self._key(row)] = self.mixture_of(row)
        return out


class FoldForecastSource(_PanelSource):
    """Stage S's source (ADR-0332 section 2): the pinned recipe's fits on a pinned fold table (real data).

    ``fold_table`` is a :class:`~dskit.pipeline.kinds_split.PinnedFoldTable`. A window is a calendar
    quarter that exactly one fold's validation window holds whole, allowing ``edge_days`` calendar days
    at each end for the quarter's non-trading edges; any other name refuses. Forecasts are read from
    ``forecasts`` (the fits' per-row mixtures, one ``fold`` column) under the window's bound and must
    all be of the window's fold; each settlement carries the fold whose validation window holds its
    origin, so the carry-in before a fold's first quarter comes from the fold before it. The panel
    reads are :class:`_PanelSource`'s. Wired and tested on stand-in readers only; it needs the owner's
    ``boundary.real_data_authorisation``, null in every committed config.
    """

    #: The column of the fits' rows that names the fold that made the row.
    FOLD_COLUMN = "fold"
    #: The ``boundary.source`` a run config of this source names.
    SOURCE = "fold_forecasts"
    #: The keys of ``boundary.fold_forecasts`` in a run config.
    CONFIG_KEYS = ("fold_table", "forecasts", "panel", "mixture_width", "sessions_column", "edge_days")

    def __init__(self, fold_table, reader, calendar_start, *, forecasts, panel, cells, mixture_width,
                 sessions_column, edge_days):
        super().__init__(reader, calendar_start, cells, mixture_width, sessions_column)
        if type(edge_days) is not int or edge_days < 0:
            raise ValueError(f"edge_days must be a whole number of days >= 0, got {edge_days!r}")
        self.fold_table, self.forecasts, self._panel, self.edge_days = fold_table, forecasts, panel, edge_days

    @classmethod
    def from_run_config(cls, path, reader):
        """Build from a stage S run config; a config naming another source, or any null setting, refuses.

        The fold table is read (and its sha256 checked) only after every setting is present.
        """
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        boundary = config["boundary"]
        if boundary.get("source") != cls.SOURCE:
            raise ValueError(f"boundary.source is {boundary.get('source')!r}: stage S reads {cls.SOURCE!r}, "
                             "the pinned fold fits, never the quarterly retrains")
        block = boundary.get(cls.SOURCE)
        if not isinstance(block, dict) or set(block) != set(cls.CONFIG_KEYS):
            raise ValueError(f"boundary.{cls.SOURCE} must hold exactly {list(cls.CONFIG_KEYS)}")
        nulls = [f"boundary.{cls.SOURCE}.{key}" for key, value in block.items()
                 if value is None or (isinstance(value, dict) and None in value.values())]
        nulls += [f"boundary.{key}" for key in ("calendar_start",) if boundary.get(key) is None]
        nulls += ["chain.cells"] if config.get("chain", {}).get("cells") is None else []
        if nulls:
            raise ValueError(f"null settings {nulls}: only the owner fills them")
        base = Path(path).parent
        spec = {**block["fold_table"], "path": str(base / block["fold_table"]["path"])}
        table = PinnedFoldTable(spec, PinnedFoldTable.ROLES)
        return cls(table, reader, boundary["calendar_start"], forecasts=str(base / block["forecasts"]["path"]),
                   panel=str(base / block["panel"]["path"]), cells=config["chain"]["cells"],
                   mixture_width=block["mixture_width"], sessions_column=block["sessions_column"],
                   edge_days=block["edge_days"])

    def _holds(self, fold_id, window):
        start, end = self.fold_table.validation_window(fold_id)
        edge = datetime.timedelta(days=self.edge_days)
        return (datetime.date.fromisoformat(start) <= datetime.date.fromisoformat(window.start) + edge
                and datetime.date.fromisoformat(end) >= datetime.date.fromisoformat(window.last_day) - edge)

    def fold_of_window(self, window):
        """Return the one fold whose validation window holds ``window`` whole; refuse none or several."""
        holding = [f for f in self.fold_table.folds if self._holds(f, window)]
        if len(holding) != 1:
            raise ValueError(f"{window.name}: {len(holding)} folds of the pinned table hold the whole quarter "
                             f"(edge {self.edge_days} days); exactly one must")
        return holding[0]

    def window(self, name):
        """Return the calendar quarter ``name`` when exactly one fold holds it whole."""
        window = BoundaryWindow.calendar_quarter(name)
        self.fold_of_window(window)
        return window

    def panel(self):
        """Return the panel path."""
        return self._panel

    def served_from(self):
        """Return the first validation date of the oldest fold."""
        return min(self.fold_table.validation_window(f)[0] for f in self.fold_table.folds)

    def fold_of_origin(self, origin_date):
        """Return the fold whose validation window holds ``origin_date``; refuse an origin no fold forecasts."""
        for fold_id in self.fold_table.folds:
            start, end = self.fold_table.validation_window(fold_id)
            if start <= origin_date <= end:
                return fold_id
        raise ValueError(f"origin {origin_date} lies in no fold's validation window")

    def settlement_fields(self, origin_date):
        """Return the fold that forecast this settlement's origin."""
        return {self.FOLD_COLUMN: self.fold_of_origin(origin_date)}

    def mixtures(self, window, bounds):
        """Read the window's fold's per-row mixtures; a row of another fold refuses."""
        fold = self.fold_of_window(window)
        out = {}
        for row in self.read(self.forecasts, [*KEYS, self.FOLD_COLUMN, *self.mixture_columns()], bounds):
            if row[self.FOLD_COLUMN] != fold:
                raise ValueError(f"{window.name}: the fits hold a row of fold {row[self.FOLD_COLUMN]} at "
                                 f"{self._key(row)[1]}; this window is fold {fold}'s")
            out[self._key(row)] = self.mixture_of(row)
        return out
