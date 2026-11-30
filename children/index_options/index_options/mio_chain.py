"""The index_options chain's boundary writers: thin subclasses of dskit's generic ones (ADR-0334 addendum 1, item 5).

The window, calendar, d* rule, settlement and session files, authorisation and ``ChainBoundary``
live in :mod:`dskit.pipeline.libs.boundary_writer`. This module adds only what is the child's:

* :class:`ForecastParameterFile`: the forecasts table from the recipe's joint mixture. The file
  carries a Gaussian mixture, so a recipe whose seed average has no mixture form refuses when the
  file is built, before any frame is read.
* :class:`QuoteFile`: the option book's quotes table.
* :class:`PipelineSource`: the quarterly retrains (2019Q4 on) as a :class:`BoundarySource`. Every
  read goes through the injected reader (``DateBoundedParquet`` in production) with the bound in the
  call and an explicit column list that holds no score column. It is wired and tested on stand-in
  readers only: it needs the owner's ``boundary.real_data_authorisation``, null in every committed
  config, and is never run here.
"""

import datetime
import math

from dskit.pipeline.libs.boundary_writer import (AuthorisedReaderSource, BookFile, BoundaryFrames, BoundaryWindow,
                                                 MixtureForecastFile, iso_day)
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL

from .quarterly_forecasts import KEYS, MIXTURE_COLUMNS, Quarter, SeedAverage

__all__ = ["ForecastParameterFile", "PipelineSource", "QuoteFile", "SEAL"]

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


class PipelineSource(AuthorisedReaderSource):
    """The quarterly retrains of one ``Pipeline`` as a boundary source (real data; owner authorisation required).

    Windows are the pipeline's quarters (``Quarter.parse``: 2019Q4 on; 2019Q1-Q3 refuse). Reads,
    each through ``reader`` with its bound:

    * calendar: the panel's trade-date column only, ``quote_date`` in ``[calendar_start, read_bound)``;
    * forecasts: the panel's keys and context and the fit's per-row mixture (``Pipeline.score_files``),
      ``quote_date`` in ``[window.start, min(window.end_before, read_bound))``;
    * settlements: ``settlement_date`` in ``[settled_from, min(window.end_before, read_bound))`` and
      ``quote_date`` from the first quarter's start, so only forecasts this source serves settle.

    A cell is ``symbol:k``, ``k`` the 1-based rank of the expiry among the symbol's panel expiries at
    the origin (A0006); rows of cells outside ``cells`` are left out. The outcome is the expiry price
    ``spot * exp(terminal_return)``, the inverse of the scorer's log return. ``mixture_width`` is the
    joint fit's component count; ``sessions_column`` the panel column of sessions to expiry. The
    column mapping is checked on stand-in readers only; it is confirmed against the panel before the
    owner authorises a read. Book rows are not read: no ADR names a quote file yet.
    """

    FORBIDDEN_PREFIXES = ("model_", "score")

    def __init__(self, pipeline, reader, calendar_start, cells, mixture_width, sessions_column):
        super().__init__(reader, calendar_start)
        self.pipeline, self.cells = pipeline, list(cells)
        self.mixture_width, self.sessions_column = mixture_width, sessions_column

    def window(self, name):
        """Return the pipeline quarter ``name`` (2019Q4 on)."""
        quarter = Quarter.parse(name)
        return BoundaryWindow(quarter.name, quarter.start, quarter.end_before)

    def calendar_read(self):
        """Return the panel and its trade-date column."""
        return self.pipeline.config["panel_open"], KEYS[1]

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

    def _mixtures(self, window, bounds):
        columns = [*KEYS, *(f"{stem}{i}" for stem in MIXTURE_COLUMNS for i in range(self.mixture_width))]
        out = {}
        for path in self.pipeline.score_files(Quarter.parse(window.name)):
            for row in self.read(str(path), columns, bounds):
                out[self._key(row)] = tuple([row[f"{stem}{i}"] for i in range(self.mixture_width)]
                                            for stem in MIXTURE_COLUMNS)
        return out

    def frames(self, window, read_bound, settled_from):
        """Read the window's forecasts and the settlements from ``settled_from``, each read bounded."""
        symbol, day, expiry = KEYS
        panel, end = self.pipeline.config["panel_open"], min(window.end_before, read_bound)
        origins = {day: {"start": window.start, "end_before": end}}
        context = self.read(panel, [*KEYS, "spot", "reference_scale", "settlement_date", self.sessions_column], origins)
        labels, mixtures = self._labels(context), self._mixtures(window, origins)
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
        first = {"start": Quarter.all()[0].start, "end_before": end}
        served = self._labels(self.read(panel, list(KEYS), {day: first}))
        outcomes = self.read(panel, [*KEYS, "spot", "terminal_return", "settlement_date"],
                             {"settlement_date": {"start": settled_from, "end_before": end}, day: first})
        settlements = [{"origin_date": self._key(row)[1], "cell": served[self._key(row)],
                        "outcome": row["spot"] * math.exp(row["terminal_return"]),
                        "settle_date": iso_day(row["settlement_date"], "settlement_date")}
                       for row in outcomes if served[self._key(row)] in self.cells]
        return BoundaryFrames(forecasts=tuple(forecasts), settlements=tuple(settlements), books={})
