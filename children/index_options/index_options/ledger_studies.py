"""Read-only studies over the ledgers of finished walk-forward runs (ADR-0196, ADR-0197).

A study reads what a walk-forward already recorded and writes nothing, like
``python -m dskit.pipeline skill``. Each walk summary directory lists its fold run
directories (:func:`~dskit.pipeline.runs.walk_fold_dirs`); a fold's backtest node
record (``<run dir>/nodes/NN-backtest.json``) names its ``report`` as a JSON artifact
(:func:`~dskit.pipeline.driver.resolve_json_artifact` checks its size and digest), and
the report's ledger holds one entry per entry date. Two commands ship over walks::

    python -m index_options.ledger_studies allocate <walk dir> <walk dir> [...] [--book model]
    python -m index_options.ledger_studies hedge <core walk dir> <sleeve walk dir> [--book model]

and a third, ``account`` (ADR-0258), over ONE completed robust-replay run directory (see
:class:`AccountStudy`; it needs ``--max-concurrent``, ``--max-per-symbol``, ``--max-per-date`` and
``--max-reserved-fraction``).

Both take the chosen book's ENTERED cells of each walk (``--book``: ``model``, the default,
or ``always``; the ``implied`` book trades other strikes than the model's expectation was
computed for), with their date, ``pnl_usd``, ``credit_usd`` (negative for a debit structure),
``strikes``, the structure's legs and the entry's ``model_expected_pnl_usd``. The structure's
legs are the report's own: the fixed structure's (:attr:`CondorQuoteBacktest.LEGS` and its
subclasses') or, for the payoff selector, the cell's ``selected.structure`` looked up in
:data:`~index_options.contracts.STRUCTURES`. Nothing here restates a structure or a loss rule:
the most a structure can lose is :func:`~index_options.contracts.structure_max_loss`'s.

Every study refuses, with one ``error: ...`` line and exit code 1, a walk that is not fully
finished (its summary or any fold whose ``state`` is not ``ran``: a short walk would pass as a
long one), a report that is not an archived-quote backtest, a bucket that differs
(``dte_min`` / ``dte_max``: other buckets have other cadences) and any ledger cell it cannot
use. A malformed command line exits 2. Everything printed is never decision-eligible: the
backtests' fills are the end-of-day touch.

**allocate** asks where to sell, SPY or QQQ, on the dates both could trade. Give it one walk
summary directory per underlying (two or more, each a different instrument). The ex-ante score
of a cell is ``model_expected_pnl_usd / max_loss``: the expectation the model had BEFORE the
outcome, per unit of the money the structure can lose. Every series is compared over the
SHARED dates, those on which EVERY walk entered the book: the ``allocate`` series takes, on each,
the cell with the highest score (an exact tie goes to the earlier command-line argument) and its
``pnl_usd``, the ``equal`` series the mean ``pnl_usd`` of the walks, and each underlying
``alone`` is its own cells on those dates. The output is three blocks: ``n_shared`` and that
table; ``walks``, each one's instrument, entries, first and last entry date and fold count; and,
labelled as NOT comparable with the first, the same rows over the UNION of the walks' entry dates
(ADR-0196's original table, in which a series may cover dates another lacks).

**hedge** asks whether a bought-convexity SLEEVE earns its place beside a CORE book, at the same
tail risk. Give it the core walk (a condor, say) and the sleeve walk (a long straddle or a long
spread), the same instrument and bucket. The two ledgers are joined on entry date; a date either
lacks is counted and printed, never joined. On the joined dates ``core+sleeve`` is the sum of the
two P&Ls, and ``k = CVaR5(core+sleeve) / CVaR5(core)`` is the scale at which a SMALLER core has
the combined book's tail: ``k*core`` has the same CVaR5 by construction. The sleeve earns its
place only if the mean of ``core+sleeve`` exceeds that of ``k*core``, both at the printed cent
(two means that print alike are a tie: a sleeve proportional to the core adds nothing, and its
float noise must not read as an edge): the verdict line says which. A ``k`` above 1 means the
sleeve made the tail worse, so the matched core is LARGER than one contract: a ``note:`` line under
``k`` says so. The study refuses, for want of a tail to match, a core whose CVaR5 is not negative and
a combined book whose CVaR5 is not (k would not be a positive scale).

The table has one row per series: ``n``, the mean P&L, its Newey-West ``t`` (lags 0: the
backtests' own, so a float-noise-constant series reads 0.0), the lower-tail mean at the
backtests' default tail (``cvar5_usd``) and the maximum drawdown, each from the same owner the
backtests' metrics use.
"""

import argparse
import json
import logging
import math
import os
import statistics
import sys
from abc import ABC, abstractmethod
from collections import Counter
from datetime import date
from fractions import Fraction
from types import MappingProxyType
from typing import NamedTuple

from dskit.pipeline.driver import resolve_json_artifact
from dskit.pipeline.hedge_overlay import (BOOKS_PREFIX, MARK_CARRIED, HedgeOverlay, forward_leg_net_settle,
                                          forward_leg_one_way_cost, forward_leg_rehedged_value,
                                          forward_leg_rule)
from dskit.pipeline.hedge_overlay import KINDS as HEDGE_KINDS
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL, MethodBlocks
from dskit.pipeline.option_exposure import (BookGreeks, ExposureLimits, ExposureSnapshot, HardToBorrowProxy, LegGreeks,
                                            ParityForward)
from dskit.pipeline.records import number_ok
from dskit.pipeline.runs import NODES_DIR, RESULT_FILE, WALKFORWARD_FILE, walk_fold_dirs
from dskit.pipeline.stats import lower_tail_mean, max_drawdown

from .close_candidates import CloseCandidates
from .contracts import CONDOR_LEGS, STRUCTURES, structure_max_loss, usable_parity_rows
from .joint_scenarios import defects as joint_scenario_defects
from .joint_scenarios import generator as joint_scenario_generator
from .nodes import CDFQuoteOptionSelect as _CDFQuoteOptionSelect
from .nodes import (
    _iso_day,
    CondorQuoteBacktest,
    LongCallSpreadQuoteBacktest,
    LongPutSpreadQuoteBacktest,
    LongStraddleQuoteBacktest,
    PayoffSelectQuoteBacktest,
    PutSpreadQuoteBacktest,
    mean_or_zero,
    t_or_zero,
)

from dskit.pipeline.node import JsonArtifact
from dskit.pipeline.study_protocol import StudyNode

__all__ = ["LOCKED_FORMULATION_HASHES", "MIOPacketPlan", "MIOPacketStudy", "MIOPacketCompare", "ACCOUNT_COLUMNS", "BACKTEST_NODE", "CAPITAL_LEVELS", "COLUMNS", "CVAR_ALPHA",
           "EVIDENCE_ARTIFACT", "NOMINAL_ARM", "SELECT_STAGE", "SETTLE_STAGE", "UNCAPPED",
           "REJECTION_REASONS", "STUDIES", "AccountRow", "AccountStudy", "AdmissionCaps",
           "AllocationStudy", "EnteredCell", "HedgeStudy", "LedgerStudy", "AccountOrder", "ReplayHedge", "SavedReplay",
           "WalkLedger", "main"]

#: The key the shipped grid documents give their backtest node.
BACKTEST_NODE = "backtest"
#: The tail level of the printed lower-tail mean: the backtests' own default.
CVAR_ALPHA = CondorQuoteBacktest.DEFAULTS["cvar_alpha"]
#: The tail as a percentage of the series (5 for alpha 0.95), named in the column and the messages.
_TAIL_PERCENT = round(100 * (1 - CVAR_ALPHA))
#: The printed table's columns; the tail column is named for the share of the tail.
COLUMNS = ("series", "n", "mean_pnl_usd", "t", f"cvar{_TAIL_PERCENT}_usd", "max_drawdown_usd")
#: The decimals every printed money figure carries (the cent): the verdict compares at them.
_MONEY_DECIMALS = 2
#: The note printed under ``k`` when the matched core is larger than one contract.
_K_ABOVE_ONE = ("note: k > 1: the matched core is LARGER than one contract (the sleeve worsened "
                "the tail), so core+sleeve is compared with MORE than the core itself")
#: The state a finished walk, and each of its folds, records in ``walkforward.json``.
_RAN = "ran"
#: Report kind -> the legs of its one structure; the selector's kind has none (its cells say).
_FIXED_LEGS = {cls.REPORT_KIND: cls.LEGS for cls in (
    CondorQuoteBacktest, PutSpreadQuoteBacktest, LongStraddleQuoteBacktest,
    LongCallSpreadQuoteBacktest, LongPutSpreadQuoteBacktest)}
_QUOTE_KINDS = (*_FIXED_LEGS, PayoffSelectQuoteBacktest.REPORT_KIND)


class EnteredCell(NamedTuple):
    """One traded cell of one book, with what its ex-ante score needs.

    Parameters
    ----------
    date : str
        The entry date, ISO.
    pnl_usd : float
        The cell's realized P&L.
    credit_usd : float
        The cash received at entry, net of fees; negative for a debit structure.
    strikes : tuple of float
        One strike per leg, in leg order.
    legs : tuple
        ``(right, signed quantity)`` per leg.
    multiplier : int
        The report's contract multiplier.
    expected_pnl_usd : float
        The model's expected P&L for this entry.

    Examples
    --------
    A put credit spread, 92 / 95, credit 60, expected 60::

        cell = EnteredCell("2024-03-01", 60.0, 60.0, (92.0, 95.0), PUT_SPREAD_LEGS, 100, 60.0)
        cell.score
        # -> 0.25
    """

    date: str
    pnl_usd: float
    credit_usd: float
    strikes: tuple
    legs: tuple
    multiplier: int
    expected_pnl_usd: float

    @property
    def max_loss_usd(self):
        """The most the structure can lose, :func:`~index_options.contracts.structure_max_loss`'s."""
        return structure_max_loss(self.legs, self.strikes, self.credit_usd, self.multiplier)

    @property
    def score(self):
        """The ex-ante score: the expected P&L per unit of the money at risk."""
        return self.expected_pnl_usd / self.max_loss_usd


class WalkLedger:
    """The backtest ledgers of one walk-forward summary directory, read back and checked.

    Parameters
    ----------
    summary_dir : str
        A walk-forward summary directory (the one holding ``walkforward.json``).

    Raises
    ------
    ValueError
        With one line, when the directory is not a walk, its summary or a fold did not finish
        ``ran`` (or a fold lists no run directory), it lists no fold that ran, a fold has no
        readable backtest record or report artifact, a report is not an archived-quote
        backtest or lacks its params or ledger, a ledger entry is not an object, its folds
        disagree on the bucket, or it holds more than one instrument.

    Examples
    --------
    The model book's traded cells of one walk::

        ledger = WalkLedger(summary_dir)
        ledger.bucket, ledger.label, ledger.n_folds
        # -> ((7, 10), "SPY", 2)
        cells = ledger.cells("model")
    """

    def __init__(self, summary_dir):
        self.summary_dir = os.fspath(summary_dir)
        run_dirs = walk_fold_dirs(self.summary_dir)
        self._require_ran()
        if not run_dirs:
            raise ValueError(f"{self.summary_dir} lists no fold that ran")
        self._reports = [(run_dir, self._checked(run_dir, self._load(run_dir)))
                         for run_dir in run_dirs]
        #: How many folds the walk ran: all of them, for a walk that was not refused.
        self.n_folds = len(run_dirs)
        self.bucket = self._one_bucket()
        self.instrument = self._one_instrument()
        #: What the walk is called in a table: its instrument, else its directory.
        self.label = self.instrument or os.path.basename(self.summary_dir.rstrip(os.sep))

    def _require_ran(self):
        """Refuse a walk whose summary, or any fold row, is not a finished ``ran`` one with a run directory."""
        with open(os.path.join(self.summary_dir, WALKFORWARD_FILE), encoding="utf-8") as handle:
            record = json.load(handle)
        if record.get("state") != _RAN:
            raise ValueError(f"{self.summary_dir}: the walk's state is {record.get('state')!r}, "
                             f"not {_RAN!r}")
        for fold in record["folds"]:
            if not isinstance(fold, dict):
                raise ValueError(f"{self.summary_dir}: a fold row is not an object: {fold!r}")
            where = f"{self.summary_dir}: the fold for cutoff {fold.get('cutoff')!r}"
            if fold.get("state") != _RAN:
                raise ValueError(f"{where} is {fold.get('state')!r}, not {_RAN!r}: a short "
                                 "walk would pass as a long one")
            if not isinstance(fold.get("run_dir"), str):
                raise ValueError(f"{where} lists no run directory")

    @staticmethod
    def _load(run_dir):
        """Return one fold's backtest report, verified against its manifest."""
        nodes_dir = os.path.join(run_dir, NODES_DIR)
        suffix = f"-{BACKTEST_NODE}.json"
        names = sorted(n for n in (os.listdir(nodes_dir) if os.path.isdir(nodes_dir) else ())
                       if n.endswith(suffix))
        if len(names) != 1:
            raise ValueError(f"{run_dir}: expected one {NODES_DIR}/ record of the "
                             f"{BACKTEST_NODE!r} node, found {len(names)}")
        try:
            with open(os.path.join(nodes_dir, names[0]), encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            raise ValueError(f"{run_dir}: the {BACKTEST_NODE!r} node record is unreadable") from None
        outputs = record.get("outputs") if isinstance(record, dict) else None
        if (not isinstance(outputs, dict) or record.get("node") != BACKTEST_NODE
                or record.get("status") != "ok" or "report" not in outputs):
            raise ValueError(f"{run_dir}: the {BACKTEST_NODE!r} node record is not a finished "
                             "backtest with a 'report' output")
        try:
            return resolve_json_artifact(run_dir, outputs["report"])
        except ValueError as exc:
            raise ValueError(f"{run_dir}: the backtest report: {exc}") from None

    @staticmethod
    def _checked(run_dir, report):
        """Return ``report`` if it is an archived-quote backtest report with what a score needs."""
        kind = report.get("kind") if isinstance(report, dict) else None
        pricing = report.get("pricing") if isinstance(report, dict) else None
        if kind not in _QUOTE_KINDS or pricing != CondorQuoteBacktest.REPORT_PRICING:
            raise ValueError(f"{run_dir}: the backtest report is {kind!r} priced {pricing!r}, "
                             f"not an archived-quote backtest ({list(_QUOTE_KINDS)})")
        params = report.get("params")
        if (not isinstance(params, dict) or not isinstance(report.get("ledger"), list)
                or not all(number_ok(params.get(k)) for k in ("dte_min", "dte_max", "multiplier"))):
            raise ValueError(f"{run_dir}: the backtest report lacks dte_min, dte_max, "
                             "multiplier or its ledger")
        for n, entry in enumerate(report["ledger"], start=1):
            if not isinstance(entry, dict):
                raise ValueError(f"{run_dir}: ledger entry {n} is not an object: {entry!r}")
        return report

    def _one_bucket(self):
        """Return the ``(dte_min, dte_max)`` every fold declares, or refuse naming two that differ."""
        first_dir, first = self._reports[0]
        bucket = (first["params"]["dte_min"], first["params"]["dte_max"])
        for run_dir, report in self._reports[1:]:
            other = (report["params"]["dte_min"], report["params"]["dte_max"])
            if other != bucket:
                raise ValueError(f"{self.summary_dir}: its folds disagree on the bucket: "
                                 f"{_bucket_text(bucket)} in {first_dir} but "
                                 f"{_bucket_text(other)} in {run_dir}")
        return bucket

    def _entries(self):
        """Yield ``(report, entry)`` over every fold's ledger, in walk order."""
        for _run_dir, report in self._reports:
            for entry in report["ledger"]:
                yield report, entry

    def _one_instrument(self):
        """Return the one instrument the ledgers hold, ``None`` without an entry, or refuse several."""
        names = {str(entry.get("instrument")) for _report, entry in self._entries()}
        if len(names) > 1:
            raise ValueError(f"{self.summary_dir} holds more than one instrument "
                             f"({sorted(names)}): a study takes one walk per underlying")
        return next(iter(names), None)

    @staticmethod
    def _legs(report, cell, where):
        """Return the legs of the structure a cell traded."""
        if report["kind"] in _FIXED_LEGS:
            return _FIXED_LEGS[report["kind"]]
        selected = cell.get("selected")
        name = selected.get("structure") if isinstance(selected, dict) else None
        if name not in STRUCTURES:
            raise ValueError(f"{where}: the selector cell's selected.structure {name!r} is not "
                             f"one of {list(STRUCTURES)}")
        return STRUCTURES[name]

    def _cell(self, report, entry, cell):
        """Build one entered cell, refusing whatever its score cannot be formed from."""
        where = f"{self.summary_dir} entry {entry.get('date')!r}"
        legs = self._legs(report, cell, where)
        strikes = cell.get("strikes")
        if not isinstance(strikes, list) or len(strikes) != len(legs) or not all(
                number_ok(k) for k in strikes):
            raise ValueError(f"{where}: needs {len(legs)} numeric strikes, got {strikes!r}")
        for name, value in (("pnl_usd", cell.get("pnl_usd")),
                            ("credit_usd", cell.get("credit_usd")),
                            ("model_expected_pnl_usd", entry.get("model_expected_pnl_usd"))):
            if not number_ok(value):
                raise ValueError(f"{where}: {name} must be a finite number, got {value!r}")
        built = EnteredCell(entry["date"], cell["pnl_usd"], cell["credit_usd"], tuple(strikes),
                            legs, report["params"]["multiplier"], entry["model_expected_pnl_usd"])
        if not built.max_loss_usd > 0:
            raise ValueError(f"{where}: the max loss {built.max_loss_usd!r} is not positive, so "
                             "no score can be formed")
        return built

    def cells(self, book):
        """Return the ``book``'s entered cells, in date order.

        Parameters
        ----------
        book : str
            A book of the ledgers' cells: ``"model"`` or ``"always"``.

        Returns
        -------
        list of EnteredCell
            One per entry the book traded, oldest first.

        Raises
        ------
        ValueError
            When an entry has no date or book, a cell cannot be scored, or two traded cells
            share a date.
        """
        found = {}
        for report, entry in self._entries():
            books = entry.get("books")
            cell = books.get(book) if isinstance(books, dict) else None
            if not isinstance(entry.get("date"), str) or not isinstance(cell, dict):
                raise ValueError(f"{self.summary_dir}: a ledger entry has no date or no "
                                 f"{book!r} book cell")
            if cell.get("entered") is not True:
                continue
            if entry["date"] in found:
                raise ValueError(f"{self.summary_dir} repeats entry date {entry['date']}: "
                                 "one traded cell per date is what a study compares")
            found[entry["date"]] = self._cell(report, entry, cell)
        return [found[day] for day in sorted(found)]


def _bucket_text(bucket):
    """Render a ``(dte_min, dte_max)`` pair as ``7-10``."""
    return f"{bucket[0]}-{bucket[1]}"


class LedgerStudy(ABC):
    """A read-only study over finished walks: its arguments and its printed report.

    A member names its command (:attr:`name`), declares its arguments
    (:meth:`add_arguments`; :meth:`add_book_argument` is the shared ``--book``) and supplies
    its whole report (:meth:`report`). It prints each series through :meth:`series_table`,
    which uses the same owners of the mean, ``t``, lower-tail mean and drawdown the backtests
    report, so studies cannot disagree about a statistic.

    Examples
    --------
    A member that tabulates each walk's model book alone::

        class Alone(LedgerStudy):
            name = "alone"

            @classmethod
            def add_arguments(cls, parser):
                parser.add_argument("walks", nargs="+")

            def report(self, args):
                return self.series_table(
                    [(w, [c.pnl_usd for c in WalkLedger(w).cells("model")]) for w in args.walks])

        print(Alone().report(args))
    """

    #: The command that selects the study.
    name = ""
    #: One line for the command's ``--help``.
    summary = ""
    #: The books whose cells the model's expectation was computed for.
    BOOKS = CondorQuoteBacktest.FORECAST_BOOKS
    DEFAULT_BOOK = "model"

    @classmethod
    @abstractmethod
    def add_arguments(cls, parser):
        """Declare the study's command-line arguments on ``parser``."""

    @classmethod
    def add_book_argument(cls, parser):
        """Declare ``--book``: :attr:`BOOKS`, :attr:`DEFAULT_BOOK` by default.

        Parameters
        ----------
        parser : argparse.ArgumentParser
            The study's subparser.
        """
        parser.add_argument("--book", choices=cls.BOOKS, default=cls.DEFAULT_BOOK,
                            help=f"the book whose traded cells are read (default: "
                                 f"{cls.DEFAULT_BOOK})")

    @abstractmethod
    def report(self, args):
        """Return the study's whole printed output as text; refuse an input with ``ValueError``."""

    @staticmethod
    def _require_one_bucket(ledgers):
        """Refuse walks whose buckets differ, naming two of them: other buckets have other cadences."""
        first = ledgers[0]
        for ledger in ledgers[1:]:
            if ledger.bucket != first.bucket:
                raise ValueError(
                    f"mixed buckets: {_bucket_text(first.bucket)} in {first.summary_dir} but "
                    f"{_bucket_text(ledger.bucket)} in {ledger.summary_dir}")

    @staticmethod
    def _row(label, pnls):
        """Return one series' printed cells: its count and the four statistics of its P&L."""
        # the backtests' own mean and t (0.0 below two values or with no variance), tail and path
        cents = _MONEY_DECIMALS
        return [label, str(len(pnls)), f"{mean_or_zero(pnls):.{cents}f}", f"{t_or_zero(pnls):.3f}",
                f"{lower_tail_mean(pnls, CVAR_ALPHA) if pnls else 0.0:.{cents}f}",
                f"{max_drawdown(pnls):.{cents}f}"]

    @staticmethod
    def _grid(rows):
        """Return ``rows`` of text cells as aligned lines: the first column left-aligned, the rest right-aligned."""
        widths = [max(len(row[k]) for row in rows) for k in range(len(rows[0]))]
        return "\n".join("  ".join(cell.ljust(width) if k == 0 else cell.rjust(width)
                                   for k, (cell, width) in enumerate(zip(row, widths)))
                         for row in rows)

    @classmethod
    def series_table(cls, series):
        """Return one table: :data:`COLUMNS`, then a row per series.

        Parameters
        ----------
        series : list of tuple
            ``(label, pnls)``: each named P&L series, in date order.

        Returns
        -------
        str
            The table, first column left-aligned and the rest right-aligned.
        """
        return cls._grid([list(COLUMNS)] + [cls._row(label, pnls) for label, pnls in series])


class AllocationStudy(LedgerStudy):
    """Sell where the model expects most per unit at risk: SPY or QQQ, date by date.

    See the module docstring for the rule. One walk summary directory per underlying, all in
    one bucket; ``--book`` picks the model's (default) or the always book's traded cells. Every
    series is over the dates on which EVERY walk entered; the union of dates is a separate,
    labelled block.

    Examples
    --------
    Build the study and print its report, SPY first so it wins ties::

        study = AllocationStudy()
        args = argparse.Namespace(walks=["runs/spy-walk", "runs/qqq-walk"], book="model")
        print(study.report(args))
    """

    name = "allocate"
    summary = "allocate each shared entry date to the underlying with the higher ex-ante score"

    @classmethod
    def add_arguments(cls, parser):
        """Take two or more walk directories and the book to read.

        Parameters
        ----------
        parser : argparse.ArgumentParser
            The ``allocate`` subparser.
        """
        parser.add_argument("walks", nargs="+", metavar="WALK_DIR",
                            help="a walk-forward summary directory per underlying, in tie-break "
                                 "order (two or more, one bucket)")
        cls.add_book_argument(parser)

    @classmethod
    def _ledgers(cls, directories):
        """Load every walk and refuse a lone walk, mixed buckets or one instrument twice."""
        if len(directories) < 2:
            raise ValueError("allocate needs at least two walk directories, one per underlying")
        ledgers = [WalkLedger(directory) for directory in directories]
        cls._require_one_bucket(ledgers)
        seen = set()
        for ledger in (ledger for ledger in ledgers if ledger.instrument is not None):
            if ledger.instrument in seen:
                raise ValueError(f"two of these walks hold the same instrument "
                                 f"({ledger.instrument}): an allocation is across underlyings")
            seen.add(ledger.instrument)
        return ledgers

    @staticmethod
    def _series(ledgers, traded, dates):
        """Return the allocation, the equal split and each walk alone, over ``dates`` (those a walk entered)."""
        entered = [[walk[day] for walk in traded if day in walk] for day in dates]
        allocate = [max(cells, key=lambda cell: cell.score).pnl_usd for cells in entered]
        equal = [sum(cell.pnl_usd for cell in cells) / len(cells) for cells in entered]
        alone = [(f"alone:{ledger.label}", [walk[day].pnl_usd for day in dates if day in walk])
                 for ledger, walk in zip(ledgers, traded)]
        return [("allocate", allocate), ("equal", equal), *alone]

    @classmethod
    def _walk_block(cls, ledgers, traded):
        """Return the ``walks`` block: each walk's instrument, folds, entries and first and last entry date."""
        rows = [["instrument", "folds", "entries", "first_entry", "last_entry", "walk"]]
        for ledger, walk in zip(ledgers, traded):
            days = sorted(walk)
            rows.append([ledger.instrument or "-", str(ledger.n_folds), str(len(days)),
                         days[0] if days else "-", days[-1] if days else "-",
                         ledger.summary_dir])
        return "walks\n" + cls._grid(rows)

    def report(self, args):
        """Return the three blocks: the shared-dates table, the walks and the union table.

        Parameters
        ----------
        args : argparse.Namespace
            ``walks`` (directories) and ``book``.

        Returns
        -------
        str
            ``n_shared`` and ``allocate``, ``equal`` and one ``alone:<label>`` per walk over the
            shared dates; the ``walks`` table; the same series over the union of dates, labelled
            as not comparable with the first.

        Raises
        ------
        ValueError
            When a walk is refused (see :class:`WalkLedger`), the walks differ in bucket, hold
            one instrument twice, or fewer than two are given.
        """
        ledgers = self._ledgers(args.walks)
        traded = [{cell.date: cell for cell in ledger.cells(args.book)} for ledger in ledgers]
        shared = sorted(set.intersection(*(set(walk) for walk in traded)))
        union = sorted(set().union(*traded))
        return "\n\n".join([
            f"n_shared: {len(shared)} entry dates on which every walk entered the {args.book} "
            "book\n" + self.series_table(self._series(ledgers, traded, shared)),
            self._walk_block(ledgers, traded),
            "union of dates, NOT comparable with the table above (each series covers every date "
            "its walks entered)\n" + self.series_table(self._series(ledgers, traded, union))])


class HedgeStudy(LedgerStudy):
    """Test whether a bought-convexity sleeve beats a smaller core at the same tail risk.

    See the module docstring for the rule. The core walk and the sleeve walk are one
    instrument and one bucket; ``--book`` picks the model's (default) or the always book's
    traded cells of both. The verdict compares the two means at the printed cent, and a ``k``
    above 1 is flagged: the matched core is then larger than one contract.

    Examples
    --------
    Build the study and print its report for a condor core and a long-straddle sleeve::

        study = HedgeStudy()
        args = argparse.Namespace(core="runs/spy-condor", sleeve="runs/spy-straddle",
                                  book="model")
        print(study.report(args))
    """

    name = "hedge"
    summary = "does the sleeve beat a smaller core at the same CVaR5? core+sleeve against k*core"

    @classmethod
    def add_arguments(cls, parser):
        """Take the core walk, the sleeve walk and the book to read.

        Parameters
        ----------
        parser : argparse.ArgumentParser
            The ``hedge`` subparser.
        """
        parser.add_argument("core", metavar="CORE_WALK_DIR",
                            help="the walk-forward summary directory of the core book")
        parser.add_argument("sleeve", metavar="SLEEVE_WALK_DIR",
                            help="the walk-forward summary directory of the sleeve (same "
                                 "instrument and bucket)")
        cls.add_book_argument(parser)

    @classmethod
    def _pair(cls, core_dir, sleeve_dir):
        """Load the two walks and refuse a pair of different instruments or buckets."""
        core, sleeve = WalkLedger(core_dir), WalkLedger(sleeve_dir)
        if None not in (core.instrument, sleeve.instrument) and core.instrument != sleeve.instrument:
            raise ValueError(f"a hedge is one instrument: the core {core.summary_dir} is "
                             f"{core.instrument} but the sleeve {sleeve.summary_dir} is "
                             f"{sleeve.instrument}")
        cls._require_one_bucket([core, sleeve])
        return core, sleeve

    @staticmethod
    def _scale(core, combined):
        """Return ``k``, the tail of ``combined`` over the tail of ``core``; refuse where either has no tail loss to match."""
        core_tail = lower_tail_mean(core, CVAR_ALPHA)
        if not core_tail < 0:
            raise ValueError(f"the core has no tail loss to match on the joined dates: its "
                             f"CVaR{_TAIL_PERCENT} is {core_tail:.2f}, not negative")
        combined_tail = lower_tail_mean(combined, CVAR_ALPHA)
        if not combined_tail < 0:
            raise ValueError(f"core+sleeve has no tail loss on the joined dates: its "
                             f"CVaR{_TAIL_PERCENT} is {combined_tail:.2f}, not negative, so no "
                             "smaller core matches it (k would not be a positive scale)")
        return combined_tail / core_tail

    @staticmethod
    def _only(label, days):
        """Return the line naming the dates only ``label``'s walk entered."""
        return f"only in {label} ({len(days)}): {', '.join(days) if days else 'none'}"

    @staticmethod
    def _k_note(k):
        """Return the lines that follow ``k``: the note when the matched core is larger than one contract, else none."""
        return [_K_ABOVE_ONE] if k > 1 else []

    @staticmethod
    def _verdict(combined, scaled):
        """Return the verdict line: the sleeve earns its place only if core+sleeve's mean exceeds k*core's, both at the printed cent (a tie is float noise, never an edge)."""
        together = round(mean_or_zero(combined), _MONEY_DECIMALS)
        smaller = round(mean_or_zero(scaled), _MONEY_DECIMALS)
        shown = f"core+sleeve mean {together:.{_MONEY_DECIMALS}f}"
        against = f"k*core mean {smaller:.{_MONEY_DECIMALS}f}"
        if together > smaller:
            return f"verdict: {shown} exceeds {against}: the sleeve earns its place"
        return f"verdict: {shown} does not exceed {against}: the sleeve does not earn its place"

    def report(self, args):
        """Return the joined-date facts, the four-row table and the verdict line.

        Parameters
        ----------
        args : argparse.Namespace
            ``core`` and ``sleeve`` (directories) and ``book``.

        Returns
        -------
        str
            The facts (joined dates, the dates in only one walk, ``k``), the table of
            ``core+sleeve``, ``k*core``, ``core`` and ``sleeve`` over the joined dates, and
            the verdict, in three blocks.

        Raises
        ------
        ValueError
            When a walk is refused (see :class:`WalkLedger`), the walks differ in instrument
            or bucket, share no entry date, or the core or the combined book has no tail loss.
        """
        core, sleeve = self._pair(args.core, args.sleeve)
        core_cells = {cell.date: cell for cell in core.cells(args.book)}
        sleeve_cells = {cell.date: cell for cell in sleeve.cells(args.book)}
        joined = sorted(core_cells.keys() & sleeve_cells.keys())
        if not joined:
            raise ValueError(f"the two walks share no entry date on which both entered the "
                             f"{args.book} book")
        core_pnl = [core_cells[day].pnl_usd for day in joined]
        sleeve_pnl = [sleeve_cells[day].pnl_usd for day in joined]
        combined = [c + s for c, s in zip(core_pnl, sleeve_pnl)]
        k = self._scale(core_pnl, combined)
        scaled = [k * pnl for pnl in core_pnl]
        facts = "\n".join([
            f"joined: {len(joined)} entry dates on which both walks entered the {args.book} book",
            self._only("core", sorted(core_cells.keys() - sleeve_cells.keys())),
            self._only("sleeve", sorted(sleeve_cells.keys() - core_cells.keys())),
            f"k: {k:.4f} = CVaR{_TAIL_PERCENT}(core+sleeve) / CVaR{_TAIL_PERCENT}(core)",
            *self._k_note(k)])
        table = self.series_table([("core+sleeve", combined), ("k*core", scaled),
                                   ("core", core_pnl), ("sleeve", sleeve_pnl)])
        return "\n\n".join([facts, table, self._verdict(combined, scaled)])


#: The run-report artifact (under a run directory) whose ``stages`` hold each stage's evidence.
EVIDENCE_ARTIFACT = os.path.join("artifacts", "diagnostics", "evidence.json")
#: The report stage whose evidence lists the selector's decisions, and the one whose evidence lists
#: the settlement node's outcomes: the stage names the shipped replay config gives them.
SELECT_STAGE, SETTLE_STAGE = "sizing", "replay"
#: The arm whose unconstrained peak reservation sizes the capital levels.
NOMINAL_ARM = "nominal"
#: Why an order is refused, in the order the caps are checked: an order failing several is
#: counted once, under the first.
REJECTION_REASONS = ("max_concurrent", "max_per_symbol", "max_per_date", "max_reserved_fraction")
#: The capital levels, as ``(label, fraction)`` of the nominal arm's unconstrained peak reservation.
CAPITAL_LEVELS = (("1", Fraction(1)), ("1/2", Fraction(1, 2)), ("1/4", Fraction(1, 4)))
#: The level label of the row that admits every order: the single-trade view.
UNCAPPED = "uncapped"
#: The decision statuses that are orders (the others never placed one).
_ORDER_STATUSES = ("trade", "unfilled")
#: The printed account table's columns: the facts, then one column per rejection reason.
ACCOUNT_COLUMNS = ("arm", "level", "capital_usd", "admitted", "unfilled", "rejected", "pnl_usd",
                   "peak_reserved_usd", *REJECTION_REASONS)
#: The one line every account report ends with.
_ACCOUNT_NOTE = ("note: this is not a margin, mark-to-market or delivery model: admission uses "
                 "decision-time facts only, reservation is the decision max loss, and P&L is "
                 "cash-basis at settlement")


class AdmissionCaps(NamedTuple):
    """The frozen admission caps of the account study.

    Parameters
    ----------
    max_concurrent : int
        Most orders open at once.
    max_per_symbol : int
        Most open orders of one underlying.
    max_per_date : int
        Most orders admitted on one decision date.
    max_reserved_fraction : float
        The share of the capital level that open reservations may fill.

    Examples
    --------
    The caps the ADR-0258 account study was frozen with::

        AdmissionCaps(max_concurrent=10, max_per_symbol=1, max_per_date=3,
                      max_reserved_fraction=1.0)
    """

    max_concurrent: int
    max_per_symbol: int
    max_per_date: int
    max_reserved_fraction: float


class AccountOrder(NamedTuple):
    """One order the selector placed, with only what admission may know.

    Parameters
    ----------
    arm_id, decision_id, symbol : str
        The order's identity.
    date : str
        The decision date, ISO: admission happens after that day's close.
    release_date : str
        The date the reservation is released at the close: the outcome's saved settlement
        date, else (never settled) the selection's forecast settlement date.
    reservation : float
        The decision legs' maximum loss in USD, fees counted once.
    score : float
        The ex-ante robust value per unit of reservation: the priority.
    status : str
        ``trade`` or ``unfilled``: a fact learned AFTER the decision, never used to admit.
    pnl_usd : float or None
        The settled P&L, ``None`` for an order that never settled.

    Examples
    --------
    An order reserving 300 USD::

        AccountOrder("nominal", "d1", "AAA", "2025-02-04", "2025-03-07", 300.0, 0.1, "trade", 12.0)
    """

    arm_id: str
    decision_id: str
    symbol: str
    date: str
    release_date: str
    reservation: float
    score: float
    status: str
    pnl_usd: object


class AccountRow(NamedTuple):
    """One arm at one capital level: what was admitted, refused and earned.

    Parameters
    ----------
    arm_id, level : str
        The arm and the level label (:data:`CAPITAL_LEVELS`, or ``uncapped``).
    capital_usd : float or None
        The level's capital; ``None`` for ``uncapped``.
    admitted, unfilled : int
        Orders admitted, and how many of those never filled.
    rejected : dict
        Refusals by reason (:data:`REJECTION_REASONS`); absent reasons are zero.
    pnl_usd : float
        The cash-basis P&L of the admitted orders that settled.
    peak_reserved_usd : float
        The largest total reservation open at once.

    Examples
    --------
    A row that admitted two orders::

        AccountRow("nominal", "1", 900.0, 2, 0, {"max_per_date": 1}, 5.0, 600.0)
    """

    arm_id: str
    level: str
    capital_usd: object
    admitted: int
    unfilled: int
    rejected: dict
    pnl_usd: float
    peak_reserved_usd: float


class SavedReplay:
    """The orders and outcomes of one completed robust replay run directory, read back and checked.

    The selector's selections and the settlement node's outcomes are lists, which the driver
    records in a node record only as ``{"type": "list"}``; their content is in the run-report
    artifact (``artifacts/<report node>/evidence.json``, ``stages.<stage>``), which is what is read.

    Parameters
    ----------
    run_dir : str
        A run directory whose ``result.json`` says ``ran``.
    evidence : str, optional
        The run-report artifact, relative to ``run_dir`` (default :data:`EVIDENCE_ARTIFACT`).
    select_stage, settle_stage : str, optional
        The report stages holding the selector's ``decisions`` and the settlement ``outcomes``.

    Raises
    ------
    ValueError
        With one line, when the run did not finish ``ran`` or its result is unreadable, the
        evidence or a stage is missing or malformed, an order repeats, an outcome has no order
        (or belongs to an unfilled one), an order has malformed legs, dates or prices, or its
        reservation is not positive (no priority can be formed).

    Examples
    --------
    Read a finished replay and list its orders::

        run = SavedReplay("pipeline_runs/condor-replay/2026-01-01-ab12cd")
        run.arms, len(run.orders)
        # -> (("nominal", "rho_base"), 8584)
    """

    def __init__(self, run_dir, evidence=EVIDENCE_ARTIFACT, select_stage=SELECT_STAGE,
                 settle_stage=SETTLE_STAGE):
        self.run_dir = os.fspath(run_dir)
        self._require_ran()
        stages = self._stages(os.path.join(self.run_dir, evidence), evidence)
        decisions = self._listed(stages, select_stage, "decisions")
        outcomes = self._outcomes(self._listed(stages, settle_stage, "outcomes"))
        #: Every order, in the run's own order.
        self.orders = self._orders(decisions, outcomes)
        #: The arms, in the order they first appear.
        self.arms = tuple(dict.fromkeys(order.arm_id for order in self.orders))

    def _require_ran(self):
        """Refuse a run whose ``result.json`` is unreadable or whose state is not ``ran``."""
        try:
            with open(os.path.join(self.run_dir, RESULT_FILE), encoding="utf-8") as handle:
                state = json.load(handle).get("state")
        except (OSError, ValueError, AttributeError):
            raise ValueError(f"{self.run_dir}: {RESULT_FILE} is missing or unreadable") from None
        if state != _RAN:
            raise ValueError(f"{self.run_dir}: the run's state is {state!r}, not {_RAN!r}")

    def _stages(self, path, name):
        """Return the run-report evidence's ``stages`` mapping."""
        try:
            with open(path, encoding="utf-8") as handle:
                stages = json.load(handle).get("stages")
        except (OSError, ValueError, AttributeError):
            raise ValueError(f"{self.run_dir}: the report evidence {name} is missing or "
                             "unreadable") from None
        if not isinstance(stages, dict):
            raise ValueError(f"{self.run_dir}: {name} has no stages")
        return stages

    def _listed(self, stages, stage, key):
        """Return ``stages[stage][key]``, a list of objects."""
        rows = stages.get(stage, {}).get(key) if isinstance(stages.get(stage), dict) else None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"{self.run_dir}: stage {stage!r} lacks a list of {key}")
        return rows

    def _outcomes(self, rows):
        """Return the outcomes by ``(arm, decision)``, refusing a repeated identity."""
        found = {}
        for row in rows:
            key = (row.get("arm_id"), row.get("decision_id"))
            if key in found:
                raise ValueError(f"{self.run_dir}: two outcomes for arm/decision {key}")
            found[key] = row
        return found

    def _orders(self, decisions, outcomes):
        """Build every order from the selector's trade and unfilled decisions."""
        orders, seen = [], set()
        for row in decisions:
            if row.get("status") not in _ORDER_STATUSES:
                continue
            key = (row.get("arm_id"), row.get("decision_id"))
            if key in seen:
                raise ValueError(f"{self.run_dir}: two selections for arm/decision {key}")
            seen.add(key)
            orders.append(self._order(row, outcomes.get(key)))
        orphans = sorted(set(outcomes) - seen, key=str)
        if orphans:
            raise ValueError(f"{self.run_dir}: outcome for arm/decision {orphans[0]} has no "
                             "selection")
        return orders

    def _legs(self, row, where):
        """Return the decision-time ``(strikes, credit_usd)`` of an order's four condor legs."""
        legs, multiplier = row.get("legs"), row.get("multiplier")
        if (not isinstance(legs, list) or len(legs) != len(CONDOR_LEGS)
                or isinstance(multiplier, bool) or not isinstance(multiplier, int)
                or multiplier < 1):
            raise ValueError(f"{where}: needs a positive multiplier and {len(CONDOR_LEGS)} legs")
        credit, strikes = 0.0, []
        for leg, (right, sign) in zip(legs, CONDOR_LEGS):
            price = leg.get("decision_price_usd_per_share", leg.get("price_usd_per_share"))
            if (leg.get("right") != right or leg.get("side") != ("buy" if sign > 0 else "sell")
                    or not all(number_ok(v) for v in (price, leg.get("fee_usd"), leg.get("strike")))):
                raise ValueError(f"{where}: an ordered condor leg is malformed")
            credit += -sign * price * multiplier - leg["fee_usd"]
            strikes.append(leg["strike"])
        return strikes, credit, multiplier

    def _order(self, row, outcome):
        """Build one order: its reservation, priority and release date, from decision facts only."""
        where = f"{self.run_dir} arm/decision {(row.get('arm_id'), row.get('decision_id'))}"
        if row["status"] == "unfilled" and outcome is not None:
            raise ValueError(f"{where}: an unfilled selection has a settlement outcome")
        for key in ("arm_id", "decision_id", "symbol"):
            if not isinstance(row.get(key), str) or not row[key]:
                raise ValueError(f"{where}: lacks {key}")
        strikes, credit, multiplier = self._legs(row, where)
        reservation = structure_max_loss(CONDOR_LEGS, strikes, credit, multiplier)
        if not (math.isfinite(reservation) and reservation > 0 and number_ok(
                row.get("robust_value_usd"))):
            raise ValueError(f"{where}: its reservation {reservation!r} is not positive, so no "
                             "priority can be formed (or its robust value is not a number)")
        release = (outcome.get("settlement_date") if outcome is not None
                   else row.get("forecast_settlement_date", row.get("expiry")))
        if not _iso_day(row.get("quote_date")) or not _iso_day(release) or release <= row["quote_date"]:
            raise ValueError(f"{where}: needs a decision date before its settlement date")
        pnl = None if outcome is None else outcome.get("pnl_usd")
        if outcome is not None and not number_ok(pnl):
            raise ValueError(f"{where}: its outcome has no finite pnl_usd")
        return AccountOrder(row["arm_id"], row["decision_id"], row["symbol"], row["quote_date"], release,
                     reservation, row["robust_value_usd"] / reservation, row["status"], pnl)


class _Account:
    """Admit one arm's orders under the caps, chronologically, and tally the result.

    Parameters
    ----------
    caps : AdmissionCaps or None
        The caps; ``None`` admits every order (the single-trade view and the peak).
    capital_usd : float or None
        The level's capital, which ``caps.max_reserved_fraction`` limits.
    """

    def __init__(self, caps, capital_usd):
        self.caps, self.capital_usd = caps, capital_usd

    @staticmethod
    def _priority(order):
        """Sort key: higher ex-ante value per reservation first, then symbol ascending."""
        return (-order.score, order.symbol, order.decision_id)

    def _refusal(self, order, held, today):
        """Return the first cap ``order`` would break given ``held`` open orders, or ``None``."""
        caps = self.caps
        if caps is None:
            return None
        if len(held) >= caps.max_concurrent:
            return REJECTION_REASONS[0]
        if sum(o.symbol == order.symbol for o in held) >= caps.max_per_symbol:
            return REJECTION_REASONS[1]
        if today >= caps.max_per_date:
            return REJECTION_REASONS[2]
        if sum(o.reservation for o in held) + order.reservation > (
                caps.max_reserved_fraction * self.capital_usd):
            return REJECTION_REASONS[3]
        return None

    def admit(self, orders):
        """Return ``(admitted orders, rejected Counter, peak reserved USD)``.

        Parameters
        ----------
        orders : list of AccountOrder
            One arm's orders.

        Returns
        -------
        tuple
            The admitted orders, refusals by reason and the largest reservation held at once.
        """
        by_day = {}
        for order in orders:
            by_day.setdefault(order.date, []).append(order)
        held, admitted, rejected, peak = [], [], Counter(), 0.0
        for day in sorted(by_day):
            # settlement is at the close, decisions come after it: a release dated today is done
            held = [o for o in held if o.release_date > day]
            today = 0
            for order in sorted(by_day[day], key=self._priority):
                reason = self._refusal(order, held, today)
                if reason is not None:
                    rejected[reason] += 1
                    continue
                held.append(order)
                admitted.append(order)
                today += 1
                peak = max(peak, sum(o.reservation for o in held))
        return admitted, rejected, peak


class AccountStudy(LedgerStudy):
    """Admit a robust replay's orders under account caps, from decision-time facts only.

    Orders are admitted in decision-date order. On one date they are ranked by the ex-ante robust
    value per unit of reservation, then symbol ascending, and admitted while the caps hold: at
    most ``max_concurrent`` open, ``max_per_symbol`` open per underlying, ``max_per_date``
    admitted that date, and open reservations within ``max_reserved_fraction`` of the capital.
    The reservation is the decision legs' maximum loss
    (:func:`~index_options.contracts.structure_max_loss`, fees counted once). A reservation is
    released at the order's saved settlement date, before that day's decisions; an order that
    is later unfilled, or never settles, keeps its reservation to that date and earns nothing:
    nothing learned after the decision frees a slot. Capital levels are the fractions 1, 1/2 and
    1/4 of the nominal arm's unconstrained peak reservation; every arm is accounted at each.
    The output is, per arm and level, the admitted and refused counts (refusals by the first
    cap broken) and the cash-basis P&L of the admitted orders, beside an ``uncapped`` row that
    is the single-trade view. It is not a margin, mark-to-market or delivery model.

    Examples
    --------
    Account a finished replay under the frozen caps::

        study = AccountStudy()
        args = argparse.Namespace(
            run_dir="pipeline_runs/condor-replay/2026-01-01-ab12cd", max_concurrent=10,
            max_per_symbol=1, max_per_date=3, max_reserved_fraction=1.0,
            nominal_arm="nominal", evidence=EVIDENCE_ARTIFACT, select_stage="sizing",
            settle_stage="replay")
        print(study.report(args))
    """

    name = "account"
    summary = "decision-time admission of a robust replay's orders under account caps"

    @staticmethod
    def _positive_int(text):
        """Parse a positive integer command-line value."""
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
        if value < 1:
            raise argparse.ArgumentTypeError(f"{text!r} must be at least 1")
        return value

    @staticmethod
    def _positive_number(text):
        """Parse a positive finite number command-line value."""
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
        if not (math.isfinite(value) and value > 0):
            raise argparse.ArgumentTypeError(f"{text!r} must be a positive finite number")
        return value

    @classmethod
    def add_arguments(cls, parser):
        """Take the run directory, the four required caps and the run-layout names.

        Parameters
        ----------
        parser : argparse.ArgumentParser
            The ``account`` subparser.
        """
        parser.add_argument("run_dir", metavar="RUN_DIR",
                            help="a completed robust replay run directory (state ran)")
        for flag, kind, text in (
                ("--max-concurrent", cls._positive_int, "most orders open at once"),
                ("--max-per-symbol", cls._positive_int, "most open orders of one underlying"),
                ("--max-per-date", cls._positive_int, "most orders admitted on one decision date"),
                ("--max-reserved-fraction", cls._positive_number,
                 "the share of the capital level open reservations may fill")):
            parser.add_argument(flag, type=kind, required=True, help=text)
        parser.add_argument("--nominal-arm", default=NOMINAL_ARM,
                            help=f"the arm whose peak reservation sizes the capital "
                                 f"(default: {NOMINAL_ARM})")
        parser.add_argument("--evidence", default=EVIDENCE_ARTIFACT,
                            help="the run-report evidence artifact, relative to RUN_DIR")
        parser.add_argument("--select-stage", default=SELECT_STAGE,
                            help="the report stage listing the selector's decisions")
        parser.add_argument("--settle-stage", default=SETTLE_STAGE,
                            help="the report stage listing the settlement outcomes")

    @staticmethod
    def _peak(orders):
        """Return the largest total reservation open at once when every order is admitted."""
        return _Account(None, None).admit(orders)[2]

    @classmethod
    def rows(cls, run, caps, nominal_arm=NOMINAL_ARM):
        """Return one :class:`AccountRow` per arm and level, ``uncapped`` first for each arm.

        Parameters
        ----------
        run : SavedReplay
            The completed run.
        caps : AdmissionCaps
            The admission caps.
        nominal_arm : str, optional
            The arm whose unconstrained peak reservation sizes the capital levels.

        Returns
        -------
        list of AccountRow
            Arms in the run's order; per arm ``uncapped`` then the levels of
            :data:`CAPITAL_LEVELS`.

        Raises
        ------
        ValueError
            When ``nominal_arm`` has no orders in the run.
        """
        by_arm = {arm: [o for o in run.orders if o.arm_id == arm] for arm in run.arms}
        if not by_arm.get(nominal_arm):
            raise ValueError(f"the nominal arm {nominal_arm!r} has no orders in {run.run_dir}: "
                             "the capital levels have no peak to take fractions of")
        peak = cls._peak(by_arm[nominal_arm])
        levels = ((UNCAPPED, None, None), *((label, fraction, float(fraction) * peak)
                                            for label, fraction in CAPITAL_LEVELS))
        out = []
        for arm, orders in by_arm.items():
            for label, _, capital in levels:
                admitted, rejected, held = _Account(None if capital is None else caps,
                                                    capital).admit(orders)
                out.append(AccountRow(
                    arm, label, capital, len(admitted),
                    sum(o.status == "unfilled" for o in admitted), dict(rejected),
                    sum(o.pnl_usd for o in admitted if o.pnl_usd is not None), held))
        return out

    @staticmethod
    def _cells(row):
        """Return one row's printed cells."""
        money = f"{{:.{_MONEY_DECIMALS}f}}".format
        return [row.arm_id, row.level, "-" if row.capital_usd is None else money(row.capital_usd),
                str(row.admitted), str(row.unfilled), str(sum(row.rejected.values())),
                money(row.pnl_usd), money(row.peak_reserved_usd),
                *(str(row.rejected.get(reason, 0)) for reason in REJECTION_REASONS)]

    def report(self, args):
        """Return the caps line, the account table and the not-a-margin-model line.

        Parameters
        ----------
        args : argparse.Namespace
            ``run_dir``, the four caps, ``nominal_arm``, ``evidence``, ``select_stage`` and
            ``settle_stage``.

        Returns
        -------
        str
            Three blocks: the caps; the table of :data:`ACCOUNT_COLUMNS`, one row per arm and
            level; the note that this is not a margin, mark-to-market or delivery model.

        Raises
        ------
        ValueError
            When the run is refused (see :class:`SavedReplay`) or the nominal arm has no orders.
        """
        run = SavedReplay(args.run_dir, args.evidence, args.select_stage, args.settle_stage)
        caps = AdmissionCaps(args.max_concurrent, args.max_per_symbol, args.max_per_date,
                             args.max_reserved_fraction)
        rows = self.rows(run, caps, args.nominal_arm)
        facts = (f"account: {len(run.orders)} orders over {len(run.arms)} arms in {run.run_dir}; "
                 + ", ".join(f"{name}={value}" for name, value in caps._asdict().items())
                 + f"; capital = 1, 1/2, 1/4 of the {args.nominal_arm} arm's unconstrained peak "
                   "reservation")
        table = self._grid([list(ACCOUNT_COLUMNS)] + [self._cells(row) for row in rows])
        return "\n\n".join([facts, table, _ACCOUNT_NOTE])


#: The studies by command.
STUDIES = {study.name: study for study in (AllocationStudy, HedgeStudy, AccountStudy)}


def main(argv=None):
    """Run one study: print its report and return 0, or print one error line and return 1.

    Parameters
    ----------
    argv : list of str, optional
        The command line after the program name; ``sys.argv`` by default.

    Returns
    -------
    int
        ``0`` when the report was printed, ``1`` when an input was refused. A malformed
        command line exits ``2`` through :mod:`argparse`.

    Examples
    --------
    The command the module runs as::

        main(["allocate", "runs/spy-walk", "runs/qqq-walk"])
    """
    parser = argparse.ArgumentParser(
        prog="python -m index_options.ledger_studies",
        description="Read-only studies over the ledgers of finished walk-forward runs.")
    commands = parser.add_subparsers(dest="study", required=True, metavar="STUDY")
    for name, study in STUDIES.items():
        study.add_arguments(commands.add_parser(name, help=study.summary,
                                                description=study.summary))
    args = parser.parse_args(argv)
    try:
        text = STUDIES[args.study]().report(args)
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    print(text)
    return 0




class _AllQuotedOptionContext(_CDFQuoteOptionSelect):
    """Reuse the governed CDF projection with all quoted strikes."""

    def _eligible_strike(self, right, strike, spot, z):
        return True


class QuoteIndexIntegrityError(ValueError):
    """An immutable market quote index failed its run-bound verification."""


class _SQLiteQuoteView:
    """Read-only quote mapping backed by the run-local source-ordered SQLite index."""

    def __init__(self, descriptor):
        from dskit.pipeline.libs.parquet import SQLiteParquetIndex
        self.index = SQLiteParquetIndex(descriptor)

    def get(self, key, default=None):
        day, expiry, right, strike = key
        row = self.index.get({"symbol": self.symbol, "date": day, "expiration": expiry,
                              "type": right, "strike_raw": strike})
        return default if row is None else row

    def iter_for(self, day, expiry):
        yield from self.index.iter_partition(date=day, expiration=expiry)

    def verify_digest(self):
        self.index.verify_digest()

    def close(self, verify=False):
        try:
            self.index.close(verify=verify)
        except Exception as exc:
            raise QuoteIndexIntegrityError(str(exc)) from exc

    def release_memory(self):
        """Drop the connection's page cache (memory only: the index is immutable and read-only, so no row changes)."""
        connection = getattr(self.index, "connection", None)
        if connection is not None:
            connection.execute("PRAGMA shrink_memory")


def _return_freed_memory():
    """Collect cyclic garbage and hand freed heap back to the OS (memory only: no value, order or seed is touched).

    ``gc.collect`` frees cycles (a solved pyomo model and its solver interface) now rather than at the collector's next
    full pass, which in a process holding the quarter's inputs is rare. ``malloc_trim(0)`` (glibc) and
    ``malloc_zone_pressure_relief`` (macOS) return the freed pages; elsewhere, or on any failure, nothing happens.
    """
    import ctypes
    import gc

    gc.collect()
    try:
        if sys.platform.startswith("linux"):
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        elif sys.platform == "darwin":
            relief = ctypes.CDLL("/usr/lib/libSystem.B.dylib").malloc_zone_pressure_relief
            relief.argtypes, relief.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_size_t
            relief(None, 0)
    except Exception:
        pass


#: ADR-0316 Amendment 2: the logger of the run-time hedge guard (a program week whose legs all lack an iv).
_LOG = logging.getLogger(__name__)


class ParityForwards:
    """The study's one owner of a day's usable chain rows, its spot and its parity forward (hedge and exposure share it).

    Every parity forward goes through the one filter and owner, ``usable_parity_rows`` then
    ``ParityForward.from_chain(rows, spot, exclude_strikes)``.

    Parameters
    ----------
    study : WeeklyOptionPortfolioStudy
        Supplies ``_quotes``, ``_bars``, ``_by_day`` and ``params``.
    parity : dict
        ``ParityForward`` params (``parity_strikes``, ``min_pairs``, ``max_pair_spread_frac``).
    """

    def __init__(self, study, parity):
        self.study = study
        self.parity = ParityForward(dict(parity))
        self._rows = {}

    def chain(self, symbol, day, expiry):
        """Return one expiry's rows on ``day`` in the Greeks tool's shape (``right``, ``strike``, sizes, ``basis_factor``)."""
        key = (symbol, day, expiry)
        if key not in self._rows:
            quotes = self.study._quotes[symbol]
            if hasattr(quotes, "iter_for"):
                raw = list(quotes.iter_for(day, expiry))
            elif symbol in getattr(self.study, "_by_day", {}):
                raw = [r for k, r in self.study._by_day[symbol].get(day, {}).items() if k[1] == expiry]
            else:
                raw = [r for k, r in quotes.items() if k[0] == day and k[1] == expiry]
            self._rows[key] = [{"right": r["type"], "strike": float(r["strike_raw"]), "bid": r.get("bid"),
                                "ask": r.get("ask"), "iv": r.get("iv"), "bid_size": r.get("bid_size"),
                                "ask_size": r.get("ask_size"), "basis_factor": r.get("basis_factor")} for r in raw]
        return self._rows[key]

    def release(self):
        """Forget every cached chain (memory only: a later read rebuilds the same rows from the same quotes).

        The cache is keyed by session and grows by every candidate expiry of every decision day; past sessions are
        read again only by the end-of-run marks (:meth:`ReplayHedge.path`), which rebuild them.
        """
        self._rows = {}

    def spot(self, symbol, day, factor):
        """Return the underlying on ``day`` on the book's basis, or ``None``."""
        close = self.study._bars[symbol].get(day)
        return close / factor if number_ok(close) and close > 0 else None

    def forward(self, symbol, day, expiry, factor, exclude=()):
        """Return ``(forward, source)``: the parity forward of the usable rows, ``(spot, "spot")`` without a pair.

        ``(None, code)`` when the day has no spot (``no_spot``) or its chain quotes a contract twice
        (``duplicate_quote``).
        """
        spot = self.spot(symbol, day, factor)
        if spot is None:
            return None, "no_spot"
        bridge = self.study.params["bridge"]
        rows = usable_parity_rows(self.chain(symbol, day, expiry), factor, bridge["min_quote_size"],
                                  bridge["max_relative_spread"], rescale=True)
        try:
            return self.parity.from_chain(rows, spot, exclude)
        except ValueError:
            return None, ParityForward.DUPLICATE_QUOTE

    def quote(self, symbol, day, expiry, factor, right, strike):
        """Return the contract's ``{bid, ask, iv}`` on ``day`` on the book's basis, or ``None`` (no row, no usable bid/ask)."""
        row = next((r for r in self.chain(symbol, day, expiry) if r["right"] == right
                    and math.isclose(r["strike"], strike, rel_tol=1e-9)), None)
        if row is None or not (number_ok(row["bid"]) and number_ok(row["ask"])):
            return None
        return {"bid": row["bid"] / factor, "ask": row["ask"] / factor, "iv": row["iv"]}


class ReplayHedge:
    """ADR-0312 Amendment 1 S3: the hedge of a saved selection, attached to a study's fills and settlements.

    The CHILD side of the hedge (the core :class:`~dskit.pipeline.hedge_overlay.HedgeOverlay` computes no forward):
    it builds every parity forward through the one filter and owner, ``usable_parity_rows`` then
    ``ParityForward.from_chain(rows, spot, exclude_strikes)``, and supplies them as the shared ledger's
    ``hedge_forwards``. Per filled book it sizes ONE net quantity ``U_b = trunc(sum_i q_i u_i)`` from the DECISION
    session's forward delta (truncated once, here; the ledger is told not to round again), strikes it at the fill
    session's forward excluding the book's own strikes, and leaves the book unhedged, counted, when a leg has no iv,
    the hedge is unbounded above or a short hedge sits on a hard-to-borrow name. The hedged book's reserve is its
    hedged maximum loss (``structure_max_loss(..., hedge=(U_b, F_fill))``) plus a closing-cost allowance, floored by
    the overlay's margin fraction.

    Parameters
    ----------
    study : WeeklyOptionPortfolioStudy
        Supplies ``_quotes``, ``_bars``, ``params`` and ``calendar`` (a frozen replay's study is enough).
    block : dict
        The method's ``hedge`` block (``mode`` ``"replay"``, ``condition`` ``None``).
    parity : dict
        ``ParityForward`` params (``parity_strikes``, ``min_pairs``, ``max_pair_spread_frac``): child params,
        never in the block.
    mark_rule : str
        ``"parity"`` (the day's parity forward excluding the book's strikes, carry-ratio fallback flagged) or
        ``"carry_ratio"`` (every mark at ``S_t x F_fill / S_fill``: the robustness read).
    optional : bool
        ADR-0316 Amendment 1 (the hedged local search): every candidate contract is offered unhedged AND hedged
        (:meth:`widen`), the two exclusive, and only a leg the search took hedged (``hedged: True``) carries units
        at the fill and at every re-strike; a book with no hedged leg fills unhedged (``unhedged_chosen``).

    Examples
    --------
    Attach to a filled book and read the settled leg::

        hedge = ReplayHedge(study, method["hedge"], params["hedge_parity"])
        hedge.attach(filled, fill_day, charge)         # sets filled["hedge"]
        ReplayHedge.net_settle(filled["hedge"], settle_level)
    """

    MARK_RULES = ("parity", "carry_ratio")
    #: ADR-0316 Amendment 1: the status of a filled book the search chose to trade without a hedge.
    UNHEDGED = "unhedged_chosen"
    #: ADR-0316 Amendment 1: counted when the re-struck open reserve is over the shared cap and blocks an admission.
    RESERVE_OVER = "rehedge_reserve_over"

    @classmethod
    def validate_block(cls, block, parity):
        """Refuse a block this stage cannot attach (a condition), a bad block or bad parity params."""
        if not isinstance(block, dict) or block.get("mode") not in ("replay", "program"):
            raise ValueError("block_unattached: only a replay- or program-mode hedge is attached")
        if block.get("condition") is not None:
            raise ValueError("hedge_condition_unattached: the replay attaches the unconditional hedge only")
        HedgeOverlay.from_method({"hedge": block})
        problems = ParityForward.validate_params(parity) if isinstance(parity, dict) else ["parity must be a mapping"]
        if problems:
            raise ValueError("hedge_parity_invalid: " + "; ".join(problems))

    def __init__(self, study, block, parity, *, mark_rule="parity", optional=False):
        self.validate_block(block, parity)
        if mark_rule not in self.MARK_RULES:
            raise ValueError(f"mark_rule must be one of {list(self.MARK_RULES)}, got {mark_rule!r}")
        self.study, self.block, self.mark_rule = study, dict(block), mark_rule
        # ADR-0316 Amendment 1: the search decides, item by item, whether a contract is traded hedged (a leg with
        # ``hedged: True``) or not; only the hedged legs carry units.
        self.optional = bool(optional)
        self.missing = set()                                # (book id, day) marks on a carried-forward level
        self.overlay = HedgeOverlay.from_method({"hedge": self.block})
        self.forwards = ParityForwards(study, parity)
        self.parity = self.forwards.parity
        self._htb = HardToBorrowProxy({k: block[k] for k in HardToBorrowProxy._PARAMS})

    @property
    def counts(self):
        """The overlay's counters (the ``LegGreeks`` codes, ``books_<status>``, ``forward_spot``, ...)."""
        return self.overlay.counts

    def _chain(self, symbol, day, expiry):
        """Return one expiry's rows on ``day`` (the shared :class:`ParityForwards` owner's)."""
        return self.forwards.chain(symbol, day, expiry)

    def _spot(self, symbol, day, factor):
        """Return the underlying on ``day`` on the book's basis, or ``None``."""
        return self.forwards.spot(symbol, day, factor)

    def forward(self, symbol, day, expiry, factor, exclude=()):
        """Return ``(forward, source)`` (see :meth:`ParityForwards.forward`)."""
        return self.forwards.forward(symbol, day, expiry, factor, exclude)

    def _entries(self, symbol, expiry, factor, decision, forward, legs):
        """Return the overlay's per-item entries for one-contract ``legs`` (``right``, ``strike``, ``sign``) on the decision session."""
        mult = self.study.params["bridge"]["solver"]["multiplier"]
        rows = self._chain(symbol, decision, expiry)
        items = []
        for leg in legs:
            row = next((r for r in rows if r["right"] == leg["right"]
                        and math.isclose(r["strike"], leg["strike"], rel_tol=1e-9)), None)
            quote = None if row is None or not (number_ok(row["bid"]) and number_ok(row["ask"])) else {
                "bid": row["bid"] / factor, "ask": row["ask"] / factor, "iv": row["iv"]}
            items.append({"legs": ((leg["right"], leg["sign"]),), "strikes": (leg["strike"],),
                          "quotes": [quote], "expiry": expiry})
        context = {"forward": forward, "spot": self._spot(symbol, decision, factor), "day": decision,
                   "multiplier": mult}
        closes = self._htb.closes_before(self.study._bars[symbol], decision)
        if closes is None:
            self.counts["htb_unreadable"] += 1
        else:
            context["closes"] = closes
        return self.overlay.units(items, context)

    @staticmethod
    def _plain():
        """Return the entry of a contract traded WITHOUT its hedge: no units, no cost, never a reason to leave a book unhedged."""
        return {"units": 0.0, "target": 0.0, "status": "ok", "hard_to_borrow": False, "delta_f_sh": None,
                "rehedge_turnover": 0.0}

    def _book_entries(self, symbol, expiry, factor, day, forward, legs):
        """Return :meth:`_entries` for a BOOK's legs: with an optional hedge only the legs taken hedged are priced and carry units."""
        if not self.optional:
            return self._entries(symbol, expiry, factor, day, forward, legs)
        priced = iter(self._entries(symbol, expiry, factor, day, forward, [leg for leg in legs if leg.get("hedged")]))
        return [next(priced) if leg.get("hedged") else self._plain() for leg in legs]

    def _decision_book(self, book, legs):
        """Return ``(book units, None)`` from the decision session's forward delta, else ``(None, code)``."""
        symbol, expiry, factor = book["symbol"], book["expiry"], book["factor"]
        decision = book["decision_date"]
        forward, source = self.forward(symbol, decision, expiry, factor)
        if forward is None:
            return None, source
        self.counts["forward_spot"] += source != ParityForward.SOURCE_PARITY
        entries = self._book_entries(symbol, expiry, factor, decision, forward, legs)
        hedged = self.overlay.book_units(entries, [leg["quantity"] for leg in legs])
        # What the program charged: every item's own units, not their net (ADR-0312 A1 section 5).
        hedged["gross"] = math.fsum(abs(e["units"] * leg["quantity"]) for e, leg in zip(entries, legs, strict=True))
        hedged["decision_forward"] = forward
        return hedged, None

    @property
    def is_program(self):
        """Whether the block is program mode: the hedge is part of the solve, not only of the replay."""
        return self.block["mode"] == "program"

    @staticmethod
    def _exclusion_code(status):
        """Return the counter name of a candidate item excluded for ``status``."""
        return ("hard_to_borrow" if status == "hedge_hard_to_borrow" else status) + "_excluded"

    def candidates(self, groups, metadata, mult):
        """Return ``(groups, metadata, refusals, week)`` with the hedged candidate set and the hedge rewrite (program mode).

        An item with no positive finite iv (no delta), or a short hedge on a hard-to-borrow name, is REMOVED from its
        group (:meth:`restrict`; the solver takes no zero capacity) and counted (``leg_no_iv_excluded``, ``hard_to_borrow_excluded``); a group left empty is
        refused (``insufficient_eligible_legs``). The rest of each group is rewritten by :meth:`rewrite`. At ratio 0
        the hedge is inert: nothing is excluded and nothing is rewritten. The input lists are never mutated (the
        prepared groups are cached across methods).

        With an OPTIONAL hedge (ADR-0316 Amendment 1) nothing is removed: every item stays as its unhedged self and
        each item that can be hedged gains a hedged twin (:meth:`widen`), so the counters say which items have no
        hedged twin and a group without a decision forward stays, unhedged (``hedge_forward_unavailable``).
        """
        week = Counter()
        if self.block["ratio"] == 0:
            return groups, metadata, [], week
        kept_groups, kept_meta, refusals, names, htb_groups = [], [], [], set(), set()
        priced = Counter()
        for group, meta in zip(groups, metadata, strict=True):
            symbol, decision, expiry, factor = meta["symbol"], meta["decision_date"], meta["expiry"], meta["factor"]
            forward, source = self.forward(symbol, decision, expiry, factor)
            if forward is None:
                week["hedge_forward_unavailable"] += 1
                if self.optional:                               # no hedged twin can be priced: the group stays unhedged
                    kept_groups.append(group)
                    kept_meta.append(meta)
                else:
                    refusals.append({"symbol": symbol, "expiry": expiry, "reason": "hedge_" + source})
                continue
            self.counts["forward_spot"] += source != ParityForward.SOURCE_PARITY
            legs = [{"right": i["right"], "strike": i["strike"], "sign": i["sign"]} for i in meta["items"]]
            entries = self._entries(symbol, expiry, factor, decision, forward, legs)
            priced["legs"] += len(entries)
            keep = []
            for index, entry in enumerate(entries):
                if entry["status"] == "ok":
                    priced["ok"] += 1
                    keep.append(index)
                    continue
                week[self._exclusion_code(entry["status"])] += 1
                if entry["status"] == "hedge_hard_to_borrow":
                    htb_groups.add(group["id"])
                    names.add(symbol)
            if self.optional:
                group, meta, entries = self.widen(group, meta, entries, [i for i in keep if entries[i]["units"]])
            elif not keep:
                refusals.append({"symbol": symbol, "expiry": expiry, "reason": "insufficient_eligible_legs"})
                continue
            else:
                group, meta, entries = self.restrict(group, meta, entries, keep)
            group, meta = self.rewrite(group, meta, entries, forward, mult)
            kept_groups.append(group)
            kept_meta.append(meta)
        week["htb_excluded_names"], week["htb_excluded_groups"] = len(names), len(htb_groups)
        self._guard_all_no_iv(week, priced)
        week = Counter({k: v for k, v in week.items() if v})
        self.counts.update(week)
        return kept_groups, kept_meta, refusals, week

    #: ADR-0316 Amendment 2: counts a program week whose priced legs had no ``ok`` item and at least one ``leg_no_iv``.
    ALL_NO_IV = "weeks_all_legs_no_iv"

    def _guard_all_no_iv(self, week, priced):
        """Count and log, loudly, a week in which no priced leg could be hedged and some lacked an iv (ADR-0316 A2).

        The first real hedged run priced every one of its 1,716,910 legs ``leg_no_iv`` (a ``vendor`` block on the
        packet quote index, which carries no vol column) and equalled its unhedged base without a sign; such a week
        now shows in the week's ``hedge.excluded``, in the method's hedge ``counts`` (both ``weeks_all_legs_no_iv``)
        and as a log warning.
        """
        if priced["legs"] and not priced["ok"] and week["leg_no_iv_excluded"]:
            week[self.ALL_NO_IV] += 1
            _LOG.warning("HEDGE GUARD %s: none of the week's %d priced legs can be hedged and %d have no iv "
                         "(iv_source %r): no hedged candidate this week", self.ALL_NO_IV, priced["legs"],
                         week["leg_no_iv_excluded"], self.block.get("iv_source"))

    @staticmethod
    def restrict(group, meta, entries, keep):
        """Return ``(group, meta, entries)`` with only the items at positions ``keep`` (the solver takes no zero capacity).

        Every per-item column of the group is cut (``credit``, ``capacity``, each loss, reserve and linear row) and the
        exclusive pairs are re-indexed, a pair losing a member being dropped. Nothing is cut when ``keep`` is every item.
        """
        if len(keep) == len(group["capacity"]):
            return group, meta, entries
        new = {old: position for position, old in enumerate(keep)}
        cut = lambda row: [row[k] for k in keep]                                    # noqa: E731
        out = {**group, "credit": cut(group["credit"]), "capacity": cut(group["capacity"]),
               "losses": [cut(row) for row in group["losses"]],
               "exclusive": [[new[k] for k in pair] for pair in group["exclusive"] if all(k in new for k in pair)],
               "reserve_rows": [cut(row) for row in group["reserve_rows"]],
               "linear_rows": [{**row, "coefficients": cut(row["coefficients"])} for row in group["linear_rows"]]}
        return out, {**meta, "items": cut(meta["items"])}, cut(entries)

    def widen(self, group, meta, entries, hedged):
        """Return ``(group, meta, entries)`` with a HEDGED twin appended for each item at positions ``hedged`` (ADR-0316 A1).

        The first ``n`` columns are the group as it was and carry no units (the unhedged contracts, a naked short
        put included); column ``n + k`` repeats item ``hedged[k]`` with ``hedged: True`` and its entry. A contract
        and its twin are exclusive, and so is every pair the two sides of one contract already made (bought
        against sold, in each hedged and unhedged combination), so a book holds a contract once, hedged or not.
        ``meta["hedge_twins"]`` is the number of twins (they are not further candidates).
        """
        n = len(group["capacity"])
        plain = [self._plain() for _ in entries]
        if not hedged:
            return group, meta, plain
        twin = {i: n + k for k, i in enumerate(hedged)}
        col = lambda row: [*row, *(row[i] for i in hedged)]                          # noqa: E731
        pairs = [list(pair) for pair in group["exclusive"]] + [[i, twin[i]] for i in hedged]
        for a, b in group["exclusive"]:
            pairs.extend(pair for pair in ([twin.get(a), b], [a, twin.get(b)], [twin.get(a), twin.get(b)])
                         if None not in pair)
        out = {**group, "credit": col(group["credit"]), "capacity": col(group["capacity"]),
               "losses": [col(row) for row in group["losses"]], "exclusive": pairs,
               "reserve_rows": [col(row) for row in group["reserve_rows"]],
               "linear_rows": [{**row, "coefficients": col(row["coefficients"])} for row in group["linear_rows"]]}
        items = [*meta["items"], *({**meta["items"][i], "hedged": True} for i in hedged)]
        return out, {**meta, "items": items, "hedge_twins": len(hedged)}, [*plain, *(entries[i] for i in hedged)]

    def rewrite(self, group, meta, entries, reference, mult):
        """Return the hedged ``(group, meta)``: losses, reserve rows, slope row, netted floor rows and credit net of costs.

        ``entries`` carry each item's held-share ``units`` (0.0 for an excluded item); ``reference`` is the decision
        forward ``F_0``. Each item settles against the overlay's reference for its own side (``references``: ``F_0``
        for the fixed kind; the worse of ``F_0`` and the decision spot for the worse-price kind, ADR-0320). The loss
        rows go through the study's one ``_loss_row`` with the hedge, the slope row reads
        ``-s_i [call_i] - u_i / mult <= 0`` (which excludes the unhedgeable classes), the margin floor is the overlay's
        two NETTED rows at ``F_0``, and the per-item cost is the shared rule on ``|u_i|`` at the item's reference for
        both legs.
        """
        import numpy as np

        units = [e["units"] for e in entries]
        if not any(units):
            return group, meta
        ov, items, loss_row = self.overlay, meta["items"], self.study._loss_row
        references = [ov.reference({"forward": reference, "spot": meta["spot"], "units": u}) for u in units]
        hedge = (units, references)
        costs = [ov.item_cost(e, r, meta["dte"]) for e, r in zip(entries, references, strict=True)]
        credit = np.asarray(group["credit"]) - np.asarray(costs)
        reserves = [(np.asarray(loss_row(items, s, mult, hedge)) - credit).tolist()
                    for s in [0., *sorted({i["strike"] for i in items})]]
        reserves.append((-credit).tolist())
        plus, minus = ov.floor_rows(items, entries, reference)
        slope = [(-i["sign"] if i["right"] == "call" else 0.) - u / mult for i, u in zip(items, units, strict=True)]
        rewritten = {**group, "credit": credit.tolist(),
                     "losses": [loss_row(items, s, mult, hedge) for s in group["grid"]],
                     "reserve_rows": reserves + [plus, minus],
                     "linear_rows": [{"coefficients": slope, "upper": 0.}]}
        # The item's EFFECTIVE ratio h_i = -u_i / delta_f_sh,i (0 for an item the small_delta cut left unhedged): the
        # calibration values the hedged direction part with it (ADR-0313 B1), never with the block's ratio.
        ratios = [min(1.0, max(0.0, -u / e["delta_f_sh"])) if u and e.get("delta_f_sh") else 0.0
                  for u, e in zip(units, entries, strict=True)]
        program = {"units": units, "reference": reference, "references": references, "costs": costs,
                   "ratios": ratios, "margin_fraction": ov.params["margin_fraction"]}
        if ov.REBALANCES:
            program["entries"] = entries                     # ADR-0316 A1: what :meth:`path_scenarios` re-strikes
        return rewritten, {**meta, "program_hedge": program}

    def path_scenarios(self, terms, moves, weights, quiet, betas, sigma_daily, metadata):
        """Return the kelly joint scenarios of a daily re-struck hedge: each move split into seeded PATHS (ADR-0316 A1).

        The static scenarios (:meth:`WeeklyOptionPortfolioStudy._centred_scenarios`) see the entry hedge at the
        move's terminal price only. Here each modelled move, and the quiet cell, becomes ``rehedge_paths`` scenarios
        of equal weight: the market's log path is a Brownian bridge from 0 to the move's ``log(1 + move)`` with the
        basket's session vol ``sigma_daily`` (the vol the move weights were built from), one bridge per (cell, path)
        shared by every name and expiry; a name's forward follows it scaled by its beta, from the decision forward
        to the move's shocked spot ``max(0, spot (1 + beta move))`` (the terminal price of ``terms``), over the
        overlay's ``sessions(dte)``. A hedged item's profit in a path is its static profit in that move plus
        :meth:`~dskit.pipeline.hedge_overlay.DailyDeltaForwardHedge.path_excess` (the re-hedge P&L and every
        re-hedge trade's cost along the path); an unhedged item's is its static profit. Each item's deviations
        are then centred on their weighted mean as the static scenarios are: the EXPECTED re-hedge cost is
        already in the credit (``item_cost``) and re-striking a hedge has no expected P&L on a driftless path, so
        the paths add dispersion and never edge. Without a modelled move, a positive vol or a re-struck item the
        static scenarios are returned unchanged.
        """
        import numpy as np

        ov, study = self.overlay, self.study
        static = study._centred_scenarios(terms, moves, weights, quiet)
        modelled = [move for move in moves if weights[str(move)] > 0]
        hedged = [m for m in metadata if any("rehedge" in e for e in (m.get("program_hedge") or {}).get("entries", ()))]
        if not (ov.REBALANCES and modelled and hedged and number_ok(sigma_daily) and sigma_daily > 0):
            return static
        paths = ov.params["rehedge_paths"]
        cells = [(0., quiet), *((move, weights[str(move)]) for move in modelled)]
        total = quiet + sum(weights[str(move)] for move in modelled)
        bridges = {}
        excess = {m["id"]: np.zeros((len(cells), paths, len(m["items"]))) for m in hedged}
        for meta in hedged:
            program, beta, steps = meta["program_hedge"], betas[meta["symbol"]], ov.sessions(meta["dte"])
            for c, (move, _weight) in enumerate(cells):
                if (c, steps) not in bridges:
                    bridges[c, steps] = ov.bridges(steps, (c,))
                end = max(0., meta["spot"] * (1. + beta * move))
                for k, bridge in enumerate(bridges[c, steps]):
                    levels = ov.path(program["reference"], end, beta * sigma_daily, bridge)
                    excess[meta["id"]][c, k] = [ov.path_excess(e, levels, meta["dte"]) for e in program["entries"]]
        deviations = []                                     # per cell: {group id: (paths, items) profit deviation}
        for c, (move, _weight) in enumerate(cells):
            cell = {}
            for key, base in terms[0.].items():
                row = np.asarray(base) - np.asarray(terms[move][key]) if c else np.zeros(len(base))
                cell[key] = row[None, :] + (excess[key][c] if key in excess else np.zeros((paths, len(base))))
            deviations.append(cell)
        centre = {key: sum(weight * deviations[c][key].mean(axis=0) for c, (_m, weight) in enumerate(cells)) / total
                  for key in terms[0.]}
        return [{"id": f"market:{move}:path{k}", "weight": weight / paths,
                 "terms": {key: (rows[k] - centre[key]).tolist() for key, rows in deviations[c].items()
                           if c or (rows[k] - centre[key]).any()}}
                for c, (move, weight) in enumerate(cells) for k in range(paths)]

    def attach(self, book, day, charge=None):
        """Hedge a filled ``book`` (filled on ``day``) or record why not; sets ``book["hedge"]``.

        An unhedged book keeps every field it had and gains ``hedge = {"status": <code>, "units": 0}``; a hedged
        one gets its hedged ``reserve`` and ``max_loss`` (the unhedged ``option_reserve`` and
        ``unhedged_max_loss`` kept) and the leg's ``units``, ``reference`` and cost rates.
        """
        ov, study = self.overlay, self.study
        symbol, expiry, factor = book["symbol"], book["expiry"], book["factor"]
        mult = study.params["bridge"]["solver"]["multiplier"]
        legs = [leg for leg in book["legs"] if leg["quantity"]]
        record = book["hedge"] = {"status": None, "units": 0}
        if self.optional and not any(leg.get("hedged") for leg in legs):
            # ADR-0316 Amendment 1: the search took every contract of this book unhedged; it fills as it is.
            record["status"] = self.UNHEDGED
            ov.counts[BOOKS_PREFIX + self.UNHEDGED] += 1
            return
        hedged, code = self._decision_book(book, legs)
        forward, source = self.forward(symbol, day, expiry, factor, {leg["strike"] for leg in legs})
        if hedged is None or forward is None:
            record["status"] = code or source
            ov.counts[BOOKS_PREFIX + record["status"]] += 1
            return
        self.counts["forward_spot"] += source != ParityForward.SOURCE_PARITY
        # The leg's strike: the fill forward, or (ADR-0320) the worse of it and the fill spot for the book's side.
        fill_context = {"forward": forward, "spot": self._spot(symbol, day, factor)}
        reference = ov.reference({**fill_context, "units": hedged["units"]})
        signed = [(leg["right"], leg["sign"] * leg["quantity"]) for leg in legs]
        strikes = [leg["strike"] for leg in legs]
        status = ov.classify_book(hedged, signed, strikes, book["credit"], mult, reference)
        record["status"] = status
        if status != "ok" or hedged["units"] == 0:
            return
        units = hedged["units"]
        leg = ov.legs(hedged, fill_context)
        days = (date.fromisoformat(expiry) - date.fromisoformat(day)).days
        allowance = ov.costs(leg, 2.0 * reference, days)["trade_costs"]
        loss = ov.max_loss(signed, strikes, book["credit"], mult, units, reference)
        reserve = study._floor(max(0., loss, -book["credit"]), charge or study._charge({}), book["legs"], mult)
        record.update(units=units, raw=hedged["raw"], ratio=ov.params["ratio"], reference=reference,
                      reference_source=source, days=days, rounding_sh=units - hedged["raw"],
                      rates={k: ov.params[k] for k in ("hedge_fee_per_share", "hedge_half_spread_bps")},
                      closing_cost_allowance=allowance, option_reserve=book["reserve"],
                      unhedged_max_loss=book["max_loss"])
        if reference != forward:
            # ADR-0320: struck at spot, the worse price; the fill forward is kept for the carry-ratio mark fallback.
            record["forward_reference"] = forward
        if math.isinf(book["max_loss"]):
            # A book the forward leg alone makes bounded (a sold call it covers): JSON has no infinity, so the
            # option legs' reserve and loss are recorded as null with the flag (ADR-0313 I7; the replay needs it).
            record.update(option_reserve=None, unhedged_max_loss=None, unhedged_unbounded=True)
        if ov.REBALANCES:
            record["rehedges"] = []                          # ADR-0316: filled by :meth:`rehedge`, one step per trade
        if self.is_program:
            # What the program charged (every item on its own units at F_0) beside the replay's netted cost, settled later.
            record.update(program_gross_units=hedged["gross"], decision_forward=hedged["decision_forward"],
                          program_cost_usd=self._rule(record).carry_costs(
                              hedged["gross"], hedged["decision_forward"], hedged["decision_forward"], days)["trade_costs"])
        book.update(reserve=max(reserve + allowance, ov.book_floor(units, reference)), max_loss=loss)
        if ov.REBALANCES:
            record["fill_reserve"] = book["reserve"]         # what :meth:`reserve_over` measures the re-struck growth from

    def rehedge(self, books, day, charge=None):
        """Re-strike each open hedged book to ``day``'s delta (ADR-0316); a no-op for a hedge that never rebalances.

        Per book on a session strictly between its fill and its expiry: the day's MARK forward (:meth:`path`'s rule:
        the parity forward excluding the book's strikes, else the carry ratio, counted), the overlay's units for the book's legs on that session's chain, one net truncated quantity,
        and the difference traded at that forward, appended to the leg's ``rehedges`` with its one-trade cost. The
        book HOLDS its units, counted, when the day has no spot (``rehedge_held_no_forward``), a
        leg cannot be priced or a short hedge sits on a hard-to-borrow name (``rehedge_held_<status>``), or the
        re-struck book's loss would be unbounded (``rehedge_held_unbounded``). A re-struck book's ``reserve`` and
        ``max_loss`` are re-derived as :meth:`attach` derives them, on the new units and forward with the leg's P&L
        and costs to date beside the credit, so the reserve still bounds the settlement.
        """
        ov = self.overlay
        if not ov.REBALANCES:
            return
        mult = self.study.params["bridge"]["solver"]["multiplier"]
        for book in books:
            record = book.get("hedge") or {}
            if "rehedges" not in record or not book["fill_date"] < day < book["expiry"]:
                continue
            symbol, expiry, factor = book["symbol"], book["expiry"], book["factor"]
            legs = [leg for leg in book["legs"] if leg["quantity"]]
            level = self._level(book, day)
            if level is None:
                self.counts["rehedge_held_no_forward"] += 1
                continue
            forward = level[0]                               # the day's mark forward (carry-ratio when flagged)
            self.counts["rehedge_forward_carried"] += level[1]
            target = ov.book_units(self._book_entries(symbol, expiry, factor, day, forward, legs),
                                   [leg["quantity"] for leg in legs])
            if target["status"] != "ok":
                self.counts["rehedge_held_" + target["status"]] += 1
                continue
            held = record["rehedges"][-1]["units"] if record["rehedges"] else record["units"]
            units = target["units"]
            if units == held:
                continue
            signed = [(leg["right"], leg["sign"] * leg["quantity"]) for leg in legs]
            if not ov.hedgeable(signed, [leg["strike"] for leg in legs], book["credit"], mult, units, forward):
                self.counts["rehedge_held_unbounded"] += 1
                continue
            trade = units - held
            step = {"date": day, "units": units, "forward": forward, "trade": trade,
                    "cost": forward_leg_one_way_cost(record, trade, forward)}
            record["rehedges"].append(step)
            self.counts["rehedges"] += 1
            self.counts["rehedge_shares"] += abs(trade)
            credit = book["credit"] + forward_leg_rehedged_value(record, forward, day)
            loss = ov.max_loss(signed, [leg["strike"] for leg in legs], credit, mult, units, forward)
            reserve = self.study._floor(max(0., loss, -credit), charge or self.study._charge({}), book["legs"], mult)
            allowance = forward_leg_one_way_cost(record, units, 2.0 * forward)
            book.update(reserve=max(reserve + allowance, ov.book_floor(units, forward)), max_loss=loss)
            step["reserve"] = book["reserve"]                # the exact reserve after this re-strike (never capped)

    def reserve_over(self, books, limits):
        """Return why the re-struck open reserve blocks a new admission, else ``None`` (ADR-0316 Amendment 1).

        A re-strike re-derives a book's reserve exactly, so the open reserve can grow in life past what the program
        reserved. While a shared limit of ``limits`` is breached (``upper`` below zero: the open reserve exceeds
        the funding the cap allows) and the open books' re-struck reserves sum above their fill reserves, nothing
        new is admitted: the caller records the returned ``{"open_reserve", "reserve_growth", "shortfall"}`` and the
        block is counted (``rehedge_reserve_over``). Nothing is closed or resized.
        """
        if not self.overlay.REBALANCES:
            return None
        shortfall = max((-limit["upper"] for limit in limits), default=0.)
        books = list(books)
        growth = math.fsum(step["reserve"] - book["hedge"]["fill_reserve"] for book in books
                           for step in (book.get("hedge") or {}).get("rehedges", [])[-1:])
        if shortfall <= 1e-5 or growth <= 0:
            return None
        self.counts[self.RESERVE_OVER] += 1
        return {"open_reserve": math.fsum(book["reserve"] for book in books), "reserve_growth": growth,
                "shortfall": shortfall}

    def rehedge_excess(self, book, level, day=None):
        """Return what the re-hedges added to a book's fixed leg: settled at ``level``, or marked on ``day`` at ``level``."""
        record = book["hedge"]
        if not record.get("rehedges"):
            return 0.0
        if day is not None:
            return forward_leg_rehedged_value(record, level, day) - self.mark(record, level)
        fixed = self._rule(record).carry_costs(record["units"], record["reference"], level, record["days"])
        return forward_leg_rehedged_value(record, level) - (
            record["units"] * (level - record["reference"]) - fixed["trade_costs"])

    @staticmethod
    def _rule(record):
        """Return the shared cost rule for a book's recorded rates (forward borrow rate 0, owner Q9a)."""
        return forward_leg_rule(record)

    @classmethod
    def net_settle(cls, record, level):
        """Return the leg's settled P&L net of its trade costs at ``level``: ``U (level - F_fill) - carry_costs``."""
        return forward_leg_net_settle(record, level)

    @classmethod
    def mark(cls, record, forward):
        """Return the leg's marked P&L at ``forward``: ``U (F_t - F_fill)`` less the entry half of its costs."""
        entry = cls._rule(record).carry_costs(record["units"], record["reference"], record["reference"],
                                               record["days"])["trade_costs"] / 2.0
        return record["units"] * (forward - record["reference"]) - entry

    def cost_excess(self, books):
        """Return the program mode's cost against the replay's, signed, over the hedged ``books`` (settled).

        ``program_cost_excess_usd = program_cost - replay_cost`` per ADR-0312 A1 section 5: the program charges every
        item on ``|u_i| q_i`` at ``F_0`` for both legs, the replay charges the netted ``|U_b|`` at ``F_fill`` and the
        settlement level. The units effect is ``(gross - |U_b|)`` at the program's prices, the price effect
        ``|U_b| (2 F_0 - F_fill - S_settle)`` in half-spread terms; they sum to the excess.
        """
        total, units_effect, price_effect = [], [], []
        for book in books:
            record = book.get("hedge", {})
            if not record.get("units") or "program_cost_usd" not in record:
                continue
            level = self.study._bars[book["symbol"]][book["expiry"]] / book["factor"]
            rule = self._rule(record)
            replay = rule.carry_costs(record["units"], record["reference"], level, record["days"])["trade_costs"]
            net = abs(record["units"])
            per_unit = rule.carry_costs(1, record["decision_forward"], record["decision_forward"],
                                        record["days"])["trade_costs"]
            units_effect.append((record["program_gross_units"] - net) * per_unit)
            price_effect.append(net * per_unit - replay)          # |U_b| at the program's prices less the replay's
            total.append(record["program_cost_usd"] - replay)
        return {"program_cost_excess_usd": math.fsum(total), "program_cost_units_effect_usd": math.fsum(units_effect),
                "program_cost_price_effect_usd": math.fsum(price_effect), "program_cost_books": len(total)}

    def path(self, book):
        """Return ``{day: (forward, carried)}`` for each session from the fill through the day before expiry.

        ``"parity"``: the day's parity forward excluding the book's strikes, else ``S_t x F_fill / S_fill``
        flagged carried; ``"carry_ratio"``: every mark on the carry ratio. The fill day is the reference.
        """
        record = book["hedge"]
        out = {}
        for day in self.study.calendar:
            if not book["fill_date"] <= day < book["expiry"]:
                continue
            if day == book["fill_date"]:
                out[day] = (record["reference"], record["reference_source"] != ParityForward.SOURCE_PARITY)
                continue
            level = self._level(book, day)
            if level is not None:
                out[day] = level
            else:                                           # one rule, both routes: carry the last level, flagged, counted
                out[day] = (list(out.values())[-1][0], True)
                self.missing.add((book["id"], day))
        return out

    def _level(self, book, day):
        """Return ``(forward, carried)`` for a session after the fill by the mark rule, ``None`` when the day has no spot."""
        record, symbol, factor = book["hedge"], book["symbol"], book["factor"]
        if self.mark_rule == "parity":
            strikes = {leg["strike"] for leg in book["legs"] if leg["quantity"]}
            forward, source = self.forward(symbol, day, book["expiry"], factor, strikes)
            if forward is not None and source == ParityForward.SOURCE_PARITY:
                return forward, False
        spot = self._spot(symbol, day, factor)
        if spot is None:
            return None
        # the carry ratio is the FILL FORWARD's over the fill spot (a leg struck at spot, ADR-0320, keeps its forward)
        forward = record.get("forward_reference", record["reference"])
        return spot * forward / self._spot(symbol, book["fill_date"], factor), True

    def marked(self, record, forward, carried):
        """Return the leg's mark at ``forward`` and count it (and its carried flag) on the overlay's tally."""
        self.overlay.counts["hedge_marks"] += 1
        self.overlay.counts[MARK_CARRIED] += bool(carried)
        return self.mark(record, forward)

    def forward_rows(self, book, index):
        """Return the shared ledger's ``hedge_forwards`` rows for one hedged order at input position ``index``."""
        return [{"order": index, "date": day, "forward": forward, "carried": bool(carried)}
                for day, (forward, carried) in self.path(book).items()]

    def record(self):
        """Return what a result carries: the overlay's params and counts, the parity params and the mark rule."""
        out = {**self.overlay.record(), "parity": dict(self.parity.params), "mark_rule": self.mark_rule}
        if self.missing:
            out["counts"]["hedge_forward_missing"] = len(self.missing)
        return out



class GreeksExposure:
    """ADR-0313 I6 (child): the account's beta-delta and vega limit rows, from the decision session's Greeks.

    The CHILD side of the core :class:`~dskit.pipeline.option_exposure.ExposureLimits` (which computes no Greek): it
    prices every candidate item's one-contract forward delta and vega through ``LegGreeks`` on the decision session's
    parity forward (the hedge's one :class:`ParityForwards`), removes an item that cannot be priced (counted as
    ``<code>_excluded``; a group left empty is refused ``insufficient_eligible_legs``), and builds the joint rows the
    solver adds. The held side is read at the SAME decision-day Greeks over ALL open books: ``held_delta_usd`` counts
    every book (beta x (forward delta + hedge units) x forward, a book outside ``dte_edges`` included, because
    candidates outside the edges add to the delta row), the vega buckets count the in-edge books.

    Parameters
    ----------
    study : WeeklyOptionPortfolioStudy
        Supplies ``_betas``, ``_active_position`` and ``params``.
    block : dict
        The method's ``exposure_limits`` block.
    greeks : dict
        The document's ``exposure_greeks``: ``leg`` (``LegGreeks`` params but the multiplier, which is the
        bridge's) and ``parity`` (``ParityForward`` params).
    hedge : ReplayHedge or None
        The method's hedge: its parity forwards are shared, and a program-mode hedge's units enter the coefficients.
    """

    def __init__(self, study, block, greeks, hedge=None):
        self.study, self.limits = study, ExposureLimits(dict(block))
        self.greeks = LegGreeks({**greeks["leg"], "multiplier": study.params["bridge"]["solver"]["multiplier"]})
        self.forwards = hedge.forwards if hedge is not None else ParityForwards(study, greeks["parity"])
        self.program = hedge is not None and hedge.is_program
        self.counts, self.last = Counter(), {}

    @staticmethod
    def _risk(what):
        return ValueError(f"{ExposureLimits.RISK_INPUT}: {what}")

    def candidates(self, day, groups, metadata, adjusts=None):
        """Return ``(groups, metadata, refusals, week, adjusts)`` with the items that can be priced.

        ``adjusts`` (a calibration's per-item lists) are cut with the items. The per-item Greeks are kept for
        :meth:`rows`. An item cut from a group a program-mode hedge already rewrote means the two blocks priced
        differently (``block_params_disagree``).
        """
        self.last, week, refusals, kept_groups, kept_meta = {}, Counter(), [], [], []
        cut = None if adjusts is None else {}
        for group, meta in zip(groups, metadata, strict=True):
            symbol, expiry, factor = meta["symbol"], meta["expiry"], meta["factor"]
            forward, source = self.forwards.forward(symbol, day, expiry, factor)
            if forward is None:
                refusals.append({"symbol": symbol, "expiry": expiry, "reason": "exposure_" + source})
                week["exposure_forward_unavailable"] += 1
                continue
            spot = self.forwards.spot(symbol, day, factor)
            keep, rows = [], []
            for index, item in enumerate(meta["items"]):
                row, code = self.greeks.of({"right": item["right"], "strike": item["strike"], "sign": item["sign"],
                                            "quantity": 1, "expiry": expiry},
                                           self.forwards.quote(symbol, day, expiry, factor, item["right"], item["strike"]),
                                           forward, spot, day)
                if code is not None:
                    week[ReplayHedge._exclusion_code(code)] += 1
                    continue
                keep.append(index)
                rows.append({"delta_f_sh": row["delta_f_sh"], "vega_usd_per_pt": row["vega_usd_per_pt"]})
            if not keep:
                refusals.append({"symbol": symbol, "expiry": expiry, "reason": "insufficient_eligible_legs"})
                continue
            if len(keep) != len(meta["items"]) and "program_hedge" in meta:
                raise ValueError("block_params_disagree: the exposure Greeks priced an item the hedge kept differently")
            group, meta, _ = ReplayHedge.restrict(group, meta, [None] * len(meta["items"]), keep)
            kept_groups.append(group)
            kept_meta.append(meta)
            self.last[group["id"]] = {"forward": forward, "items": rows}
            if cut is not None:
                cut[group["id"]] = [adjusts[group["id"]][i] for i in keep]
        week = Counter({k: v for k, v in week.items() if v})
        self.counts.update(week)
        return kept_groups, kept_meta, refusals, week, cut

    def _held(self, day, books, betas):
        """Return ``(held, held_delta_usd, detail)`` of the open ``books`` at the decision day's Greeks.

        Raises ``exposure_risk_input`` for a book whose forward, spot or a leg's Greeks cannot be read.
        """
        total, rows = 0.0, []
        for book in books:
            legs, factor = self.study._active_position(book)
            symbol, expiry = book["symbol"], book["expiry"]
            forward, _ = self.forwards.forward(symbol, day, expiry, factor)
            spot = self.forwards.spot(symbol, day, factor)
            if forward is None or spot is None or symbol not in betas:
                raise self._risk(f"book {book['id']!r} has no forward or beta on {day}")
            sums = Counter()
            for leg in legs:
                if not leg["quantity"]:
                    continue
                row, code = self.greeks.of({**{k: leg[k] for k in ("right", "strike", "sign", "quantity")},
                                            "expiry": expiry},
                                           self.forwards.quote(symbol, day, expiry, factor, leg["right"], leg["strike"]),
                                           forward, spot, day)
                if code is not None:
                    raise self._risk(f"book {book['id']!r} leg {leg['right']} {leg['strike']}: {code}")
                for key in ("delta_sh", "delta_f_sh", "gamma_sh", "vega_usd_per_pt"):
                    sums[key] += row[key]
            units = book.get("hedge", {}).get("units", 0) if self.program else 0
            total += betas[symbol] * (sums["delta_f_sh"] + units) * forward
            rows.append({"symbol": symbol, "dte": (date.fromisoformat(expiry) - date.fromisoformat(day)).days,
                         "spot": spot, "delta_sh": sums["delta_sh"], "gamma_sh": sums["gamma_sh"],
                         "vega_usd_per_pt": sums["vega_usd_per_pt"], "status": BookGreeks.OK})
        snapshot = ExposureSnapshot({"dte_edges": self.limits.params["dte_edges"], "top_k": 1}).of(betas, rows)
        held = {"beta_delta_usd": snapshot["total"]["beta_delta_usd"],
                "vega_usd_per_pt": [b["vega_usd_per_pt"] for b in snapshot["buckets"]]}
        return held, total, {"held_ids": [b["id"] for b in books], "held_vega": held["vega_usd_per_pt"],
                             "held_delta_usd": total}

    def rows(self, day, groups, metadata, funding, books):
        """Return ``(joint rows, detail)`` for the kept candidates beside the open ``books``.

        Raises
        ------
        ValueError
            ``exposure_risk_input`` (a Greek, forward or beta cannot be read) or ``exposure_held_breach`` (the
            held exposure already exceeds a limit).
        """
        betas = self.study._betas(day, self.limits.params["beta_lookback"])["betas"]
        held, held_delta, detail = self._held(day, books, betas)
        items, units = [], {}
        for group, meta in zip(groups, metadata, strict=True):
            info = self.last[group["id"]]
            hedge_units = (meta.get("program_hedge") or {}).get("units") if self.program else None
            items.append({"id": group["id"], "symbol": meta["symbol"], "dte": meta["dte"], "forward": info["forward"],
                          "items": [{**it, **({} if hedge_units is None else {"units": hedge_units[i]})}
                                    for i, it in enumerate(info["items"])]})
            if hedge_units is not None:
                units[group["id"]] = list(hedge_units)
        rows = self.limits.rows(items, betas, funding, held, held_delta)
        return rows, {**detail, **({"units": units} if self.program else {})}


class CalibratedEdge:
    """ADR-0313 section A, child side: one method's calibrated-edge objective term from the walk's maps.

    Built once per calibrated method by the study (never by ``_prepare``, which stays feature-free and cached across
    methods). It owns, in order: the summary refusals (:meth:`_check_walk`, the walk's pins, reads and calendar),
    the exact-key map lookup (:meth:`map_for`: the decision at ``t`` reads ``maps[t]`` and nothing else), the item
    features (the SAME ``EdgeItemFeatures`` rows the walk decided on, the same side rule and the same bucket), and
    the per-item ``value_adjust`` (:meth:`candidates`): the map on the side of an option with the larger edge, its
    mirror side ``-adj``, an item with no walk row EXCLUDED and counted (``calibration_no_row_excluded``), never
    left at its raw edge. ``credit``, ``losses``, reserves and caps are never touched.

    Parameters
    ----------
    study : WeeklyOptionPortfolioStudy
        Supplies ``method_inputs`` (``edge_maps`` and ``edge_walk_summary``), ``weeks``, ``params`` and ``clocks``.
    method : dict
        The method document carrying the ``calibration`` block.

    Raises
    ------
    ValueError
        Starting with the refusal code: ``calibration_summary_incomplete``, ``calibration_walk_unsealed``,
        ``calibration_weight_cap``, ``calibration_state_unread``, ``calibration_unread``,
        ``calibration_seed_quarter``, ``calibration_walk_mismatch``, ``calibration_map_date``,
        ``calibration_affine_unread``, ``calibration_double_discount``, ``calibration_split_unsupported``.

    Examples
    --------
    Per decision week (the study does this)::

        cal = CalibratedEdge(study, method)
        if cal.week_warm(day):
            groups, metadata, excluded, week, adjusts = cal.candidates(day, groups, metadata)
    """

    #: Summary keys every calibrated method reads (``direction_params`` too with two regressors).
    SUMMARY_KEYS = ("sealed_from", "report_from", "edge_scale", "pooling", "buckets", "forecast_pins",
                    "mio_quote_values", "symbol_list_sha256", "walk_decision_dates", "reads", "integration_reads")
    #: The walk's fixed scored state: every gated forward read scores the expanding fill state.
    SCORED_STATE = "expanding_fill"
    #: Per (form, regressors): the integration read the form needs, its walk state, line and form words.
    READS = {("slope", 1): ("read2w", "forward_w", "cw_bucket", "slope"),
             ("slope", 2): ("read2b", "forward_b2", "c2w_bucket", "no_intercept")}
    NO_ROW = "calibration_no_row_excluded"

    def __init__(self, study, method):
        import hashlib
        from dskit.pipeline.edge_reliability import CalibratedObjective, ReliabilityBuckets, _Refusal

        self.study, self.method, self.block = study, method, dict(method["calibration"])
        inputs = study.method_inputs
        self.maps, self.summary = inputs["edge_maps"], inputs["edge_walk_summary"]
        self._refuse = _Refusal
        try:
            self._check_walk(hashlib, CalibratedObjective, ReliabilityBuckets)
        except _Refusal as exc:
            raise ValueError(str(exc)) from exc
        absent = [d for d in study.weeks if study._week_selected(d) and d not in self.maps]
        if absent:
            # ADR-0313 A9: a truncated or gappy stream must not read as warm-up (a cold map is PRESENT, a missing one is not).
            raise ValueError(f"calibration_map_missing: no map for decision week(s) {absent}")
        self._rows_cache = (None, None)
        self._best = {}
        #: ``(group, right, strike)`` -> the walk-row equivalent of the LAST :meth:`candidates` call (bucket, e, side, c).
        self.last = {}

    # -- the refusals -------------------------------------------------------------------------------------------

    def _need(self, code, detail):
        raise self._refuse(code, detail)

    def _check_walk(self, hashlib, CalibratedObjective, ReliabilityBuckets):
        """Run every walk refusal (ADR-0313 A9) and build the objective, the bucket rule and the item-feature seam."""
        from .edge_calibration import EdgeItemFeatures

        study, block, summary = self.study, self.block, self.summary
        regressors = block["regressors"]
        keys = (*self.SUMMARY_KEYS, *(("direction_params",) if regressors == 2 else ()))
        missing = [k for k in keys if k not in summary]
        if missing:
            self._need("calibration_summary_incomplete", f"the walk's summary lacks {missing}")
        if study.adjustments:
            self._need("calibration_split_unsupported", "a calibrated run takes no split adjustment (the walk books none)")
        sealed = summary["sealed_from"]
        if not isinstance(sealed, str) or sealed > DEVELOPMENT_SEAL:
            self._need("calibration_walk_unsealed", f"the walk's sealed_from {sealed!r} is above {DEVELOPMENT_SEAL}")
        pooling = summary["pooling"]
        if not isinstance(pooling, dict) or "weight_cap" not in pooling:
            self._need("calibration_summary_incomplete", "the walk's summary has no pooling.weight_cap")
        CalibratedObjective.check_weight_cap(pooling["weight_cap"])
        control = block.get("control", False)
        side = summary["integration_reads"].get("affine_side", {}) if isinstance(summary["integration_reads"], dict) else {}
        self.objective = CalibratedObjective(block, affine_read=side.get("verdict") == "PASS")
        self.objective.check_discount(self.method["rho"], "risk_charge" in self.method)
        if not control:
            self._check_reads(summary)
        if block["edge_scale"] != summary["edge_scale"]:
            self._need("calibration_state_unread", f"the block's edge_scale {block['edge_scale']!r} is not the walk's "
                       f"{summary['edge_scale']!r}")
        weeks = [d for d in study.weeks if study._week_selected(d)]
        early = [d for d in weeks if d < summary["report_from"]]
        if early:
            self._need("calibration_seed_quarter", f"decision weeks {early[:3]} lie before the walk's report_from "
                       f"{summary['report_from']} (its seed): a calibrated arm would be cash there")
        self._check_calendar(hashlib, weeks, sealed)
        for t, body in self.maps.items():
            if t not in study.weeks or not isinstance(body, dict) or body.get("t") != t:
                self._need("calibration_map_date", f"map {t!r} is not a decision week of the study or not its own date")
        self.buckets = ReliabilityBuckets(summary["buckets"])
        direction = summary.get("direction_params") if regressors == 2 else None
        if direction is not None:
            self._check_agreement(direction)
        self.features = EdgeItemFeatures(direction, summary["edge_scale"])

    #: The ``LegGreeks`` keys the direction part, the hedge and the exposure rows all price with.
    _LEG_KEYS = ("rate", "iv_source", "min_years", "vol_floor")

    def _check_agreement(self, direction):
        """Refuse a method whose hedge or exposure block prices the Greeks differently from the walk's direction part.

        ``block_params_disagree`` (ADR-0313 D): the walk's ``direction_params`` (the ``LegGreeks`` and
        ``ParityForward`` params its ``e_dir`` was priced with) must equal the hedge block's rate, iv source and the
        overlay's floors, with the document's ``hedge_parity``, and the document's ``exposure_greeks``.
        """
        from dskit.pipeline.hedge_overlay import DEFAULT_IV_DISAGREE_TOL, DEFAULT_MIN_YEARS, DEFAULT_VOL_FLOOR

        params = self.study.params
        mine = {k: direction.get(k) for k in self._LEG_KEYS}
        parity = {k: direction.get(k) for k in ParityForward._PARAMS}
        if direction.get("iv_source") == "mid":
            mine["iv_disagree_tol"] = direction.get("iv_disagree_tol")
        hedge, greeks = self.method.get("hedge"), params.get("exposure_greeks")
        other = []
        if hedge is not None:
            theirs = {"rate": hedge["rate"], "iv_source": hedge["iv_source"], "min_years": DEFAULT_MIN_YEARS,
                      "vol_floor": DEFAULT_VOL_FLOOR}
            if hedge["iv_source"] == "mid":
                theirs["iv_disagree_tol"] = DEFAULT_IV_DISAGREE_TOL
            other.append(("hedge", theirs, params.get("hedge_parity")))
        if greeks is not None and "exposure_limits" in self.method:
            other.append(("exposure_greeks", {k: v for k, v in greeks["leg"].items()}, greeks["parity"]))
        for name, leg, par in other:
            if leg != mine or par != parity:
                self._need("block_params_disagree", f"the walk priced its direction part with {mine} / {parity}, the "
                           f"method's {name} with {leg} / {par}")

    def _check_reads(self, summary):
        """Refuse an arm whose pinned walk did not score THIS line forward and pass (G2): state and read words."""
        block = self.block
        form, regressors = block["form"], block["regressors"]
        if block["state"] != self.SCORED_STATE:
            self._need("calibration_state_unread", f"state {block['state']!r}: the walk scores only {self.SCORED_STATE!r}")
        reads, integration = summary["reads"], summary["integration_reads"]
        if not isinstance(reads, dict) or not isinstance(integration, dict):
            self._need("calibration_summary_incomplete", "the walk's reads are not objects")
        scored = []
        if form == "affine":
            if regressors != 1 or block["line"] != "bucket":
                self._need("calibration_state_unread", "the affine form is scored for the one-regressor bucket line only")
            scored = [reads.get("read2", {})]
        else:
            if (form, regressors) not in self.READS:
                self._need("calibration_state_unread", f"form {form!r} with {regressors} regressor(s) is not scored")
            name, state, line, word = self.READS[form, regressors]
            read = integration.get(name, {})
            if (read.get("state"), read.get("line"), read.get("form")) != (state, line, word):
                self._need("calibration_state_unread", f"the walk's {name} scored {read.get('state')!r}/"
                           f"{read.get('line')!r}/{read.get('form')!r}, not {state!r}/{line!r}/{word!r}")
            scored = [read]
        verdicts = [reads.get("read1", {}).get("verdict"), reads.get("read2", {}).get("verdict"),
                    *(r.get("verdict") for r in scored)]
        if any(v != "PASS" for v in verdicts):
            self._need("calibration_unread", f"the pinned walk's gated reads are {verdicts} (read 1, read 2, and the "
                       f"form's own read): all must be PASS before an arm trades")

    def _check_calendar(self, hashlib, weeks, sealed):
        """The study's document must be the one the walk was run on (per quarter), else ``calibration_walk_mismatch``."""
        import json as json_

        study, summary = self.study, self.summary
        bridge = study.params["bridge"]
        quote = {**{k: bridge[k] for k in ("max_relative_spread", "min_quote_size", "max_abs_z")},
                 "fee_per_contract_usd": bridge["solver"]["fee_per_contract_usd"],
                 "multiplier": bridge["solver"]["multiplier"]}
        if summary["mio_quote_values"] != quote:
            self._need("calibration_walk_mismatch", f"the walk read quote values {summary['mio_quote_values']}, "
                       f"the study's are {quote}")
        symbols = hashlib.sha256(json_.dumps(study.params["symbols"]).encode()).hexdigest()
        if summary["symbol_list_sha256"] != symbols:
            self._need("calibration_walk_mismatch", "the walk's symbol list is not the study's")
        outside = [d for d in weeks if d not in set(summary["walk_decision_dates"])]
        if outside:
            self._need("calibration_walk_mismatch", f"decision weeks {outside[:3]} are not in the walk's calendar")
        tail = study.clocks["tail_end_before"] if study.clocks else None
        if tail is None or tail > sealed:
            self._need("calibration_walk_mismatch", f"the study's tail {tail!r} reaches past the walk's seal {sealed!r}")

    @classmethod
    def check_pins(cls, summary, domain, packet):
        """Refuse a walk whose forecast pins for the packet's quarter are not the document's own (``calibration_walk_mismatch``).

        ``domain`` is the study document's domain (its ``forecasts`` and ``contexts`` source bindings carry the pins);
        ``packet`` its selected packet. Called where the document is visible, at the packet's intake.
        """
        start = packet["start"]
        quarter = f"{start[:4]}Q{(int(start[5:7]) - 1) // 3 + 1}"
        pins = summary.get("forecast_pins")
        if not isinstance(pins, dict) or quarter not in pins:
            raise ValueError(f"calibration_summary_incomplete: the walk's summary has no forecast_pins for {quarter}")
        found = {}
        for role in ("forecasts", "contexts"):
            binding = domain["sources"][role]
            found[role] = binding["pin"]["files"][binding["files"]["shared"]]
        if pins[quarter] != found:
            raise ValueError(f"calibration_walk_mismatch: the walk's forecast pins for {quarter} are not the document's")

    # -- the week -----------------------------------------------------------------------------------------------

    def map_for(self, day):
        """Return the map of decision session ``day`` BY EXACT KEY, or ``None``: no other map is ever consulted."""
        return self.maps.get(day)

    def week_warm(self, day):
        """Say whether ``day`` has a warm map; a missing or cold one is a ``calibration_warmup`` week (cash)."""
        try:
            return self.objective.map_warm(self.map_for(day))
        except self._refuse as exc:
            raise ValueError(str(exc)) from exc

    def _rows(self, day):
        """Return the day's decision rows keyed ``(group, right, strike, sign)``, from the walk's own row builder."""
        if self._rows_cache[0] != day:
            rows = {(r["group"], r["right"], r["strike"], r["sign"]): r for r in self.features.rows(self.study, day)}
            self._rows_cache = (day, rows)
        return self._rows_cache[1]

    def _adjust(self, row, emap, h_i=0.0):
        """Return ``adj`` for the walk's row of one option, or ``(None, reason)``: no row, no regime, warm-up.

        ``h_i`` is the item's effective hedge ratio (two regressors only; the hedged direction part is valued at
        ``(1 - h_i) w_dir e_dir``).
        """
        from dskit.pipeline.libs.edge_walk import books_fill

        if not books_fill(row):
            return None, "no_fill_session"
        regime = emap.get("regimes", {}).get(row["name"])
        if regime is None:
            return None, "no_regime"
        bucket = self.buckets.of(row["dte"], row["abs_z"], row["spread"], regime[0])
        two = self.block["regressors"] == 2
        try:
            adj = self.objective.adjust(emap, bucket, row["name"], row["e"], row.get("e_dir") if two else None,
                                        row.get("scale"), h_i)
        except self._refuse as exc:
            raise ValueError(str(exc)) from exc
        self.last[row["group"], row["right"], row["strike"]] = {
            "bucket": bucket, "e": row["e"], "sign": row["sign"], "c": None if adj is None else row["e"] + adj,
            "h": h_i}
        return (adj, None) if adj is not None else (None, "not_warm_bucket" if row.get("e_dir", 0.0) is not None
                                                    else "no_direction_edge")

    def _best_sides(self, meta, rows):
        """Return ``{(right, strike): sign}``: the side of each option the map is applied to (the walk's side rule)."""
        from dskit.pipeline.libs.edge_walk import prefers

        options = {}
        for item in meta["items"]:
            options.setdefault((item["right"], item["strike"]), []).append(item["sign"])
        best = {}
        for key, signs in options.items():
            top = signs[0]
            for sign in signs[1:]:
                if prefers(rows[meta["id"], *key, sign], rows[meta["id"], *key, top]):
                    top = sign
            best[key] = top
        return best

    def exclude(self, day, groups, metadata):
        """Return ``(groups, metadata, refusals, week)`` without the options the walk gave no row (B2 step 2).

        An option with no walk row (no fill session, no regime, no bucket, no direction edge) has BOTH items removed
        from their group and counted; a group left empty is refused (``insufficient_eligible_legs``). The side of each
        kept option the map will be applied to is fixed here, on the pair as the walk saw it, and remembered for
        :meth:`adjust`, so a later exclusion of one side (the hedge's, the limits') cannot move the pairing.
        """
        emap, rows = self.map_for(day), self._rows(day)
        self.last = {}
        week, refusals, kept_groups, kept_meta = Counter(), [], [], []
        self._best = {}
        for group, meta in zip(groups, metadata, strict=True):
            best = self._best_sides(meta, rows)
            missing = {}
            for key, sign in best.items():
                value, reason = self._adjust(rows[meta["id"], *key, sign], emap)
                missing[key] = reason if value is None else None
                if value is None:
                    week[reason] += 1
            keep = [i for i, it in enumerate(meta["items"]) if missing[it["right"], it["strike"]] is None]
            week[self.NO_ROW] += len(meta["items"]) - len(keep)
            if not keep:
                refusals.append({"symbol": meta["symbol"], "expiry": meta["expiry"],
                                 "reason": "insufficient_eligible_legs"})
                continue
            new_group, new_meta, _ = ReplayHedge.restrict(group, meta, [None] * len(meta["items"]), keep)
            kept_groups.append(new_group)
            kept_meta.append(new_meta)
            self._best[meta["id"]] = best
        return kept_groups, kept_meta, refusals, Counter({k: v for k, v in week.items() if v})

    @staticmethod
    def ratios(meta):
        """Return the items' effective hedge ratios of a program-hedged ``meta``, else zeros."""
        return (meta.get("program_hedge") or {}).get("ratios") or [0.0] * len(meta["items"])

    def adjust(self, day, groups, metadata):
        """Return ``{group id: [adj per kept item]}`` against each group AS CONFIGURED (B2 step 5).

        Each item's option takes the map on the side fixed by :meth:`exclude`, at the item's own effective hedge
        ratio ``h_i`` (the group's ``program_hedge`` ratios; 0 when unhedged), its other side ``-adj``. ``adj`` is
        against the hedged nominal because the walk's ``e`` and ``e_dir`` are the unhedged ones the map was fitted on.
        """
        emap, rows = self.map_for(day), self._rows(day)
        adjusts = {}
        for group, meta in zip(groups, metadata, strict=True):
            best, ratios, out = self._best[meta["id"]], self.ratios(meta), []
            for item, h in zip(meta["items"], ratios, strict=True):
                key = (item["right"], item["strike"])
                value, reason = self._adjust(rows[meta["id"], *key, best[key]], emap, h)
                if value is None:
                    raise ValueError(f"calibration_no_row: an option kept by exclude has no row ({reason})")
                out.append(value if item["sign"] == best[key] else self.objective.mirror(value))
            adjusts[meta["id"]] = out
        return adjusts

    def candidates(self, day, groups, metadata):
        """Return ``(groups, metadata, refusals, week, adjusts)`` for a warm week: :meth:`exclude` then :meth:`adjust`.

        The calibration-only path (no hedge rewrite between the two steps). ``adjusts`` maps a group id to its
        per-item list, in the kept order.
        """
        groups, metadata, refusals, week = self.exclude(day, groups, metadata)
        return groups, metadata, refusals, week, self.adjust(day, groups, metadata)

    def record(self, weeks):
        """Return the result's calibration field: the resolved block, its control flag and the week counts."""
        return {"block": self.objective.params, "control": bool(self.block.get("control", False)),
                "weeks": dict(weeks), "min_warm_weeks": self.block["min_warm_weeks"],
                "counts_as_evidence": weeks.get("warm", 0) >= self.block["min_warm_weeks"]}


class EdgeWeights:
    """ADR-0318/0321/0322: optional kelly keys that reweight a local-search week's objective; absent, nothing changes.

    ``accuracy`` (``{"shrink_rows": k}``) weights each name's forecast edge by how well that name's forecasts did on
    every forecast row of the study that SETTLED strictly before the decision day (quote day, expiry and settlement
    all earlier; nothing at or after the day, nor at or after :data:`DEVELOPMENT_SEAL`, is read). The measure is the
    linear-pool weight: of the mixture ``G + w (F - G)`` between the reference ``G`` (a standard normal in the
    forecast's own ``z = ln(S_T / spot) / reference_scale``, the forecast with no view) and the forecast ``F``, the
    ``w`` with the least summed Brier score at the grid's thresholds (the CRPS integrand at the grid points). Per
    row ``a = F - G`` and ``b = H - G`` (``H`` the outcome's step); the least-squares weight is ``sum ab / sum aa``.
    The pooled (all-name) weight is shrunk toward 1 (face value) by ``k`` pseudo-rows and each name's own sums toward
    the pooled weight by ``k`` pseudo-rows, both at the pool's per-row ``aa`` (:meth:`accuracy`), then bounded to
    ``[0, 1]`` and rounded to :attr:`DIGITS` places (one value on every host). A name with no scored row takes the
    pooled value; a week with no scored row anywhere takes 1 (the forecast at face value) and refuses once that
    persists past :attr:`NO_HISTORY_GRACE_DAYS`.

    ``dte_tilt`` (``lam`` in ``(0, 1)``) multiplies a candidate's edge by ``1 - lam (1 - min(dte, L) / L)``,
    ``L`` = :attr:`DTE_LONG_END`: 1 at the long end, ``1 - lam (L - 1) / L`` at one day. Nothing is removed.

    The two multiply into one edge multiplier ``m`` per candidate group, applied as the group's ``value_adjust``
    ``(m - 1) x e`` with ``e`` its items' expected profit per contract under the forecast masses (``credit - masses .
    losses``, exactly summed), so the scorer's expected profit of every item is ``m x e``: its sign never changes and
    the losses, scenario terms, dispersion charge, reserves, caps, hedge and fills are untouched. Stage one (the
    dollar start program) is built from the same groups, so it ranks on the same weighted edge.

    ``name_spread`` (``c >= 1``) is not an edge weight: it is the one-stage program's ``utility.charge_scale``, the
    multiplier on every name's own dispersion charge (see :meth:`WeeklyOptionPortfolioStudy._method`).

    ADR-0321 ``robust_scale`` (``{"reference": spec, "robust": spec}``, two :mod:`~dskit.pipeline.libs.vol_estimators` specs
    over the same window) values each item at the LOWER of its expected profit under the forecast and under the
    forecast re-read on a narrower scale: ``reference_scale x r``, ``r = min(1, sqrt(robust / reference))`` of the
    two estimators' variances of the name's closes up to and including the decision day (the window the forecast's
    own scale reads; nothing later). The forecast CDF in ``z`` is unchanged; only its scale is, re-projected onto the
    group's own outcome grid (:meth:`scale_ratio`, :meth:`_robust_cuts`). The item's adjust gains
    ``m x min(0, e_robust - e)``: never positive, zero where ``r = 1``, so it removes edge and never creates it.

    ADR-0322 ``forward_centre`` (``true``, a hedged method) also values each item with the same forecast centred on
    the hedge's decision parity forward: ``z = ln(S_T / (g x spot)) / reference_scale``, ``g = F / S``
    (:meth:`forward_ratio`, :meth:`_forward_cuts`). The item's adjust is ``m x min(0, min(alternatives) - e)`` over
    every declared alternative (spot/robust, forward/reference, forward/robust): one non-positive cut, zero at
    ``g = 1``. Books record ``forward_cut``, the part removed beyond ``robust_cut``.
    """

    #: ADR-0322: the forward-centred worst-case edge (``true`` only; a method with a ``hedge`` block).
    FORWARD = "forward_centre"
    KEYS = ("accuracy", "dte_tilt", "name_spread", "robust_scale", FORWARD)
    #: The keys that set a candidate's edge (``name_spread`` acts on the charge instead).
    EDGE_KEYS = ("accuracy", "dte_tilt", "robust_scale", FORWARD)
    ROBUST_KEYS = frozenset({"reference", "robust"})
    ACCURACY_KEYS = frozenset({"shrink_rows"})
    #: The menu's longest days to expiry: the tilt is zero there and beyond.
    DTE_LONG_END = 60
    #: Weights and multipliers are rounded to this many decimals so a last-bit libm difference cannot move them.
    DIGITS = 9
    #: Days after the study's first forecast past which a week with no scored row refuses (``accuracy_no_history``):
    #: by then every forecast of 21 days or less quoted on the first day has settled, so an empty history is a
    #: defect, not a young quarter.
    NO_HISTORY_GRACE_DAYS = 21

    @classmethod
    def declared(cls, kelly):
        """Return whether a kelly block declares any of the keys."""
        return isinstance(kelly, dict) and any(key in kelly for key in cls.KEYS)

    @classmethod
    def valid(cls, kelly):
        """Return whether the declared keys are well formed (absent keys are valid)."""
        accuracy = kelly.get("accuracy")
        return ((accuracy is None or (isinstance(accuracy, dict) and set(accuracy) == cls.ACCURACY_KEYS
                                      and number_ok(accuracy["shrink_rows"]) and accuracy["shrink_rows"] > 0))
                and ("dte_tilt" not in kelly or (number_ok(kelly["dte_tilt"]) and 0 < kelly["dte_tilt"] < 1))
                and ("name_spread" not in kelly or (number_ok(kelly["name_spread"]) and kelly["name_spread"] >= 1))
                and ("robust_scale" not in kelly or cls._estimators(kelly["robust_scale"]) is not None)
                and (cls.FORWARD not in kelly or kelly[cls.FORWARD] is True))

    @classmethod
    def _estimators(cls, block):
        """Return the ``(reference, robust)`` estimators of a ``robust_scale`` block, or None when it is malformed.

        Both read closes only and need the same history, so the two variances are of one window.
        """
        from dskit.pipeline.libs.vol_estimators import build_estimators

        if not isinstance(block, dict) or set(block) != cls.ROBUST_KEYS:
            return None
        try:
            reference, robust = build_estimators([block["reference"], block["robust"]])
        except ValueError:
            return None
        if (reference.needs != ("close",) or robust.needs != ("close",)
                or reference.lookback_bars() != robust.lookback_bars()):
            return None
        return reference, robust

    def __init__(self, study, kelly, forwards=None):
        self.study, self.kelly = study, kelly
        self._rows = self._unscored = None
        self._ratios, self._shifts, self.cuts = {}, {}, {}
        self._robust = self._estimators(kelly["robust_scale"]) if "robust_scale" in (kelly or {}) else None
        self._forwards = None
        if self.FORWARD in (kelly or {}):
            if not isinstance(forwards, ParityForwards):
                raise ValueError(f"{self.FORWARD}_unhedged: the forward is the method's hedge's parity forward")
            self._forwards = forwards

    @staticmethod
    def _normal_cdf(z):
        return .5*(1.+math.erf(z/math.sqrt(2.)))

    def _scored_rows(self):
        """Every tradable forecast row with its settlement and its two dot products ``(settle, quote, symbol, ab, aa)``.

        A row the method could trade is one with a forecast, a selected pair and a settlement on its own expiry; an
        unfitted forecast counts unless the bridge's ``require_fitted`` is set (the week trades it otherwise, as the
        record's ``fallback`` count shows). Every other row's reason is kept in :attr:`_unscored` as
        ``(quote, settle, reason)`` so a week's record can say how many rows it could have scored and did not.
        """
        if self._rows is not None:
            return self._rows
        study, rows, unscored = self.study, [], []
        for symbol in study.params["symbols"]:
            node, bars, factors = study._nodes[symbol], study._bars[symbol], study._factors[symbol]
            z_grid, labels = node.params["z_grid"], node.params["grid_labels"]
            require_fitted = node.params.get("require_fitted") is True
            reference = [self._normal_cdf(float(z)) for z in z_grid]
            for (quote, expiry), context in sorted(study._contexts[symbol].items()):
                forecast = study._forecasts[symbol].get((quote, expiry))
                settle = context.get("settlement_date")
                scale = context.get("reference_scale")
                reason = None
                if forecast is None:
                    reason = "no_forecast"
                elif not isinstance(settle, str) or settle != expiry:
                    reason = "settlement_not_expiry"
                elif settle >= DEVELOPMENT_SEAL:
                    reason = "after_seal"
                elif study._pair(symbol, quote, expiry) is None:
                    reason = "no_pair"
                elif require_fitted and forecast.get("fitted") is not True:
                    reason = "not_fitted"
                elif quote not in bars or settle not in bars or not bars[quote] > 0 or not bars[settle] > 0:
                    reason = "missing_close"
                elif not number_ok(scale) or scale <= 0:
                    reason = "bad_scale"
                elif (quote in factors and settle in factors
                        and not math.isclose(factors[quote], factors[settle], rel_tol=1e-9)):
                    reason = "basis_change"   # the close ratio is not the forecast's outcome
                else:
                    cdf = [forecast.get(f"method_cdf_{label}") for label in labels]
                    if any(not number_ok(v) for v in cdf):
                        reason = "bad_cdf"
                if reason is not None:
                    unscored.append((quote, settle if isinstance(settle, str) else None, reason))
                    continue
                y = math.log(bars[settle]/bars[quote])/float(scale)
                a = [min(1., max(0., float(f)))-g for f, g in zip(cdf, reference)]
                b = [(1. if y <= float(z) else 0.)-g for z, g in zip(z_grid, reference)]
                rows.append((settle, quote, symbol, math.fsum(x*v for x, v in zip(a, b)), math.fsum(x*x for x in a)))
        self._rows, self._unscored = rows, unscored
        return rows

    def accuracy(self, day, symbols):
        """Return ``({symbol: weight}, record)`` from the rows settled and quoted strictly before ``day``.

        With ``n`` scored rows, sums ``S_ab``, ``S_aa`` and ``abar = S_aa / n``, the pooled weight is shrunk toward
        1 (the forecast at face value) by ``k`` pseudo-rows: ``(S_ab + k abar) / (S_aa + k abar)``; each name's own
        sums are shrunk toward the pooled value ``P`` by ``k`` pseudo-rows: ``(s_ab + k P abar) / (s_aa + k abar)``.
        Both are bounded to ``[0, 1]`` and rounded. A name with no scored row takes ``P``. With no scored row at all
        the weight is 1 and the record says ``no_history``; past :attr:`NO_HISTORY_GRACE_DAYS` after the study's
        first forecast that refuses instead, since every short-dated forecast quoted then has settled.
        """
        from datetime import date

        k = float(self.kelly["accuracy"]["shrink_rows"])
        own, pool = {}, ([], [])
        for settle, quote, symbol, ab, aa in self._scored_rows():
            if settle < day and quote < day:
                sums = own.setdefault(symbol, ([], []))
                sums[0].append(ab)
                sums[1].append(aa)
                pool[0].append(ab)
                pool[1].append(aa)
        n = len(pool[0])
        names = sorted(set(symbols))
        unscored = Counter(reason for quote, settle, reason in self._unscored
                           if quote < day and (settle is None or settle < day))
        if not n:
            first = min((q for s in self.study.params["symbols"] for q, _e in self.study._forecasts[s]), default=None)
            if (first is not None and (date.fromisoformat(day)-date.fromisoformat(first)).days
                    > self.NO_HISTORY_GRACE_DAYS):
                raise ValueError(f"accuracy_no_history: no forecast row scored before {day}, "
                                 f"{self.NO_HISTORY_GRACE_DAYS}+ days after the first forecast ({first}); "
                                 f"unscored {dict(sorted(unscored.items()))}")
            weights = {s: 1. for s in names}
            pooled = None
        else:
            s_ab, s_aa = math.fsum(pool[0]), math.fsum(pool[1])
            bar = s_aa/n
            pooled = self._bounded(s_ab+k*bar, s_aa+k*bar)
            weights = {}
            for s in names:
                ab, aa = own.get(s, ([], []))
                weights[s] = self._bounded(math.fsum(ab)+k*pooled*bar, math.fsum(aa)+k*bar)
        values = sorted(weights.values())
        record = {"shrink_rows": self.kelly["accuracy"]["shrink_rows"], "scored_rows": n, "pooled": pooled,
                  "names": len(values), "min": values[0] if values else None,
                  "median": statistics.median(values) if values else None, "max": values[-1] if values else None,
                  "fallback_pooled": sum(1 for s in names if s not in own) if n else 0,
                  "no_history": not n, "unscored": dict(sorted(unscored.items())), "weights": dict(weights)}
        return weights, record

    @classmethod
    def _bounded(cls, ab, aa):
        """The least-squares pool weight ``ab / aa`` in ``[0, 1]``; 1 when the forecast never departs from ``G``."""
        if not aa > 0:
            return 1.
        return round(min(1., max(0., ab/aa)), cls.DIGITS)

    def tilt(self, dte):
        """The days-to-expiry multiplier: ``1 - lam (1 - min(dte, L) / L)``, 1 when undeclared."""
        if "dte_tilt" not in self.kelly:
            return 1.
        span = self.DTE_LONG_END
        return 1.-float(self.kelly["dte_tilt"])*(1.-min(max(int(dte), 0), span)/span)

    def scale_ratio(self, symbol, day):
        """Return ``(r, None)``, ``r = min(1, sqrt(robust / reference))`` rounded, or ``(None, reason)``.

        The two variances are of the name's closes over the study's sessions up to and including ``day`` (the last
        return ends at the decision-day close the forecast's spot is), the estimators' own lookback of them; no bar
        after ``day`` is read. A window that is short, nonfinite or flat has no ratio (``short_history``,
        ``nonfinite_window``, ``flat_window``).
        """
        import numpy as np
        from dskit.pipeline.libs.vol_estimators import Bars

        key = (symbol, day)
        if key not in self._ratios:
            reference, robust = self._robust
            need = reference.lookback_bars()
            closes = self.study._bars[symbol]
            sessions = [d for d in self.study.history_calendar if d <= day][-need:]
            if len(sessions) < need or any(d not in closes for d in sessions):
                self._ratios[key] = (None, "short_history")
            else:
                bars = Bars(np.arange(need), 1, close=[closes[d] for d in sessions])
                full, rest = float(reference.variance(bars)[-1]), float(robust.variance(bars)[-1])
                if not (math.isfinite(full) and math.isfinite(rest)):
                    self._ratios[key] = (None, "nonfinite_window")
                elif not full > 0:
                    self._ratios[key] = (None, "flat_window")
                else:
                    self._ratios[key] = (round(min(1., math.sqrt(max(0., rest)/full)), self.DIGITS), None)
        return self._ratios[key]

    def _robust_cuts(self, day, group, meta, expected):
        """Return ``(cuts, status)``: each item's ``min(0, e_robust - e)`` per contract, and why none was taken.

        ``e_robust`` is ``credit - masses_r . losses`` with ``masses_r`` the forecast's CDF re-projected at
        ``reference_scale x r`` onto the group's grid (the node's own projection; the losses, hedge included, are the
        group's). ``status`` is None for a scaled group, ``"agree"`` at ``r = 1``, the ratio's reason when it has none,
        and ``"unprojected"`` when the projection refuses: then every item's positive edge is cut to zero, since its
        robust value cannot be stated.
        """
        zero = [0.]*len(expected)
        ratio, reason = self.scale_ratio(meta["symbol"], day)
        if ratio is None:
            return zero, reason
        if ratio >= 1.:
            return zero, "agree"
        cdf = self._cdf(day, meta)
        try:
            robust = self._valued(day, group, meta, cdf, float(meta["spot"]), ratio)
        except ValueError:
            return [-max(0., e) for e in expected], "unprojected"
        return [min(0., r-e) for e, r in zip(expected, robust, strict=True)], None

    def _cdf(self, day, meta):
        """Return the forecast's CDF on its z grid for the group's name and expiry (the node's own reading)."""
        node = self.study._nodes[meta["symbol"]]
        return node._method_cdf(self.study._forecasts[meta["symbol"]][day, meta["expiry"]], node.CDF_NOISE)[0]

    def _valued(self, day, group, meta, cdf, centre, ratio):
        """Return each item's expected profit with the forecast read around ``centre`` at ``reference_scale x ratio``.

        ``z = ln(S / centre) / scale``: the node's own projection (:meth:`_project`) onto the group's grid, the losses
        (hedge included) the group's. A refused projection raises ``ValueError``.
        """
        node = self.study._nodes[meta["symbol"]]
        scale = float(self.study._contexts[meta["symbol"]][day, meta["expiry"]]["reference_scale"])*ratio
        masses = node._project(cdf, centre, scale, group["grid"]).masses.tolist()
        return self._expected({**group, "masses": masses})

    def forward_ratio(self, meta, day):
        """Return ``(g, None)``, ``g = F / S`` rounded, or ``(None, reason)`` (ADR-0322).

        ``F`` is the hedge's decision-session parity forward of the group's expiry (its one owner,
        :meth:`ParityForwards.forward`, no strike excluded: the forward the hedge rewrite strikes against) and ``S``
        that owner's spot; both read the decision day's chain and close only. Without a usable parity pair ``F`` is
        ``S`` and ``g = 1``. Without a forward at all (``no_spot``, ``duplicate_quote``) there is no ratio.
        """
        key = (meta["symbol"], meta["expiry"], day)
        if key not in self._shifts:
            symbol, factor = meta["symbol"], meta["factor"]
            forward, source = self._forwards.forward(symbol, day, meta["expiry"], factor)
            spot = self._forwards.spot(symbol, day, factor)
            if forward is None:
                self._shifts[key] = (None, source)
            elif not (number_ok(forward) and forward > 0 and number_ok(spot) and spot > 0):
                self._shifts[key] = (None, "bad_forward")
            else:
                self._shifts[key] = (round(float(forward)/float(spot), self.DIGITS), None)
        return self._shifts[key]

    def _forward_cuts(self, day, group, meta, expected):
        """Return ``(cuts, status)``: each item's ``min(0, min(e_F, e_F,r) - e)`` per contract, and why none was taken.

        ``e_F`` is the item's value with the forecast centred on the parity forward (``z = ln(S_T / (g x spot)) /
        reference_scale``), ``e_F,r`` the same at the robust scale when ``robust_scale`` is declared and its ratio
        is below 1. ``status`` is None for a shifted group, ``"agree"`` at ``g = 1``, the ratio's reason when there
        is none, and ``"unprojected"`` when a projection refuses (every item's positive edge is then cut to zero).
        """
        zero = [0.]*len(expected)
        shift, reason = self.forward_ratio(meta, day)
        if shift is None:
            return zero, reason
        if shift == 1.:
            return zero, "agree"
        ratios = [1.]
        if self._robust is not None:
            ratio, _reason = self.scale_ratio(meta["symbol"], day)
            if ratio is not None and ratio < 1.:
                ratios.append(ratio)
        cdf = self._cdf(day, meta)
        try:
            values = [self._valued(day, group, meta, cdf, float(meta["spot"])*shift, r) for r in ratios]
        except ValueError:
            return [-max(0., e) for e in expected], "unprojected"
        return [min(0., min(v[j] for v in values)-e) for j, e in enumerate(expected)], None

    @staticmethod
    def _expected(group):
        """Return the group's expected profit per contract under its masses, exactly summed."""
        losses, masses = group["losses"], group["masses"]
        return [math.fsum([float(c), *(-float(p)*float(row[j]) for p, row in zip(masses, losses))])
                for j, c in enumerate(group["credit"])]

    def apply(self, day, configured, metadata):
        """Return ``(configured with value_adjust, the week record)``; the groups' other keys are unchanged."""
        weights, record = None, {}
        if "accuracy" in self.kelly:
            weights, record["accuracy"] = self.accuracy(day, [m["symbol"] for m in metadata])
        out, multipliers, self.cuts = [], {}, {}
        robust = None if self._robust is None else {"statuses": Counter(), "items_cut": 0, "cuts": []}
        forward = None if self._forwards is None else {"statuses": Counter(), "items_cut": 0, "cuts": [], "shifts": []}
        for group, meta in zip(configured, metadata, strict=True):
            m = (1. if weights is None else weights[meta["symbol"]])*self.tilt(meta["dte"])
            m = round(m, self.DIGITS)
            multipliers[group["id"]] = m
            expected = self._expected(group)
            if robust is None and forward is None:
                out.append({**group, "value_adjust": [(m-1.)*e for e in expected]})
                continue
            stamps, cuts = {}, None
            if robust is not None:
                cuts, status = self._robust_cuts(day, group, meta, expected)
                stamps["robust_cut"] = [m*c for c in cuts]
                robust["statuses"][status or "scaled"] += 1
                robust["items_cut"] += sum(1 for c in cuts if c < 0)
                robust["cuts"].extend(m*c for c in cuts)
            if forward is not None:
                # ADR-0322: the least of every valuation; the forward's own part is what it removed beyond the robust.
                shifted, status = self._forward_cuts(day, group, meta, expected)
                extra = shifted if cuts is None else [min(0., f-c) for f, c in zip(shifted, cuts, strict=True)]
                cuts = shifted if cuts is None else [min(c, f) for c, f in zip(cuts, shifted, strict=True)]
                stamps["forward_cut"] = [m*c for c in extra]
                forward["statuses"][status or "shifted"] += 1
                forward["items_cut"] += sum(1 for c in extra if c < 0)
                forward["cuts"].extend(m*c for c in extra)
                if status is None:
                    forward["shifts"].append(self.forward_ratio(meta, day)[0])
            self.cuts[group["id"]] = stamps
            out.append({**group, "value_adjust": [(m-1.)*e+m*c for e, c in zip(expected, cuts, strict=True)]})
        values = sorted(multipliers.values())
        record["multiplier"] = {"groups": len(values), "min": values[0] if values else None,
                                "median": statistics.median(values) if values else None,
                                "max": values[-1] if values else None}
        if "dte_tilt" in self.kelly:
            record["dte_tilt"] = {"lam": self.kelly["dte_tilt"], "long_end": self.DTE_LONG_END}
        if robust is not None:
            reference, estimator = self._robust
            statuses = robust["statuses"]
            names = sorted({m["symbol"] for m in metadata})
            record["robust_scale"] = {
                "reference": reference.label(), "robust": estimator.label(), "groups": len(out),
                "scaled": statuses["scaled"], "agree": statuses["agree"], "unprojected": statuses["unprojected"],
                "unestimated": {k: v for k, v in sorted(statuses.items())
                                if k not in ("scaled", "agree", "unprojected")},
                "items": len(robust["cuts"]), "items_cut": robust["items_cut"],
                "cut_total": math.fsum(robust["cuts"]), "cut_min": min(robust["cuts"], default=0.),
                "ratio": {s: self.scale_ratio(s, day)[0] for s in names}}
        if forward is not None:
            statuses = forward["statuses"]
            record[self.FORWARD] = {
                "groups": len(out), "shifted": statuses["shifted"], "agree": statuses["agree"],
                "unprojected": statuses["unprojected"],
                "unestimated": {k: v for k, v in sorted(statuses.items())
                                if k not in ("shifted", "agree", "unprojected")},
                "items": len(forward["cuts"]), "items_cut": forward["items_cut"],
                "cut_total": math.fsum(forward["cuts"]), "cut_min": min(forward["cuts"], default=0.),
                "ratio_min": min(forward["shifts"], default=None), "ratio_max": max(forward["shifts"], default=None)}
        return out, record, multipliers

    def stamp(self, books, metadata, quantities):
        """Stamp each selected book with ``robust_cut`` and/or ``forward_cut``: its items' cuts times its quantities.

        With both keys the two add up to the book's whole cut: ``forward_cut`` is what the forward-centred valuations
        removed beyond the robust scale's.
        """
        index = {m["id"]: i for i, m in enumerate(metadata)}
        for book in books:
            for name, cuts in self.cuts[book["id"]].items():
                book[name] = math.fsum(c*q for c, q in zip(cuts, quantities[index[book["id"]]], strict=True))


class RegimeEdgeShrink:
    """Shrink each candidate's forecast expected profit ``e_j`` by volatility regime, from this account's settled books.

    Opt-in: ``kelly.calibration = {"method": "shrink_by_regime", "window_weeks": W, "min_obs": N, "regimes":
    {"variable": "basket_vol", "edges": [..]}}``. Absent, no code here runs and every program, record and result is
    byte for byte what it was.

    **History available inside a run.** Only this method's own account: :attr:`FundedOptionAccount.closed`, the books it
    traded, filled and settled in this walk. Each book is stamped at its decision with ``calibration`` =
    ``{"expected", "regime", "week"}``: ``expected`` is the FORECAST expected profit ``sum_j e_j q_j`` of the quantities
    chosen (``e_j = credit_j - masses . losses_j``, before any edge weight or shrink), scaled by the filled fraction when
    a fill is partial; ``regime`` the volatility regime of its decision week. A book counts for a decision on ``day``
    when it settled strictly before ``day`` (``close_date < day``: the same strict cut as :class:`EdgeWeights`) and no
    more than ``window_weeks`` weeks before it. Nothing else is read: no forecast row, no book still open, no order that
    did not fill, no other method's account, no outcome of ``day`` or later. (The accuracy weight reads every
    forecast row of the study; this reads only what this method traded.)

    **The shrink.** Per regime ``r`` with ``n_r`` counted books, ``y_b`` the book's realised profit (``closed["pnl"]``,
    credit and fees and hedge included) and ``e_b`` its stamped expected profit, the shrink factor is the least-squares
    scale of realised on expected through the origin, bounded to ``[0, 1]`` and rounded to :attr:`DIGITS` places::

        lambda_r = clip(sum y_b e_b / sum e_b^2, 0, 1)      when n_r >= min_obs and sum e_b^2 > 0, else 1 (cold).

    Cold is face value, not "trade nothing": inside one run a method that traded nothing would never settle a book and
    could never leave the cold state. For the same reason a regime whose window empties (every book older than
    ``window_weeks``) is cold again, so a method shrunk to 0 re-opens at face value once its evidence ages out, and
    learns again. The residual spread ``nu_r`` (sd of ``y_b - lambda_r e_b`` over mean ``|e_b|``) is recorded, not used.

    **Where it enters.** The week's ``e_j`` only: the group's ``value_adjust`` gains ``(lambda - 1) x (e_j + adjust_j)``
    so the scorer's expected profit of every item is ``lambda x`` the (already weighted) forecast's. Its sign never
    changes; the losses, scenario terms, dispersion charge, reserves, caps, hedge and fills are untouched; stage one
    reads the same groups. A cold week (``lambda == 1``) adds nothing: its programs equal the uncalibrated method's.

    **Forecast error does NOT widen the scenario dispersion here (decision).** The 17 centred scenarios carry one basket
    factor and no name-level noise; the only name-level dispersion in the utility is the quadratic charge on payoff
    deviation, which has no slot for an error on the MEAN. Widening it would change the solver shared by every method,
    and an error independent of the basket factor needs the sampled-scenario set (critique item 1), not a patch to the
    17. The shrunk mean already scales the sizing; ``nu`` is recorded so that item can use it.

    ``regimes.variable`` is ``basket_vol``: the week's trailing daily basket volatility (``kelly.sigma_daily``, strictly
    before the decision day); ``edges`` ascending daily-vol cut points, regime ``bisect_right(edges, sigma)``; ``[]`` is
    one pooled regime.
    """

    KEY = "calibration"
    METHOD = "shrink_by_regime"
    KEYS = frozenset({"method", "window_weeks", "regimes", "min_obs"})
    REGIME_KEYS = frozenset({"variable", "edges"})
    DIGITS = 9

    @classmethod
    def declared(cls, kelly):
        """Return whether a kelly block declares the key."""
        return isinstance(kelly, dict) and cls.KEY in kelly

    @classmethod
    def valid(cls, kelly):
        """Return whether the declared block is well formed (an absent key is valid)."""
        if cls.KEY not in kelly:
            return True
        block = kelly[cls.KEY]
        if not isinstance(block, dict) or set(block) != cls.KEYS or block["method"] != cls.METHOD:
            return False
        regimes = block["regimes"]
        if (not isinstance(regimes, dict) or set(regimes) != cls.REGIME_KEYS or regimes["variable"] != "basket_vol"
                or not isinstance(regimes["edges"], list)):
            return False
        edges = regimes["edges"]
        return (type(block["window_weeks"]) is int and 1 <= block["window_weeks"] <= 520
                and type(block["min_obs"]) is int and block["min_obs"] >= 2
                and all(number_ok(e) and e > 0 for e in edges)
                and all(a < b for a, b in zip(edges, edges[1:])))

    def __init__(self, kelly):
        self.block = kelly[self.KEY]
        self.edges = [float(e) for e in self.block["regimes"]["edges"]]

    def regime(self, sigma_daily):
        """Return the regime index of a week's trailing daily basket volatility."""
        import bisect

        return bisect.bisect_right(self.edges, float(sigma_daily))

    @staticmethod
    def _filled_fraction(book):
        """The fraction of the selected quantities that filled (1 unless the fill was resized)."""
        for leg in book.get("legs", []):
            if leg.get("selected_quantity"):
                return leg["quantity"]/leg["selected_quantity"]
        return 1.

    def history(self, day, closed):
        """Return ``{regime: [(expected, realised)]}`` of the books settled in ``[day - window, day)``."""
        from datetime import date, timedelta

        start = (date.fromisoformat(day)-timedelta(weeks=self.block["window_weeks"])).isoformat()
        rows = {}
        for book in closed:
            stamp = book.get("calibration")
            if stamp is None or not start <= book["close_date"] < day:
                continue
            rows.setdefault(stamp["regime"], []).append((stamp["expected"]*self._filled_fraction(book), book["pnl"]))
        return rows

    def factors(self, day, closed):
        """Return ``{regime: {"n", "slope", "lambda", "nu", "cold"}}`` for every regime with a counted book."""
        out = {}
        for regime, rows in sorted(self.history(day, closed).items()):
            see = math.fsum(e*e for e, _y in rows)
            n = len(rows)
            slope = math.fsum(e*y for e, y in rows)/see if see > 0 else None
            cold = n < self.block["min_obs"] or slope is None
            lam = 1. if cold else round(min(1., max(0., slope)), self.DIGITS)
            mean_abs = math.fsum(abs(e) for e, _y in rows)/n
            nu = (math.sqrt(math.fsum((y-lam*e)**2 for e, y in rows)/n)/mean_abs) if mean_abs > 0 else None
            out[regime] = {"n": n, "slope": slope, "lambda": lam, "nu": nu, "cold": cold}
        return out

    #: The group's forecast expected profit per contract, exactly summed: the one owner is :class:`EdgeWeights`.
    _expected = staticmethod(EdgeWeights._expected)

    def apply(self, day, configured, metadata, closed, sigma_daily, multipliers=None):
        """Return ``(configured with the shrink, the week record, per-group multipliers or None)``.

        ``multipliers`` are the edge weights' (None when there are none); the returned map is ``m x lambda`` and is
        None when neither moves a value, so the caller's book fields are exactly as before.
        """
        regime = self.regime(sigma_daily)
        factors = self.factors(day, closed)
        current = factors.get(regime)
        lam = 1. if current is None else current["lambda"]
        record = {"method": self.METHOD, "window_weeks": self.block["window_weeks"], "min_obs": self.block["min_obs"],
                  "edges": list(self.edges), "sigma_daily": sigma_daily, "regime": regime, "lambda": lam,
                  "cold": True if current is None else current["cold"],
                  "factors": {str(r): dict(f) for r, f in factors.items()},
                  "books": sum(f["n"] for f in factors.values())}
        if lam == 1.:
            return configured, record, multipliers
        out = []
        for group in configured:
            adjust = group.get("value_adjust")
            expected = self._expected(group)
            adjust = [0.]*len(expected) if adjust is None else list(adjust)
            out.append({**group, "value_adjust": [a+(lam-1.)*(e+a) for e, a in zip(expected, adjust)]})
        merged = {meta["id"]: round((1. if multipliers is None else multipliers[meta["id"]])*lam, self.DIGITS)
                  for meta in metadata}
        return out, record, merged

    def stamp(self, books, configured, metadata, quantities, regime, day):
        """Stamp each selected book with the forecast expected profit and the regime the later weeks will read."""
        index = {m["id"]: i for i, m in enumerate(metadata)}
        for book in books:
            i = index[book["id"]]
            expected = math.fsum(e*q for e, q in zip(self._expected(configured[i]), quantities[i], strict=True))
            book["calibration"] = {"expected": expected, "regime": regime, "week": day}


#: A0010's ordered formulation ids and whole-spec digests (ADR-0297/0313).
#: The queue example and each research template are pinned to this authority by tests.
LOCKED_FORMULATION_HASHES = MappingProxyType({
    "w1_010_shock10_lp": "5df0260c24382f5687cca7a0a79c5c7dd31f18026c40565b7dd6280ba01444d2",
    "w1_003_shock10_lp": "f039c1052a70e03e1677c3a221645cf866bd63aeb542de6e78c61f27f7607dce",
    "w1_003_shock10_mad050_lp": "4cb355a1430cd91ca057ea6de25d1f1b6c38db1c229d8cfdf70a2b6e8b7db027",
    "nominal_lp": "2aafa98563258583cba3ba132e00f99f94a654aa0cdaf93d8b91456e5f02d77f",
    "w1_010z_shock10_lp": "117f2a065186e0cc05b22dce4023e9979bd2e66f168c681cc0436bf5975098b3",
    "w1_010_shock10_fine_lp": "cbd34f09cec9d5bb8dc80b4481f58d503dfd247985a852138875eb7b9874e925",
    "w1_010_component25_shock10_lp": "6971f606c5e65db85b7c00a713a22a009a5e63a8211178e4c1dd10d2fa74d50c",
    "w1_010_name25_shock10_lp": "5147dcca687ef5a3da75948e4835271d7bb6118258a632fe989277ee85aaab0d",
    "w1_010_shock05_book_lp": "d63a2e649f4cf133b3f94b44e796efe20533e6cd7d734bba44ee68f982b0840c",
})


_KELLY_SEARCH_BASE = "kelly025_top100_search_lp"
_KELLY_SEARCH_REPLAY_HEDGE = "kelly025_top100_search_replay_hedge_lp"
_KELLY_SEARCH_CAL_REPLAY_HEDGE = "kelly025_top100_search_cal_replay_hedge_lp"
_KELLY_SEARCH_BASE_SHA256 = "0b8092056012cc4d1b2cb0d3746230153172267eaf7e6d3c16c472080d5371a9"


def _is_exact_kelly_search(method, *blocks):
    base = {key: value for key, value in method.items() if key not in blocks}
    base["id"] = _KELLY_SEARCH_BASE
    return MethodBlocks.spec_hash(base) == _KELLY_SEARCH_BASE_SHA256


class _WeeklyMethodBlocks(MethodBlocks):
    """Enable the reviewed point-mean research pair in the weekly utility program."""

    def allows_kelly_calibration(self, method):
        calibration = method["calibration"]
        combined = method["id"] == _KELLY_SEARCH_CAL_REPLAY_HEDGE
        form = {"kelly025_top100_search_cal_lp": "slope",
                "kelly025_top100_search_cal_control_lp": "identity",
                _KELLY_SEARCH_CAL_REPLAY_HEDGE: "slope"}.get(method["id"])
        blocks = ("calibration", "hedge") if combined else ("calibration",)
        return (form is not None and calibration["form"] == form
                and (not combined or method.get("hedge", {}).get("mode") == "replay")
                and calibration["variant"] == "point" and calibration["regressors"] == 1
                and calibration["line"] == "bucket" and calibration["state"] == CalibratedEdge.SCORED_STATE
                and _is_exact_kelly_search(method, *blocks))


class WeeklyOptionPortfolioStudy:
    """Replay fixed portfolio methods on a bounded archive and weekly clock.

    Parameters
    ----------
    params : dict
        Explicit symbols, bridge policy, initial funds, recurring deposit and
        deposit_every_days, weekly_fraction, correlation_lookback,
        correlation_min_pairs, correlation_threshold, solver, and methods.
        Each method declares id, rho, portfolio_fraction, name_fraction and
        component_fraction (null disables correlation grouping), may declare
        component_groups ({label: [symbol, ...]}, a partition of symbols,
        ADR-0326: the component_fraction cap then reads those groups in place
        of the estimated correlation components), and may add
        two capital-charge floors the book's reserve can never fall below:
        reserve_per_contract, a nonnegative USD charge per gross contract,
        and short_notional_fraction, a nonnegative fraction of the sold
        legs' strike notional (strike x multiplier x quantity). Both default
        to 0, which keeps the terminal-loss reserve alone; they stand in for
        the margin a broker would hold against zero-loss parity books. A
        method may also declare shock, a correlation control with exactly
        moves (nonempty distinct finite nonzero fractional moves of the
        basket, each above -1; a shocked price never falls below zero), loss_fraction (0 to 1, the share of funding each shocked
        terminal loss may reach) and beta_lookback (int >= 2, trailing
        sessions for each name's beta on the equal-weight basket). Each move
        adds one joint solver row bounding the selection's terminal loss net
        of premium when every name moves beta times that fraction. An
        optional fourth key, scope "filled_account" (ADR-0278 amendment,
        research-only), adds every open book at its fill credit and the
        day's close to the same budget at the signal, and at the next-session
        fill recomputes it for the open books plus the surviving fills before
        admission: a breach declines every surviving new book. Optional
        fill_sizing (ADR-0282 Amendment 1) is "all_or_none" (the default
        when absent) or "available_size": every leg then executes k times
        its primitive share of the selection, k the largest whole multiple
        the next session's side depth shows, at most the selection's gcd;
        each method result then reports partial (ADR-0337: admitted books
        filled below their selection) beside unfilled.
        Optional method key risk_charge {"measure": "mad", "price": kappa}
        (ADR-0278 amendment, estimation risk) passes to every solver group:
        each book's objective value loses kappa times the mean absolute
        deviation of its loss under the model masses. A positive price
        records each selected book's risk_charge beside its unchanged
        expected; an absent key or kappa 0 leaves the program and record
        unchanged. Optional method key radius_scale "reference_scale" (ADR-0297)
        makes each group's W1 scale the spot times that row's reference_scale
        instead of the spot, so rho is a radius in volatility units; the
        solver, the LP screen, the certificates and the derived and recorded
        replays all read that one scale. An absent key leaves every group and
        every result unchanged. Optional method key kelly (ADR-0299) replaces
        the dollar objective by a fractional-Kelly growth objective of account
        wealth: exactly fraction (0 to 1, the Kelly fraction; the solver's
        gamma is its reciprocal, CRRA, roughly fraction times the Kelly stake),
        n_tangents (int >= 2), core (> 1, the band around the wealth that gets
        the finer tangent grid), wealth_floor (0 to 1, the share of that
        wealth no scenario's wealth may fall below: the one cut that keeps log
        wealth finite), moves and beta_lookback (the shock's own rules, on a
        finer grid of moves), cash_buffer (0 to < 1, the share of funding the
        decision's cash row leaves unused so the next session's reprice has
        room; the fill checks the whole cash rule) and gap (absolute
        and relative: the document's solver absolute_gap, relative_gap,
        mip_abs_gap and mip_rel_gap must ALL be declared and no looser, since
        the objective is dollars of growth and a 50-dollar gap certifies a
        weak week as cash), time_limit (seconds: the document's HiGHS
        solver_options time_limit must be declared and at least this, and its
        timeout_policy must be return, so a week that ends above the gap is
        skipped and listed as timeout_skipped). A name's own risk is charged at gamma x
        (sum over the name's expiries of sqrt(d) x reserve)^2 / (2 x wealth),
        d each book's own variance of profit per reserve squared from its
        forecast outcomes (no constant), so concentration, and splitting a
        name across expiries, is not free. A document holds kelly methods
        or none: a kelly method runs alone, so the locked formulations keep
        their gap.
        Such a method must declare rho 0, portfolio_fraction 1 and
        component_fraction null (or a group cap over its declared
        component_groups, never over the correlation components) and may not
        declare shock, risk_charge or radius_scale: the sizing caps are gone,
        and what remains is the cash
        rule (new reserves within funding less open reserves), an opt-in hard
        per-name cap (name_fraction below 1: each name's open and new reserve
        within that fraction of funding, at the decision and the fill; 1 adds
        no row), an opt-in declared-group cap (ADR-0326: each group's open
        and new reserve within component_fraction of funding, at the decision
        and the fill), an optional kelly cap_buffer (0 to < 1: the share of
        each name and group cap both decision programs leave unused, as
        cash_buffer does for the cash row; the fill reads the whole caps),
        the reserve rows, the capital-charge floors
        (short_notional_fraction, required at 0.2 or more, the value the
        other formulations use; reserve_per_contract, optional) and the
        defined-loss structures. The floor is applied by the one `_floor`,
        to the solver's reserve rows, the books and the ledger alike (a
        zero-reserve box or reversal hybrid is otherwise free leverage to a
        growth objective). The
        weekly budget does not apply to it. Wealth is the capital not already
        committed (funding less open reserves), so overlapping weeks do not
        stack. Each week's scenarios are the market moves and the quiet cell:
        every scenario's wealth is that capital plus every candidate's
        expected profit under its own forecast plus, in a move, every book's
        profit against its no-move profit with every name moved beta times
        the move (the shock's own terms), weighted by the probability a
        Student t (4 degrees of freedom, the basket's variance) puts on the
        move's cell of the real line; the basket's trailing daily volatility
        (beta_lookback sessions strictly before the decision) is scaled to
        the week's mean candidate DTE. A name whose window holds a nonfinite
        bar is dropped from the basket and the week's candidates (recorded as
        dropped). A week without enough strictly prior history, without a
        name with finite history, or without positive uncommitted capital,
        does not trade (kelly_risk_input). Open books enter through the cash
        rule and that wealth only. A kelly block may add max_groups (int >= 1,
        ADR-0301): after the lp screen only that many groups, the ones with
        the largest standalone relaxed value, enter the joint growth program.
        A kelly block may instead add local_search (ADR-0307; exclusive with
        max_groups and accept_uncertified): moves, adds_evaluated,
        swaps_evaluated, restarts, seed (the search's budgets, see
        kelly_local) and start {rho, shock}, the dollar program whose
        selection the search starts from. The one-stage program is never
        built: the week trades the exact-utility local optimum of
        kelly_local, uncertified. ADR-0315: local_search may declare
        multistart {top_groups, starts, climbed, pairs_evaluated, scales}
        instead of start (restarts 0): no stage one is solved; the starts
        are the program's per-group LP books, rounded and combined, and
        the best climbs (with a pair add move) trade, never below cash
        (kelly_multistart). ADR-0315 Amendment 1: multistart may add
        feasible_starts {singles, units, repair_contracts}: infeasible
        starts are repaired instead of dropped and the best single
        contracts and unit books are starts too. ADR-0315 Amendment 2: a
        kelly block may add settleable_only (true): candidates whose expiry
        has no bar or whose basis factor changes before expiry are refused
        (unsettleable_expiry) before the week is solved. The FAST variant (ADR-0307 Amendment 1)
        may add, each opt-in: stage1_time_limit (seconds > 0, stage one's
        HiGHS time limit in place of the document's), incumbent_start (bool:
        a stage one stopped at its limit WITH an incumbent starts the climb
        from that incumbent), cash_floor and repair (bools, see kelly_local).
        The joint-scenario arm (owner-approved P2 item C1): a local-search
        kelly block may add joint_scenarios {method "empirical_copula",
        scenarios, window, block, seed} (index_options.joint_scenarios):
        the scored program's 17 basket-move scenarios are replaced by
        that many sampled joint settlements, each group on an atom of its
        own forecast grid, the names tied by block-bootstrapped historical
        days strictly before the decision (read from the optional
        per-symbol input copula_bars when given, else from bars). A name
        the window cannot cover is dropped with its candidates; a history
        too short for the spec is kelly_risk_input
        (joint_insufficient_history). Absent, nothing changes.
        Opt-in record_stage1_selection (bool): the week's stage-one evidence also carries the full stage-one
        selection with the digests of the stage-one program (program_sha256) and of the selection itself, so a later
        run reuses stage one with no re-solve and no integer re-derivation; a program that differs refuses.
        Optional method key sizer (ADR-0300, exclusive with kelly) keeps the
        method's dollar program as stage 1, unchanged (its books and leg
        ratios, under every cap it declares), and sizes the selected books
        by a sample-average fractional-Kelly program (kelly_sizer): exactly
        fraction, scenarios (int, 2 to 100000 sampled joint settlements from a
        one-factor Student t copula over the names, each group's atom drawn
        from its own forecast), n_tangents, core, wealth_floor, cash_buffer
        (as the kelly block's), beta_lookback (the loadings' window),
        mean ("nominal" or "w1_worst": the mean each unit's sampled profits
        are reweighted to, by the least-relative-entropy tilt; never a shift),
        exposure ("cash_rule", or "stage1_reserve": the units' total reserve
        may not exceed the stage-1 selection's, the leverage-matched arm) and
        seed (int >= 0; hashed with the decision date; two more seeds are
        solved and recorded beside it). A
        sizer method declares no risk_charge and no filled_account shock
        scope, the short-notional floor at 0.2 or more, and a beta_lookback of
        at least correlation_min_pairs. The
        fill admits a sizer's books under the cash rule alone. A week without
        enough strictly prior history or without positive uncommitted
        capital does not trade (kelly_risk_input, the sizer record says why);
        a stage-2 solve at its time limit is timeout_skipped.
    inputs : dict
        Per-symbol forecasts, contexts, chain and bars, already bounded before
        materialization. No outcomes are passed to the optimizer.

    Examples
    --------
    Run a fixed declared comparison over previously acquired observations::

        study = WeeklyOptionPortfolioStudy(params, bounded_inputs)
        result = study.run()
    """

    _PARAMS = ("symbols", "bridge", "initial", "deposit", "deposit_every_days",
               "weekly_fraction", "correlation_lookback", "correlation_min_pairs",
               "correlation_threshold", "solver", "methods")
    _METHOD_KEYS = {"id", "rho", "portfolio_fraction", "name_fraction", "component_fraction"}
    #: ADR-0313 D: the one owner of the per-method optional blocks (``calibration``, ``hedge``, ``exposure_limits``);
    #: it validates them and names their keys, so no other code here handles a block key.
    _BLOCKS = _WeeklyMethodBlocks.standard(hedge=HedgeOverlay)
    #: ADR-0326: ``component_groups`` ({label: [symbol, ...]}, a partition of ``symbols``) declares the groups the
    #: ``component_fraction`` cap reads in place of the correlation components (:meth:`_declared_components`); it needs
    #: that cap (``component_groups_unused``). Absent, the components are estimated as before, byte for byte.
    _COMPONENT_GROUPS = "component_groups"
    _PLAIN_OPTIONAL_METHOD_KEYS = frozenset({"reserve_per_contract", "short_notional_fraction", "shock", "risk_charge",
                                             "radius_scale", "kelly", "sizer", _COMPONENT_GROUPS})
    _OPTIONAL_METHOD_KEYS = _PLAIN_OPTIONAL_METHOD_KEYS | frozenset(_BLOCKS.keys())
    _RADIUS_SCALE = "reference_scale"
    _CHARGE_KEYS = ("reserve_per_contract", "short_notional_fraction")
    _SHOCK_KEYS = {"moves", "loss_fraction", "beta_lookback"}
    _KELLY_KEYS = {"fraction", "n_tangents", "core", "wealth_floor", "moves", "beta_lookback", "cash_buffer",
                   "gap", "time_limit"}
    #: An optional kelly key (ADR-0301): ``max_groups`` keeps, of the ``lp`` screen's survivors, only that many with
    #: the largest standalone relaxed value before the joint growth program is built (the solver's group_screen_keep).
    _KELLY_OPTIONAL_KEYS = {"max_groups", "accept_uncertified", "search", "warm_start", "local_search",
                            "settleable_only", "risk", CloseCandidates.KEY, *EdgeWeights.KEYS, "calibration"}
    #: ADR-0319: ``risk`` ({cvar: {alpha, weight}, concentration: {by, weight, power}, replace_name_charge}) prices the
    #: tail loss and the reserve concentration inside the local search's objective
    #: (:meth:`~index_options.kelly_local.KellyLocalSearch.validate_risk`). It needs a ``local_search`` (the climb is
    #: what scores it) and is handed to the search as its ``risk`` option; absent, nothing changes, byte for byte.
    #: ADR-0318: ``accuracy``, ``dte_tilt``, ``name_spread``, ``robust_scale`` and ``forward_centre``
    #: (:class:`EdgeWeights`) are declared only on a stage-one local-search method (ADR-0307, not the multi-start)
    #: without a calibration block; absent, nothing changes.
    #: The joint-scenario arm (owner-approved P2 item C1, ``index_options.joint_scenarios``): ``joint_scenarios``
    #: replaces the 17 basket-move scenarios of the scored one-stage program by ``scenarios`` sampled joint
    #: settlements (an empirical copula over the forecast marginals); only beside ``local_search`` (the program is
    #: scored, never built), never with a daily re-struck hedge. Absent, every week is unchanged byte for byte.
    _JOINT_SCENARIOS = "joint_scenarios"
    _KELLY_OPTIONAL_KEYS = _KELLY_OPTIONAL_KEYS | {_JOINT_SCENARIOS}
    #: The optional per-symbol input the copula may read its history from (rows ``{symbol, date, close}``, every date
    #: before the last entry): a longer point-in-time daily-bars source than the study's own ``bars`` slice. Absent,
    #: the copula reads the study's ``bars`` over its history calendar.
    COPULA_BARS = "copula_bars"
    _JOINT_SHORT = "joint_insufficient_history"
    #: ADR-0315 Amendment 2: ``settleable_only`` (only ``true``) drops, before anything else reads the week, every
    #: candidate whose book could not be carried to its expiry on the decision's basis (:meth:`_settleable`); each is
    #: refused ``unsettleable_expiry``. Absent means the candidate set is untouched, byte for byte.
    _UNSETTLEABLE = "unsettleable_expiry"
    #: ADR-0320: ``short_call_above_exercise`` (only ``true``) never sells an American call at or below its exercise
    #: value: per method, before the hedge reads the week, every short-call item whose decision bid is at or below
    #: ``max(spot - strike, 0)`` is cut from its group (a group left empty is refused ``short_call_at_exercise``; the
    #: week records how many items were cut under the key's name), and the fill rejects an order whose short call's
    #: fill bid is at or below the fill spot's intrinsic, with the same code. Absent, nothing changes, byte for byte.
    _ABOVE_EXERCISE = "short_call_above_exercise"
    _AT_EXERCISE = "short_call_at_exercise"
    #: Float order, not a threshold: ``(bid + ask) / 2 - (ask - bid) / 2`` may land an ulp above the bid.
    _EXERCISE_FLOAT_ORDER = 1e-9
    #: ADR-0323: ``short_not_in_the_money`` (only ``true``) never sells an option in the money (a stock substitute):
    #: per method, right after the exercise cut and before the hedge reads the week, every item that sells a put struck
    #: above, or a call struck below, the group's decision ``spot`` is cut (at the money is kept; a group left empty is
    #: refused ``short_in_the_money``; the week records how many items were cut under the key's name), and the fill
    #: rejects an order that sells one in the money at the fill spot, with the same code. Absent, nothing changes.
    _NOT_IN_THE_MONEY = "short_not_in_the_money"
    _IN_THE_MONEY = "short_in_the_money"
    #: ADR-0324: ``premium_cover`` (beta, a finite number >= 0) adds one linear row to every option group after every
    #: candidate cut and the hedge rewrite: per book (one name and expiry), premium paid for bought options (with
    #: their fees) is at most beta x the premium received for sold ones (net of their fees), at decision prices; the
    #: stock hedge is outside it. Stage one and the local search read it as any group row; the fill rejects a book
    #: whose fill prices break it (``premium_uncovered``). Absent, nothing changes, byte for byte.
    _PREMIUM_COVER = "premium_cover"
    _PREMIUM_UNCOVERED = "premium_uncovered"
    #: ADR-0325: ``credit_floor`` (rho, 0 < rho < 1) adds, beside the cover row, one linear row per kink (0 and every
    #: strike) to every option group: per book, the net option credit (the record's ``decision_credit``) is at least
    #: rho x the book's worst-case loss (``structure_max_loss`` on that credit, hedged by the program's units; hedge
    #: costs outside), at decision prices. A net-debit book fails at any rho. The fill rejects a book whose filled
    #: ``credit`` is under rho x its filled ``max_loss`` (``credit_below_floor``). Absent, nothing changes, byte for byte.
    _CREDIT_FLOOR = "credit_floor"
    _BELOW_FLOOR = "credit_below_floor"
    #: ADR-0326: ``cap_buffer`` (b, 0 <= b < 1, beside a name cap below 1 or a group cap) keeps (1 - b) of every name
    #: and group cap in both decision programs (stage one and the scored program), as ``cash_buffer`` does for the cash
    #: row, so the next session's reprice has room under the fill's whole caps (:meth:`_limits`); the fill and the
    #: existing-breach rule read the whole caps; the week records it under ``kelly``. Absent, nothing changes.
    _CAP_BUFFER = "cap_buffer"
    _KELLY_OPTIONAL_KEYS = _KELLY_OPTIONAL_KEYS | {_ABOVE_EXERCISE, _NOT_IN_THE_MONEY, _PREMIUM_COVER, _CREDIT_FLOOR,
                                                   _CAP_BUFFER}
    #: ADR-0302: ``search`` ({iterations, neighbourhood, node_limit, seed}) runs the relax_fix strategy's deterministic
    #: incumbent local search (the solver's ``utility_search``); ``warm_start`` ({node_limit}) certifies a week the
    #: action limit would decline from its complete incumbent under that node budget (``utility_warm_start``). Each
    #: writes its record (``kelly.search``, ``kelly.warm_start``) only when declared.
    _KELLY_STRATEGY_KEYS = ("search", "warm_start")
    #: ADR-0307: ``local_search`` climbs the one-stage program's exact objective without solving or building it, so the
    #: keys that steer that program's solve or certify its incumbent have nothing to act on (``search``, ``warm_start``
    #: and ``outer_approx`` are the same family, refused by name here so a later merge cannot combine them silently).
    _LOCAL_SEARCH_EXCLUDES = ("max_groups", "accept_uncertified", "search", "warm_start", "outer_approx")
    #: The dollar program the local search starts from: the sized arms' stage 1, declared inside the block because the
    #: kelly method itself carries rho 0 and no shock (the utility program refuses a radius).
    _LOCAL_START_KEYS = {"rho", "shock"}
    #: The start block's one optional key: ``warm`` ("none", the default and the same as absent, or "previous_week" /
    #: "previous_climb") offers stage one's MIP the previous decision week's stage-one selection (or its climb's
    #: picks) mapped by contract as a feasible start. Absent, stage one starts from cash exactly as before.
    _LOCAL_START_WARM = ("none", "previous_week", "previous_climb")
    #: Opt-in keys of the start block (ADR-0302 relax-and-fix for stage one): ``strategy`` ("milp", the default and what
    #: an absent key means, or "relax_fix": the dollar program's LP relaxation, then the integer program on its
    #: support, :meth:`TransportPortfolioSolve._solve_dollar_relax_fix`) and ``search`` (relax_fix only: the seeded
    #: neighbourhood search's {iterations, neighbourhood, node_limit, seed}). Absent, the week is solved and recorded
    #: exactly as before.
    _LOCAL_START_OPTIONAL = {"strategy", "search"}
    _LOCAL_START_STRATEGIES = ("milp", "relax_fix")
    #: ADR-0307 Amendment 1 (the FAST variant): opt-in keys of the block that steer stage one, read here and never
    #: handed to the search (``cash_floor`` and ``repair`` are the search's own, ``KellyLocalSearch.OPTION_KEYS``).
    _LOCAL_STAGE1_KEYS = ("stage1_time_limit", "incumbent_start")
    #: Opt-in record key of the block (bool): it changes what a week's evidence CARRIES, never a decision, so it is
    #: read here and never handed to the search or to a stage-one key.
    _LOCAL_RECORD_KEYS = ("record_stage1_selection",)
    #: ``accept_uncertified`` (ADR-0301 amendment): a week whose certification the relax_fix strategy DECLINED (a support
    #: incumbent exists, too many actions stayed free to certify within the limit) trades that incumbent instead of
    #: skipping; the gap to the relaxation's bound is recorded (``kelly.uncertified``). A failed relaxation still skips.
    _KELLY_GAP_KEYS = {"absolute", "relative"}
    #: The select-then-size Kelly method (ADR-0300): the method's own dollar keys select the books (stage 1, the
    #: locked formulation unchanged) and ``sizer`` sizes them by a sample-average CRRA program over sampled joint
    #: settlements (stage 2, ``kelly_sizer``). ``mean`` names what each unit's scenario profits are recentred to:
    #: the forecast's expected profit (``nominal``) or the W1-worst expected profit at the method's own radius
    #: (``w1_worst``, the stage-1 valuation, so a selected book never sizes on a negative mean).
    _SIZER_KEYS = {"fraction", "scenarios", "n_tangents", "core", "wealth_floor", "cash_buffer", "beta_lookback",
                   "mean", "seed", "exposure", "factors", "loadings", "shrink"}
    _SIZER_MEANS = ("nominal", "w1_worst")
    #: The copula's factors (ADR-0300 amendment): the market alone, or the market plus one factor per correlation
    #: component (the study's own ``_components``), loaded by the members' residual equicorrelation.
    _SIZER_FACTORS = ("market", "market_component")
    #: The loadings' window: the trailing ``beta_lookback`` sessions, or the larger of those and the last
    #: :attr:`_SIZER_STRESS_LOOKBACK` sessions, name by name (a correlation that jumps within the quarter is seen).
    _SIZER_LOADINGS = ("trailing", "stressed")
    _SIZER_STRESS_LOOKBACK = 20
    #: What bounds the units' total reserve in stage 2: the cash rule alone, or also the stage-1 selection's own total
    #: reserve (the leverage-matched arm: the sizer may only reallocate what the dollar program would have committed).
    _SIZER_EXPOSURES = ("cash_rule", "stage1_reserve")
    #: Two more seeds whose counts are recorded beside the traded seed's (a record only: how much the sample moves the stake).
    _SIZER_ALTERNATE_SEEDS = 2
    #: The least share of the scenarios the tilt may concentrate the weight on (``effective_scenarios / scenarios``): a tilt
    #: below it, or one that missed its targets, is not sized on; the week sizes on the untilted sample and says so.
    _SIZER_MIN_EFFECTIVE_SHARE = .1
    #: The most sampled scenarios a sizer may declare: a cap on the stage-2 program's rows, not a tractability claim.
    _SIZER_SCENARIO_CEILING = 100000
    #: The sizer's week-level outcomes beside ``sized``: none trades, and the record names which.
    _SIZER_HOLDS = ("insufficient_history", "nonpositive_capital")
    #: Degrees of freedom of the Student t that prices the market-move cells (ADR-0299): one fixed constant, the heavy
    #: tail a normal law lacks, the lowest with a finite variance to match the basket's.
    _KELLY_TAIL_DF = 4
    #: What a kelly method may not also declare: every sizing cap, and the dollar-objective controls.
    _KELLY_EXCLUDES = ("shock", "risk_charge", "radius_scale")
    #: The least ``short_notional_fraction`` a kelly method must declare, the value the other formulations use: without
    #: the margin a zero-reserve box or reversal hybrid is free leverage to a growth objective (ADR-0299 audit).
    KELLY_SHORT_NOTIONAL_FLOOR = .2
    _KELLY_RISK_INPUT = "kelly_risk_input"
    _FILLED_ACCOUNT = "filled_account"
    #: ``locked_method_ids`` (ADR-0313 D): the ids that may carry no block; required beside any block.
    #: ``decision_weeks`` (ADR-0313 M1/G5): exactly one decision date; every other week is ``week_not_selected``.
    #: ``hedge_parity`` (ADR-0312 A1 section 6): the child's ``ParityForward`` params for the hedge's decision, fill and mark
    #: forwards (the overlay block carries none); required exactly when a method carries a ``hedge`` block.
    #: ``exposure_greeks`` (ADR-0313 I6): ``{"leg": LegGreeks params but the multiplier, "parity": ParityForward params}``, required
    #: exactly when a method carries ``exposure_limits``; a hedged method must price the same (``block_params_disagree``).
    _OPTIONAL_PARAMS = ("fill_sizing", "locked_method_ids", "decision_weeks", "decision_dates",
                        "require_fill_before_expiry", "hedge_parity", "exposure_greeks")
    _WEEK_NOT_SELECTED = "week_not_selected"
    _FILL_SIZINGS = ("all_or_none", "available_size")
    _AVAILABLE_SIZE = "available_size"
    #: Optional decision_dates replaces the weekly entry calendar; fills, marks and settlements stay daily.
    #: Optional require_fill_before_expiry excludes contracts expiring by the next known session before preparation.
    #: It requires explicit clocks when constructing a study; absent/false preserves the historical menu.
    #: Shared prepared-week cache (ADR-0307 Amendment 2): the namespaces under ``cache_root`` and their byte bounds.
    PREPARED_CACHE = "mio-prepared-week"
    SCREEN_CACHE = "transport-lp-screen"
    PREPARED_CACHE_MAX_BYTES = 16 << 30
    SCREEN_CACHE_MAX_BYTES = 1 << 30
    #: Setting this environment variable to ``off`` disables both caches in every study (a run then recomputes all).
    CACHE_SWITCH = "DSKIT_MIO_VALUE_CACHE"

    def __init__(self, params, inputs, *, adjustments=None, method_inputs=None, cache_root=None, cache_log=None):
        """Bind the study's inputs; ``cache_root`` (absolute) enables the shared prepared-week and LP-screen caches.

        The caches only ever return what this code would recompute from the same inputs (see :meth:`_prepare`); a
        miss, a mismatch or a refused entry recomputes. ``cache_log`` receives one warning per refused entry.
        """
        import copy
        import os
        from datetime import date
        from dskit.pipeline.libs.option_ledger import StandardSplitAdjustment

        self.validate_configuration(params)
        self.params = copy.deepcopy(params)
        self.method_inputs = copy.deepcopy(method_inputs)
        declared = any("calibration" in m for m in self.params["methods"])
        if declared and not self.method_inputs:
            raise ValueError("edge_maps_unbound: a calibrated method needs the walk's maps (method_inputs)")
        if self.method_inputs and not declared:
            raise ValueError("edge_maps_unused: method_inputs given but no method declares a calibration block")
        p, symbols = self.params, self.params["symbols"]
        self.adjustments = StandardSplitAdjustment.parse(adjustments, p["bridge"]["solver"]["multiplier"])
        if (set(self.adjustments)-set(symbols)
                or any(m.get("reserve_per_contract", 0.) for m in p["methods"] if self.adjustments)):
            raise ValueError("unsupported split symbol or per-contract reserve floor")
        if not isinstance(inputs, dict) or set(inputs) != set(symbols):
            raise ValueError("matching symbol inputs required")
        self.clocks = p.get("clocks")
        self.pairs = p.get("selected_pairs")
        if p.get("require_fill_before_expiry", False) and self.clocks is None:
            raise ValueError("require_fill_before_expiry requires explicit clocks")
        if self.clocks is not None:
            self.validate_pairs(self.pairs, symbols)
            c = self.clocks
            if set(c) != {"sessions", "history_start", "entry_start", "entry_end_before", "tail_end_before"}:
                raise ValueError("explicit history, entry and tail clocks required")
            for key in ("history_start", "entry_start", "entry_end_before", "tail_end_before"):
                if date.fromisoformat(c[key]).isoformat() != c[key]:
                    raise ValueError("noncanonical clock date")
            if not (c["history_start"] < c["entry_start"] < c["entry_end_before"]
                    <= c["tail_end_before"] <= p["bridge"]["protected_end_before"]):
                raise ValueError("invalid clock ordering")
            sessions = c["sessions"]
            if (not isinstance(sessions, list) or not sessions or sorted(set(sessions)) != sessions
                    or any(date.fromisoformat(d).isoformat() != d
                           or not c["history_start"] <= d < c["tail_end_before"] for d in sessions)):
                raise ValueError("invalid required sessions")
            lookback = max(p["correlation_lookback"],
                           *(m.get("shock", {}).get("beta_lookback", 0) for m in p["methods"]),
                           *(m.get("kelly", {}).get("beta_lookback", 0) for m in p["methods"]))
            if sum(d < c["entry_start"] for d in sessions) < lookback+1:
                raise ValueError("insufficient strictly prior session history")
        self._nodes, self._forecasts, self._contexts = {}, {}, {}
        self._quotes, self._factors, self._bars, self._by_day = {}, {}, {}, {}
        self._copula_bars = {}
        for symbol in symbols:
            local = {**p["bridge"], "symbol": symbol}
            if self.clocks is not None:
                local.update(start=self.clocks["entry_start"], end_before=self.clocks["entry_end_before"])
            defects = _AllQuotedOptionContext.validate_params(local)
            if defects:
                raise ValueError("; ".join(defects))
            node = _AllQuotedOptionContext("prepare", local)
            data = inputs[symbol]
            # The old bridge owns upper-bound validation; this stricter study
            # also refuses observations before its requested development year.
            chain_index = data.get("chain_index")
            quote_view = None
            if chain_index is not None:
                quote_view = _SQLiteQuoteView(chain_index["index"])
                quote_view.symbol = symbol
            for name, rows in data.items():
                if name == "chain_index":
                    continue
                if name == self.COPULA_BARS:
                    self._copula_bars[symbol] = self._copula_rows(symbol, rows, local["end_before"])
                    continue
                field = "date" if name in ("chain", "bars") else "quote_date"
                lower = self.clocks["history_start"] if self.clocks and name == "bars" else local["start"]
                upper = (self.clocks["entry_end_before"] if name in ("forecasts", "contexts")
                         else self.clocks["tail_end_before"]) if self.clocks else local["protected_end_before"]
                if any(row.get("symbol") != symbol
                       or not lower <= row.get(field, "") < upper for row in rows):
                    raise ValueError("study intake contains another symbol or pre-window row")
            market_data = {"forecasts": data["forecasts"], "contexts": data["contexts"],
                           "chain": data.get("chain", []), "bars": data["bars"]}
            forecasts, contexts = node._bounded(market_data)
            quotes, factors, bars = node._market({"chain": data.get("chain", []), "bars": data["bars"]})
            if quote_view is not None:
                quotes = quote_view
                for day, factor in chain_index.get("basis_factors", {}).items():
                    factors[day] = float(factor)
                for row in data["bars"]:
                    if "basis_factor" in row:
                        factors.setdefault(row["date"], float(row["basis_factor"]))
            by_day = {}
            if quote_view is None:
                for key, row in quotes.items():
                    by_day.setdefault(key[0], {})[key] = row
            self._nodes[symbol], self._forecasts[symbol], self._contexts[symbol] = node, forecasts, contexts
            self._quotes[symbol], self._factors[symbol], self._bars[symbol] = quotes, factors, bars
            self._by_day[symbol] = by_day
        if self._copula_bars and set(self._copula_bars) != set(symbols):
            raise ValueError("copula_bars must be given for every symbol or for none")
        if self.clocks:
            self.history_calendar = list(self.clocks["sessions"])
            for symbol, bars in self._bars.items():
                if set(bars) != set(self.history_calendar):
                    raise ValueError("missing or extra required session bars: "+symbol)
            self.calendar = [d for d in self.history_calendar if d >= self.clocks["entry_start"]]
            entries = [d for d in self.calendar if d < self.clocks["entry_end_before"]]
        else:
            calendar = set.intersection(*(set(v) for v in self._bars.values()))
            self.calendar = sorted(d for d in calendar if p["bridge"]["start"] <= d < p["bridge"]["end_before"])
            self.history_calendar = self.calendar
            entries = self.calendar
        if not self.calendar or not entries:
            raise ValueError("empty common calendar")
        if any(event.effective.isoformat() not in self.calendar for event in self.adjustments.values()):
            raise ValueError("split effective date is not a required session")
        self.weeks, seen = [], set()
        for day in entries:
            week = date.fromisoformat(day).isocalendar()[:2]
            if week not in seen:
                self.weeks.append(day)
                seen.add(week)
        if "decision_dates" in p:
            if not set(p["decision_dates"]).issubset(entries):
                raise ValueError("decision_dates_invalid: every date must be an actual entry session")
            self.weeks = list(p["decision_dates"])
        # Prepared features are only a function of the current decision prefix.
        if "decision_weeks" in p and self._decision_week(p["decision_weeks"]) not in self.weeks:
            raise ValueError("decision_weeks_invalid: the listed date is not one of the study's decision weeks")
        self._prepared_cache, self._component_cache, self._beta_cache = {}, {}, {}
        self._prepared_store = self._screen_store = self._prepare_identity = None
        if cache_root is not None and os.environ.get(self.CACHE_SWITCH, "").lower() != "off":
            from dskit.pipeline.value_cache import VerifiedValueCache
            self._prepared_store = VerifiedValueCache(cache_root, self.PREPARED_CACHE,
                                                      max_bytes=self.PREPARED_CACHE_MAX_BYTES, log=cache_log)
            self._screen_store = VerifiedValueCache(cache_root, self.SCREEN_CACHE,
                                                    max_bytes=self.SCREEN_CACHE_MAX_BYTES, log=cache_log)

    def cache_counts(self):
        """Hits, misses, refusals and stores of the two shared caches (empty when disabled); never part of a result."""
        return {store.namespace: dict(store.counts)
                for store in (self._prepared_store, self._screen_store) if store is not None}

    def _solver(self, solver_params):
        """A ``TransportPortfolioSolve`` that reads and fills this study's LP-screen cache, when one is enabled."""
        from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
        solver = TransportPortfolioSolve("portfolio", solver_params)
        if self._screen_store is not None:
            solver.screen_cache = self._screen_store
        return solver

    @classmethod
    def validate_configuration(cls, params, *, tail_end_before=None):
        """Refuse unsupported universe, funding, bridge and method parameters.

        Parameters
        ----------
        params : dict
            Explicit weekly study configuration, without any market values.
        tail_end_before : str, optional
            The packet route validates before its clocks exist; it passes the settlement tail here so a method
            block's seal rule (``integration_seal``) reads it. Ignored when ``params`` carries ``clocks``.

        Returns
        -------
        None

        Raises
        ------
        ValueError
            A knob is missing, unknown or outside its supported domain.
        """
        from dskit.pipeline.libs.pyomo import TransportPortfolioSolve
        from dskit.pipeline.libs.option_ledger import FundedOptionAccount

        if (not isinstance(params, dict)
                or set(params)-{"clocks", "selected_pairs", *cls._OPTIONAL_PARAMS} != set(cls._PARAMS)
                or ("clocks" in params) != ("selected_pairs" in params)):
            raise ValueError("explicit study configuration required")
        p = params
        if "fill_sizing" in p and p["fill_sizing"] not in cls._FILL_SIZINGS:
            raise ValueError("unsupported fill sizing")
        if "require_fill_before_expiry" in p and type(p["require_fill_before_expiry"]) is not bool:
            raise ValueError("require_fill_before_expiry must be a bool")
        if "locked_method_ids" in p:
            defects = MethodBlocks.lock_problems(LOCKED_FORMULATION_HASHES, p["locked_method_ids"], ())
            if defects:
                raise ValueError("; ".join(defects))
        if "decision_dates" in p:
            from datetime import date

            dates = p["decision_dates"]
            try:
                valid = (isinstance(dates, list) and bool(dates)
                         and all(isinstance(d, str) and date.fromisoformat(d).isoformat() == d for d in dates)
                         and dates == sorted(set(dates)))
            except ValueError:
                valid = False
            if not valid or "decision_weeks" in p:
                raise ValueError("decision_dates_invalid: ordered unique ISO dates, without decision_weeks, required")
        if "decision_weeks" in p:
            cls._decision_week(p["decision_weeks"])
        defects = TransportPortfolioSolve.validate_params(p["solver"])
        if defects:
            raise ValueError("; ".join(defects))
        symbols = p["symbols"]
        if (not isinstance(symbols, list) or not symbols
                or len(set(symbols)) != len(symbols)
                or any(not isinstance(s, str) or not s for s in symbols)):
            raise ValueError("unique bounded universe and matching inputs required")
        if (not number_ok(p["weekly_fraction"]) or not 0 < p["weekly_fraction"] <= 1
                or type(p["correlation_lookback"]) is not int
                or type(p["correlation_min_pairs"]) is not int
                or not 2 <= p["correlation_min_pairs"] <= p["correlation_lookback"]
                or not number_ok(p["correlation_threshold"])
                or not 0 <= p["correlation_threshold"] <= 1):
            raise ValueError("invalid risk or correlation policy")
        ids = set()
        if not isinstance(p["methods"], list) or not p["methods"]:
            raise ValueError("methods must be a nonempty declared list")
        for method in p["methods"]:
            if isinstance(method, dict) and CloseCandidates.problems(method):
                # P2: the feature's own named refusals (hedge, calibration, limits, sizer, edge weights, multistart).
                raise ValueError("; ".join(CloseCandidates.problems(method)))
            if (not isinstance(method, dict)
                    or set(method)-cls._OPTIONAL_METHOD_KEYS != cls._METHOD_KEYS
                    or any(not number_ok(v) or v < 0 for v in cls._charge(method).values())
                    or ("shock" in method and not cls._shock_valid(method["shock"]))
                    or ("risk_charge" in method and not cls._risk_charge_valid(method["risk_charge"]))
                    or ("radius_scale" in method and (type(method["radius_scale"]) is not str
                                                      or method["radius_scale"] != cls._RADIUS_SCALE))
                    or ("kelly" in method and not cls._kelly_valid(method))
                    or ("sizer" in method and not cls._sizer_valid(method))
                    or not isinstance(method["id"], str) or not method["id"] or method["id"] in ids
                    or not number_ok(method["rho"]) or method["rho"] < 0
                    or any(not number_ok(method[k]) or not 0 < method[k] <= 1
                           for k in ("portfolio_fraction", "name_fraction"))
                    or (method["component_fraction"] is not None
                        and (not number_ok(method["component_fraction"])
                             or not 0 < method["component_fraction"] <= 1))):
                raise ValueError("invalid fixed method")
            if cls._COMPONENT_GROUPS in method:
                # ADR-0326: the declared groups partition the universe exactly, and only a group cap reads them.
                if not cls._component_groups_valid(method[cls._COMPONENT_GROUPS], symbols):
                    raise ValueError("invalid component_groups")
                if method["component_fraction"] is None:
                    raise ValueError("component_groups_unused")
            ids.add(method["id"])
        if any("kelly" in m for m in p["methods"]) and not all("kelly" in m for m in p["methods"]):
            # A kelly method needs a 1-dollar gap; the locked formulations were certified at theirs, and the
            # document has one solver block: a kelly method runs alone.
            raise ValueError("a kelly method runs alone: no non-kelly method in its document")
        context = {"method_keys": cls._METHOD_KEYS | cls._PLAIN_OPTIONAL_METHOD_KEYS,
                   "locked_method_ids": p.get("locked_method_ids"),
                   "clocks": p.get("clocks") or ({"tail_end_before": tail_end_before} if tail_end_before else None)}
        for method in p["methods"]:
            cls._BLOCKS.validate(method, context)
        defects = MethodBlocks.locked_spec_problems(LOCKED_FORMULATION_HASHES, p["methods"])
        if defects:
            raise ValueError("; ".join(defects))
        cls._hedge_configuration(p)
        cls._exposure_configuration(p)
        for method in p["methods"]:
            if "sizer" in method and method["sizer"]["beta_lookback"] < p["correlation_min_pairs"]:
                # Fewer sessions in the loadings' window than the study needs to estimate would hold every week.
                raise ValueError("a sizer's beta_lookback must be at least correlation_min_pairs")
            if ("sizer" in method and method["sizer"]["loadings"] == "stressed"
                    and (cls._SIZER_STRESS_LOOKBACK < p["correlation_min_pairs"]
                         or cls._SIZER_STRESS_LOOKBACK > method["sizer"]["beta_lookback"])):
                raise ValueError("stressed loadings need the short window within [correlation_min_pairs, beta_lookback]")
            if "kelly" in method and any(key in method["kelly"] for key in cls._KELLY_STRATEGY_KEYS):
                # ADR-0302: the search and the warm start act inside the solver's relax_fix strategy; the solver block
                # they extend must accept them (a direct utility solve has no incumbent to search from).
                defects = TransportPortfolioSolve.validate_params(cls._kelly_solver_params(p["solver"], method["kelly"]))
                if defects:
                    raise ValueError("; ".join(defects))
            local_block = method["kelly"].get("local_search") if isinstance(method.get("kelly"), dict) else None
            start = local_block.get("start") if isinstance(local_block, dict) else None
            if isinstance(start, dict) and start.get("strategy") == "relax_fix":
                # The relax_fix stage one returns an uncertified incumbent: the solver block it extends must accept it.
                defects = TransportPortfolioSolve.validate_params(cls._relax_fix_params(p["solver"], start))
                if defects:
                    raise ValueError("; ".join(defects))
            if "kelly" in method and not cls._gap_within(p["solver"], method["kelly"]):
                # The objective is dollars of growth: a 50-dollar gap certifies a weak week as cash and cannot tell
                # a quarter Kelly from a half. The method states the gap it needs; a looser document refuses.
                raise ValueError("the document's solver gaps (absolute_gap, relative_gap, solver_options mip_abs_gap and "
                                 "mip_rel_gap, all declared) exceed the kelly method's gap, or its time_limit is "
                                 "undeclared or shorter than the method's, or its timeout_policy is not return, or "
                                 "solver_options mip_feasibility_tolerance is undeclared or above "
                                 f"{cls.KELLY_MIP_FEASIBILITY_TOLERANCE}, or parity_tolerance is below "
                                 f"{cls.KELLY_PARITY_FLOOR}, or group_screen is not {cls.KELLY_GROUP_SCREEN}")
        for symbol in symbols:
            problems = _AllQuotedOptionContext.validate_params({**p["bridge"], "symbol": symbol})
            if problems:
                raise ValueError("; ".join(problems))
        FundedOptionAccount(p["initial"], p["deposit"], p["deposit_every_days"], p["bridge"]["start"])

    #: The ``leg`` keys of ``exposure_greeks`` (``iv_disagree_tol`` too under ``iv_source`` ``mid``); the hedge shares them.
    _GREEKS_LEG_KEYS = frozenset({"rate", "iv_source", "min_years", "vol_floor"})

    @classmethod
    def _exposure_configuration(cls, p):
        """Refuse a document whose ``exposure_greeks`` is not there exactly when a method carries ``exposure_limits``.

        Codes: ``exposure_limits_with_kelly`` (the core's), ``exposure_greeks_unused`` / ``_missing`` / ``_invalid``,
        and ``block_params_disagree`` when a method with both a hedge and limits prices its Greeks differently
        (rate, iv source, the hedge's floors, or the parity params).
        """
        from dskit.pipeline.hedge_overlay import DEFAULT_IV_DISAGREE_TOL, DEFAULT_MIN_YEARS, DEFAULT_VOL_FLOOR

        limited = [m for m in p["methods"] if "exposure_limits" in m]
        for method in limited:
            ExposureLimits.check_method(method)
        if "exposure_greeks" in p and not limited:
            raise ValueError("exposure_greeks_unused: exposure_greeks is for a document with an exposure_limits method")
        if not limited:
            return
        greeks = p.get("exposure_greeks")
        if not isinstance(greeks, dict):
            raise ValueError("exposure_greeks_missing: a method with exposure_limits needs the document's "
                             "exposure_greeks ({'leg': LegGreeks params, 'parity': ParityForward params})")
        leg, parity = greeks.get("leg"), greeks.get("parity")
        if set(greeks) != {"leg", "parity"} or not isinstance(leg, dict) or not isinstance(parity, dict):
            raise ValueError("exposure_greeks_invalid: exposure_greeks is exactly {'leg', 'parity'}, each a mapping")
        problems = [] if set(leg) - {"iv_disagree_tol"} == cls._GREEKS_LEG_KEYS else ["leg keys differ"]
        problems += LegGreeks.validate_params({**leg, "multiplier": p["bridge"]["solver"]["multiplier"]})
        problems += ParityForward.validate_params(parity)
        if problems:
            raise ValueError("exposure_greeks_invalid: " + "; ".join(map(str, problems)))
        for method in limited:
            hedge = method.get("hedge")
            if hedge is None:
                continue
            mine = {"rate": leg["rate"], "iv_source": leg["iv_source"], "min_years": leg["min_years"],
                    "vol_floor": leg["vol_floor"]}
            theirs = {"rate": hedge["rate"], "iv_source": hedge["iv_source"], "min_years": DEFAULT_MIN_YEARS,
                      "vol_floor": DEFAULT_VOL_FLOOR}
            if leg["iv_source"] == "mid":
                mine["iv_disagree_tol"], theirs["iv_disagree_tol"] = leg.get("iv_disagree_tol"), DEFAULT_IV_DISAGREE_TOL
            if mine != theirs or parity != p.get("hedge_parity"):
                raise ValueError(f"block_params_disagree: method {method['id']!r} prices its exposure Greeks "
                                 f"differently from its hedge ({mine} / {parity} against {theirs} / "
                                 f"{p.get('hedge_parity')})")

    #: ADR-0316: how far a program book's net hedge units may sit from a whole share and still be read as that share
    #: when the float residue alone makes the hedged loss unbounded.
    _RAW_UNITS_SNAP = 1e-9
    #: ADR-0315 Amendment 3: why a hedged-search book whose forward leg could not be attached is unfilled.
    _HEDGE_UNATTACHED = "hedge_unattached"

    @staticmethod
    def _candidate_contracts(groups, metadata):
        """Return the week's candidate contracts: two sides a contract, a hedged twin (ADR-0316 A1) not a further one."""
        return sum((len(g["capacity"])-m.get("hedge_twins", 0))//2 for g, m in zip(groups, metadata, strict=True))

    @staticmethod
    def _hedged_search(method):
        """Return whether ``method`` searches the HEDGED program (ADR-0315 Amendment 3).

        A kelly ``local_search`` method (ADR-0307 and its FAST variant, ADR-0315 multi-start) with a ``program``-mode
        hedge: every candidate item carries its fixed-ratio forward units into the program the search scores, so
        the scenarios, the dispersion charge, the reserve rows and the cap are the hedged ones, and a book fills
        with its hedge or not at all.
        """
        kelly = method.get("kelly")
        return (isinstance(kelly, dict) and "local_search" in kelly
                and (method.get("hedge") or {}).get("mode") == "program")

    @classmethod
    def _hedge_configuration(cls, p):
        """Refuse a hedged document that is not sealed (``hedge_seal``) or lacks its parity params (``hedge_parity_*``)."""
        for method in p["methods"]:
            hedge = method.get("hedge")
            strategy = any(key in method.get("kelly", {}) for key in cls._KELLY_STRATEGY_KEYS)
            combined = method["id"] == _KELLY_SEARCH_CAL_REPLAY_HEDGE
            if method["id"] == _KELLY_SEARCH_REPLAY_HEDGE or combined or (hedge is not None and strategy):
                blocks = ("hedge", "calibration") if combined else ("hedge",)
                if (method["id"] not in (_KELLY_SEARCH_REPLAY_HEDGE, _KELLY_SEARCH_CAL_REPLAY_HEDGE)
                        or not hedge or hedge["mode"] != "replay" or (combined and "calibration" not in method)
                        or not _is_exact_kelly_search(method, *blocks)):
                    raise ValueError("kelly_search_hedge_formulation: use the exact search replay-hedge research method")
        hedged = any("hedge" in m for m in p["methods"])
        if "hedge_parity" in p and not hedged:
            raise ValueError("hedge_parity_unused: hedge_parity is for a document with a hedged method")
        if not hedged:
            return
        for method in p["methods"]:
            if (method.get("hedge", {}).get("mode") == "program" and "kelly" in method
                    and not cls._hedged_search(method)):
                raise ValueError("hedge_with_sizer: a program-mode hedge cannot combine with kelly "
                                 "(the growth sampler and its scenarios are wired in a second step)")
        if p["bridge"]["end_before"] > DEVELOPMENT_SEAL:
            raise ValueError(f"hedge_seal: a hedged document must end before {DEVELOPMENT_SEAL}, "
                             f"got bridge.end_before {p['bridge']['end_before']!r}")
        parity = p.get("hedge_parity")
        if not isinstance(parity, dict):
            raise ValueError("hedge_parity_missing: a hedged method needs the document's hedge_parity "
                             f"({list(ParityForward._PARAMS)})")
        problems = ParityForward.validate_params(parity)
        if problems:
            raise ValueError("hedge_parity_invalid: " + "; ".join(problems))

    @staticmethod
    def _decision_week(value):
        """Return the one date of a valid ``decision_weeks``; refuse anything else as ``decision_weeks_invalid``."""
        from datetime import date

        try:
            ok = (isinstance(value, list) and len(value) == 1 and isinstance(value[0], str)
                  and date.fromisoformat(value[0]).isoformat() == value[0])
        except ValueError:
            ok = False
        if not ok:
            raise ValueError("decision_weeks_invalid: a list of exactly one canonical decision date is required")
        return value[0]

    def _week_selected(self, day):
        """Say whether the document asks for this decision week (all of them unless ``decision_weeks`` is declared)."""
        weeks = self.params.get("decision_weeks")
        return weeks is None or day == weeks[0]

    @classmethod
    def check_document_not_evidence(cls, document):
        """Refuse a run document (or a method result) cut to a ``decision_weeks`` check week: timing only, never evidence."""
        params = document.get("params") if isinstance(document, dict) else None
        if isinstance(document, dict) and ("decision_weeks" in document
                                           or (isinstance(params, dict) and "decision_weeks" in params)):
            raise ValueError("check_document_not_evidence: a decision_weeks document is a timing check, not evidence")

    @staticmethod
    def validate_pairs(pairs, symbols):
        """Validate a nonempty sparse set of disjoint integer DTE bands.

        Parameters
        ----------
        pairs : list of dict
            Each row has id, symbol, dte_min and dte_max.
        symbols : list of str
            Exact union of pair symbols.

        Returns
        -------
        None

        Raises
        ------
        ValueError
            Bands overlap, identifiers repeat or a symbol has no band.
        """
        if not isinstance(pairs, list) or not pairs:
            raise ValueError("nonempty selected_pairs required")
        ids, by_symbol = set(), {}
        for pair in pairs:
            if (not isinstance(pair, dict) or set(pair) != {"id", "symbol", "dte_min", "dte_max"}
                    or not isinstance(pair["id"], str) or not pair["id"] or pair["id"] in ids
                    or not isinstance(pair["symbol"], str) or not pair["symbol"]
                    or type(pair["dte_min"]) is not int or type(pair["dte_max"]) is not int
                    or not 0 < pair["dte_min"] <= pair["dte_max"]):
                raise ValueError("invalid selected pair")
            ids.add(pair["id"])
            for other in by_symbol.setdefault(pair["symbol"], []):
                if max(pair["dte_min"], other["dte_min"]) <= min(pair["dte_max"], other["dte_max"]):
                    raise ValueError("overlapping selected pair bands")
            by_symbol[pair["symbol"]].append(pair)
        if set(by_symbol) != set(symbols):
            raise ValueError("pair symbols differ from study symbols")

    def _pair(self, symbol, day, expiry):
        """Resolve eligibility at the signal date; never reapply at fill."""
        from datetime import date

        dte = (date.fromisoformat(expiry)-date.fromisoformat(day)).days
        if self.pairs is None:
            p = self.params["bridge"]
            return "legacy" if abs(dte-p["target_dte"]) <= p["dte_tolerance"] else None
        return next((p["id"] for p in self.pairs if p["symbol"] == symbol
                     and p["dte_min"] <= dte <= p["dte_max"]), None)

    @classmethod
    def _charge(cls, method):
        """Return the method's capital-charge floors, zero when undeclared."""
        return {key: method.get(key, 0.) for key in sorted(cls._CHARGE_KEYS)}

    @classmethod
    def _shock_valid(cls, shock):
        """Return whether a shock policy has its three well-formed keys and an optional scope."""
        if (not isinstance(shock, dict) or set(shock)-{"scope"} != cls._SHOCK_KEYS
                or shock.get("scope", cls._FILLED_ACCOUNT) != cls._FILLED_ACCOUNT):
            return False
        return (cls._moves_valid(shock["moves"], shock["beta_lookback"])
                and number_ok(shock["loss_fraction"]) and 0 <= shock["loss_fraction"] <= 1)

    @staticmethod
    def _moves_valid(moves, beta_lookback):
        """Return whether moves are nonempty distinct finite nonzero fractions above -1 with an int lookback >= 2."""
        return (isinstance(moves, list) and bool(moves)
                and all(number_ok(m) and m != 0 and m > -1 for m in moves)
                and len(set(moves)) == len(moves)
                and type(beta_lookback) is int and beta_lookback >= 2)

    @classmethod
    def _kelly_strategy_valid(cls, kelly):
        """ADR-0302: whether a kelly block's search and warm start are well formed and make sense together.

        Each is the solver's own declaration (:meth:`TransportPortfolioSolve.strategy_problems`). A neighbourhood
        no smaller than ``max_groups`` frees every group the program holds: that is a node-limited solve of the whole
        program, not a local search, and is refused.
        """
        from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

        search, warm = kelly.get("search"), kelly.get("warm_start")
        if ("search" in kelly and search is None) or ("warm_start" in kelly and warm is None):
            return False
        if TransportPortfolioSolve.strategy_problems(search, warm):
            return False
        return not (search is not None and "max_groups" in kelly and type(kelly["max_groups"]) is int
                    and search["neighbourhood"] >= kelly["max_groups"])

    @classmethod
    def _kelly_solver_params(cls, solver, kelly):
        """The solver block a kelly method solves with: the document's, plus what its optional keys declare."""
        params = dict(solver)
        if "max_groups" in kelly:
            # ADR-0301: after the lp screen keep only the best max_groups groups by standalone relaxed value.
            params["group_screen_keep"] = kelly["max_groups"]
        if "search" in kelly:
            params["utility_search"] = dict(kelly["search"])
        if "warm_start" in kelly:
            params["utility_warm_start"] = dict(kelly["warm_start"])
        return params

    @staticmethod
    def _relax_fix_params(solver, start):
        """The stage-one solver block of a relax_fix start: the document's, with the start's own search or none.

        An inherited ``utility_search`` or ``utility_warm_start`` (the document's block may carry them for a utility
        arm) is dropped: absent ``start.search`` means no neighbourhood search. The dollar program ignores
        ``utility_solve``, but ``validate_params`` still ties a declared search to ``utility_solve`` relax_fix, so a
        document that sets ``utility_solve`` "direct" cannot declare ``start.search`` (refused at validation).
        """
        params = {k: v for k, v in solver.items() if k not in ("utility_search", "utility_warm_start")}
        params["dollar_solve"] = "relax_fix"
        if "search" in start:
            params["utility_search"] = dict(start["search"])
        return params

    @classmethod
    def _start_strategy_valid(cls, start):
        """Whether a start block's optional ``strategy`` and ``search`` are well formed (``search`` needs relax_fix)."""
        from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

        strategy = start.get("strategy", cls._LOCAL_START_STRATEGIES[0])
        if type(strategy) is not str or strategy not in cls._LOCAL_START_STRATEGIES:
            return False
        if "search" not in start:
            return True
        return (strategy == "relax_fix" and start["search"] is not None
                and not TransportPortfolioSolve.strategy_problems(start["search"], None))

    @classmethod
    def _local_search_valid(cls, kelly):
        """Return whether a kelly block's optional ``local_search`` is well formed and combines with nothing it cannot.

        The search's five budgets are :class:`~index_options.kelly_local.KellyLocalSearch`'s own declaration; ``start``
        is the dollar program it starts from (a radius and a decision-time shock gate, the sized arms' stage 1).
        """
        if "local_search" not in kelly:
            return True
        from .kelly_local import KellyLocalSearch

        search = kelly["local_search"]
        if isinstance(search, dict) and "multistart" in search:
            # ADR-0315: the multi-start search declares its LP-rounded starts instead of a stage-one program.
            from .kelly_multistart import KellyMultiStart

            return ("start" not in search and not any(key in kelly for key in cls._LOCAL_SEARCH_EXCLUDES)
                    and not KellyMultiStart.validate_multistart(
                        {k: v for k, v in search.items() if k != "multistart"}, search["multistart"]))
        if (not isinstance(search, dict) or "start" not in search
                or any(key in kelly for key in cls._LOCAL_SEARCH_EXCLUDES)):
            return False
        start = search["start"]
        return (not KellyLocalSearch.validate_params({k: v for k, v in search.items()
                                                      if k not in ("start", *cls._LOCAL_STAGE1_KEYS,
                                                                   *cls._LOCAL_RECORD_KEYS)})
                and all(type(search[k]) is bool for k in cls._LOCAL_RECORD_KEYS if k in search)
                and ("stage1_time_limit" not in search or (number_ok(search["stage1_time_limit"])
                                                           and search["stage1_time_limit"] > 0))
                and ("incumbent_start" not in search or type(search["incumbent_start"]) is bool)
                and isinstance(start, dict)
                and set(start)-cls._LOCAL_START_OPTIONAL-{"warm"} == cls._LOCAL_START_KEYS
                and ("warm" not in start or start["warm"] in cls._LOCAL_START_WARM)
                and cls._start_strategy_valid(start)
                # The MIP warm start seeds the plain MILP; relax_fix solves other programs, so the pair is refused.
                and not (start.get("strategy") == "relax_fix" and start.get("warm", "none") != "none")
                and number_ok(start["rho"]) and start["rho"] >= 0
                and cls._shock_valid(start["shock"]) and "scope" not in start["shock"])

    @classmethod
    def _risk_valid(cls, kelly):
        """Return whether a kelly block's ``risk`` declaration is well formed and rides on a ``local_search``."""
        from .kelly_local import KellyLocalSearch

        return isinstance(kelly.get("local_search"), dict) and not KellyLocalSearch.validate_risk(kelly["risk"])

    @classmethod
    def _kelly_valid(cls, method):
        """Return whether a method's kelly block is well formed and the method declares no sizing cap beside it.

        A kelly method's caps are the hard per-name one, ``name_fraction`` below 1, and the declared-group one,
        ``component_fraction`` with ``component_groups`` (ADR-0326; see :meth:`_limits`); a ``component_fraction`` over
        the correlation components stays refused. ``cap_buffer`` needs one of the two caps to hold back from.
        """
        kelly = method["kelly"]
        return (isinstance(kelly, dict) and set(kelly)-cls._KELLY_OPTIONAL_KEYS == cls._KELLY_KEYS
                and ("max_groups" not in kelly or (type(kelly["max_groups"]) is int and kelly["max_groups"] >= 1))
                and ("accept_uncertified" not in kelly or type(kelly["accept_uncertified"]) is bool)
                and ("settleable_only" not in kelly or kelly["settleable_only"] is True)
                and (cls._ABOVE_EXERCISE not in kelly or kelly[cls._ABOVE_EXERCISE] is True)
                and (cls._NOT_IN_THE_MONEY not in kelly or kelly[cls._NOT_IN_THE_MONEY] is True)
                and (cls._PREMIUM_COVER not in kelly
                     or (number_ok(kelly[cls._PREMIUM_COVER]) and kelly[cls._PREMIUM_COVER] >= 0))
                and (cls._CREDIT_FLOOR not in kelly
                     or (number_ok(kelly[cls._CREDIT_FLOOR]) and 0 < kelly[cls._CREDIT_FLOOR] < 1))
                and CloseCandidates.well_formed(kelly)
                and (not EdgeWeights.declared(kelly)
                     or (EdgeWeights.valid(kelly) and isinstance(kelly.get("local_search"), dict)
                         and "start" in kelly["local_search"] and "calibration" not in method
                         and (EdgeWeights.FORWARD not in kelly
                              or (isinstance(method.get("hedge"), dict) and method["hedge"].get("mode") == "program"))))
                and (cls._JOINT_SCENARIOS not in kelly or cls._joint_scenarios_valid(method))
                and (not RegimeEdgeShrink.declared(kelly)
                     or (RegimeEdgeShrink.valid(kelly) and isinstance(kelly.get("local_search"), dict)
                         and "start" in kelly["local_search"] and "calibration" not in method
                         and "accuracy" not in kelly))
                and ("risk" not in kelly or cls._risk_valid(kelly))
                and cls._kelly_strategy_valid(kelly)
                and cls._local_search_valid(kelly)
                and number_ok(kelly["fraction"]) and 0 < kelly["fraction"] <= 1
                and type(kelly["n_tangents"]) is int and kelly["n_tangents"] >= 2
                and number_ok(kelly["core"]) and kelly["core"] > 1
                and number_ok(kelly["wealth_floor"]) and 0 < kelly["wealth_floor"] < 1
                and number_ok(kelly["cash_buffer"]) and 0 <= kelly["cash_buffer"] < 1
                and number_ok(kelly["time_limit"]) and kelly["time_limit"] > 0
                and isinstance(kelly["gap"], dict) and set(kelly["gap"]) == cls._KELLY_GAP_KEYS
                and number_ok(kelly["gap"]["absolute"]) and kelly["gap"]["absolute"] > 0
                and number_ok(kelly["gap"]["relative"]) and 0 <= kelly["gap"]["relative"] < 1
                and cls._moves_valid(kelly["moves"], kelly["beta_lookback"])
                and not any(key in method for key in cls._KELLY_EXCLUDES)
                and number_ok(method.get("short_notional_fraction"))
                and method["short_notional_fraction"] >= cls.KELLY_SHORT_NOTIONAL_FLOOR
                and number_ok(method["rho"]) and method["rho"] == 0
                and method["portfolio_fraction"] == 1 and number_ok(method["name_fraction"])
                and 0 < method["name_fraction"] <= 1
                and (method["component_fraction"] is None or cls._COMPONENT_GROUPS in method)
                and (cls._CAP_BUFFER not in kelly
                     or (number_ok(kelly[cls._CAP_BUFFER]) and 0 <= kelly[cls._CAP_BUFFER] < 1
                         and (method["name_fraction"] < 1 or method["component_fraction"] is not None))))

    @staticmethod
    def _shock(method):
        """Return the method's validated shock policy, None when undeclared."""
        return method.get("shock")

    @staticmethod
    def _kelly(method):
        """Return the method's validated kelly policy, None when undeclared."""
        return method.get("kelly")

    @classmethod
    def _sizer_valid(cls, method):
        """Return whether a method's sizer block is well formed (ADR-0300); its dollar keys are stage 1, unchanged.

        A sizer method is not a kelly method (the two objectives are exclusive); it declares no ``risk_charge`` (the
        sized books would carry none and the unit's mean would ignore the charge stage 1 selected under) and no
        ``filled_account`` shock scope (its post-fill admission would undo the sizing); it declares the short-notional
        floor at :attr:`KELLY_SHORT_NOTIONAL_FLOOR` or more (a zero-reserve unit cannot be sized, and a growth objective
        must not see free leverage, ADR-0299's audit); and its cash buffer must leave the portfolio fraction some room,
        or the stage-2 cash rule would be negative.
        """
        sizer = method["sizer"]
        return (isinstance(sizer, dict) and set(sizer) == cls._SIZER_KEYS and "kelly" not in method
                and "risk_charge" not in method and not cls._filled_scope(method.get("shock"))
                and number_ok(method.get("short_notional_fraction"))
                and method["short_notional_fraction"] >= cls.KELLY_SHORT_NOTIONAL_FLOOR
                and number_ok(sizer["fraction"]) and 0 < sizer["fraction"] <= 1
                and type(sizer["scenarios"]) is int and 2 <= sizer["scenarios"] <= cls._SIZER_SCENARIO_CEILING
                and type(sizer["n_tangents"]) is int and sizer["n_tangents"] >= 2
                and number_ok(sizer["core"]) and sizer["core"] > 1
                and number_ok(sizer["wealth_floor"]) and 0 < sizer["wealth_floor"] < 1
                and number_ok(sizer["cash_buffer"]) and 0 <= sizer["cash_buffer"] < 1
                and number_ok(method["portfolio_fraction"]) and sizer["cash_buffer"] < method["portfolio_fraction"]
                and type(sizer["beta_lookback"]) is int and sizer["beta_lookback"] >= 2
                and sizer["mean"] in cls._SIZER_MEANS and sizer["exposure"] in cls._SIZER_EXPOSURES
                and sizer["factors"] in cls._SIZER_FACTORS and sizer["loadings"] in cls._SIZER_LOADINGS
                and number_ok(sizer["shrink"]) and 0 <= sizer["shrink"] < 1
                # Pooling pulls a unit below the pool up past its own W1-worst mean: the two answers do not combine.
                and (sizer["shrink"] == 0 or sizer["mean"] == "nominal")
                and type(sizer["seed"]) is int and sizer["seed"] >= 0)

    @staticmethod
    def _sizer(method):
        """Return the method's validated sizer policy, None when undeclared."""
        return method.get("sizer")

    #: HiGHS's ``mip_feasibility_tolerance`` a kelly document must declare, at most: at its 1e-6 default the charge
    #: variable sits under its tangent lines by up to ~0.006 at 300,000 (the tolerance times the lines' intercepts),
    #: and the week is refused as ``model_over_audit`` against the parity tolerance.
    KELLY_MIP_FEASIBILITY_TOLERANCE = 1e-9
    #: The least ``parity_tolerance`` a kelly document may declare (the charge lines leave HiGHS up to 1e-4 of slack).
    KELLY_PARITY_FLOOR = 1e-3
    #: The group screen a kelly document must declare: the one real-size measurement (1,000 groups of 176 items) ran with
    #: it, and without it every group enters the integer program (ADR-0299). Refused, not recommended.
    KELLY_GROUP_SCREEN = "lp"

    @classmethod
    def _gap_within(cls, solver, kelly):
        """Return whether a document certifies as tightly as a kelly method needs.

        The certification gaps and both HiGHS gaps are declared and no looser
        than the method's ``gap``; the HiGHS ``time_limit`` is declared and no
        shorter than the method's; a week that times out above the gap is
        skipped and listed (``timeout_policy`` return), not raised; HiGHS's
        ``mip_feasibility_tolerance`` is declared at
        :attr:`KELLY_MIP_FEASIBILITY_TOLERANCE` or tighter, the
        ``parity_tolerance`` is at least :attr:`KELLY_PARITY_FLOOR` and the
        ``group_screen`` is :attr:`KELLY_GROUP_SCREEN`.
        """
        gap, options = kelly["gap"], solver.get("solver_options") or {}
        # Explicit, both HiGHS gaps too: an absent mip gap is HiGHS's own default (looser than a kelly method's).
        return (solver.get("timeout_policy") == "return"
                and number_ok(options.get("time_limit")) and options["time_limit"] >= kelly["time_limit"]
                and number_ok(solver["absolute_gap"]) and solver["absolute_gap"] <= gap["absolute"]
                and number_ok(solver["relative_gap"]) and solver["relative_gap"] <= gap["relative"]
                and number_ok(options.get("mip_abs_gap")) and options["mip_abs_gap"] <= gap["absolute"]
                and number_ok(options.get("mip_rel_gap")) and options["mip_rel_gap"] <= gap["relative"]
                and number_ok(options.get("mip_feasibility_tolerance"))
                and options["mip_feasibility_tolerance"] <= cls.KELLY_MIP_FEASIBILITY_TOLERANCE
                and number_ok(solver.get("parity_tolerance")) and solver["parity_tolerance"] >= cls.KELLY_PARITY_FLOOR
                and solver.get("group_screen") == cls.KELLY_GROUP_SCREEN)

    @staticmethod
    def _risk_charge_valid(spec):
        """Return whether a risk_charge declaration is one the solver accepts."""
        from dskit.pipeline.libs.pyomo import DeviationCharge

        try:
            DeviationCharge.check_spec(spec)
        except ValueError:
            return False
        return True

    @staticmethod
    def _risk_charge(method):
        """Return the method's priced risk_charge, None when undeclared or kappa is 0."""
        spec = method.get("risk_charge")
        return spec if spec is not None and spec["price"] > 0 else None

    @staticmethod
    def _loss_row(items, spot, mult, hedge=None):
        """Return each item's per-contract terminal loss at an underlying price.

        ``hedge`` is ``None`` (today's row, bit for bit) or ``(units, reference)``: the held-share forward units per
        item and the level they settle against (ADR-0312 program mode), one number for every item or one per item
        (ADR-0320: each item's own side). The hedged loss is ``l_i(S) - u_i (S - F_ref,i)``; an item with
        ``u_i == 0`` keeps its unhedged value exactly.
        """
        row = [-i["sign"]*mult*max((i["strike"]-spot if i["right"] == "put"
                                    else spot-i["strike"]), 0.) for i in items]
        if hedge is None:
            return row
        units, reference = hedge
        references = reference if isinstance(reference, (list, tuple)) else [reference]*len(units)
        return [loss-u*(spot-ref) if u else loss for loss, u, ref in zip(row, units, references, strict=True)]

    @classmethod
    def _filled_scope(cls, shock):
        """Return whether a declared shock policy covers the filled account."""
        return shock is not None and shock.get("scope") == cls._FILLED_ACCOUNT

    @classmethod
    def _shock_rows(cls, shock, betas, metadata, groups, mult, funding, held=None):
        """Return one joint row per move: terminal loss net of premium at the shocked price.

        ``held`` maps each move to the open books' loss, which the row's upper
        bound leaves out of the budget (a held gain widens it).
        """
        upper = shock["loss_fraction"]*max(0., funding)
        terms = cls._move_terms(shock["moves"], betas, metadata, groups, mult)
        return [{"id": f"shock:{move}", "terms": terms[move],
                 "upper": upper if held is None else max(0., upper-held[str(move)])}
                for move in shock["moves"]]

    @staticmethod
    def _program_hedge(meta):
        """Return a candidate's ``(units, references)`` hedge (one reference per item) when program mode rewrote it, else ``None``."""
        hedge = meta.get("program_hedge")
        return None if hedge is None else (hedge["units"], hedge["references"])

    @classmethod
    def _move_terms(cls, moves, betas, metadata, groups, mult):
        """Return, per move, each candidate's terminal loss net of premium per contract at the shocked price.

        The one owner of the move arithmetic: the shock's joint rows and the
        kelly method's joint scenarios (which negate it into profit) read it.
        """
        import numpy as np

        return {move: {meta["id"]: (np.asarray(cls._loss_row(
                           meta["items"], max(0., meta["spot"]*(1.+betas[meta["symbol"]]*move)), mult,
                           cls._program_hedge(meta)))
                                    - np.asarray(group["credit"])).tolist()
                       for group, meta in zip(groups, metadata)}
                for move in moves}

    @staticmethod
    def _centred_scenarios(terms, moves, weights, quiet):
        """Return the kelly method's joint scenarios, each book's deviation centred on its forecast mean.

        ``terms[move][id]`` is a book's loss at the shocked spot net of its
        credit, ``terms[0.][id]`` the same at the spot: their difference is
        the book's profit deviation in that move, whose probability-weighted
        sum over the modelled moves is not zero (the no-move payoff is not the
        forecast mean; for short premium it is below it). Subtracting that
        mean from every scenario, the quiet cell included, makes the
        weighted deviation zero for each book, so the expected wealth is the
        forecast's. A move with no weight is not modelled; with none the
        quiet cell stands alone with no terms.
        """
        import numpy as np

        modelled = [move for move in moves if weights[str(move)] > 0]
        total = quiet+sum(weights[str(move)] for move in modelled)
        deviations = {move: {key: np.asarray(terms[0.][key])-np.asarray(row) for key, row in terms[move].items()}
                      for move in modelled}
        centre = {key: sum(weights[str(move)]*deviations[move][key] for move in modelled)/total
                  for key in terms[0.]} if modelled else {}
        return ([{"id": "market:0", "weight": quiet,
                  "terms": {key: (-mean).tolist() for key, mean in centre.items() if mean.any()}}]
                + [{"id": f"market:{move}", "weight": weights[str(move)],
                    "terms": {key: (row-centre[key]).tolist() for key, row in deviations[move].items()}}
                   for move in modelled])

    @classmethod
    def _joint_scenarios_valid(cls, method):
        """Return whether a kelly method's ``joint_scenarios`` may be declared.

        It needs a well-formed spec, the local search beside it (the sampled program is scored, never built), and no
        daily re-struck hedge (whose scenarios are seeded re-hedge paths per basket move, ADR-0316 A1, which the
        sampled set does not carry).
        """
        hedge = method.get("hedge")
        overlay = HEDGE_KINDS.get(hedge.get("kind")) if isinstance(hedge, dict) else None
        return (not joint_scenario_defects(method["kelly"][cls._JOINT_SCENARIOS])
                and isinstance(method["kelly"].get("local_search"), dict)
                and not (overlay is not None and overlay.REBALANCES))

    @staticmethod
    def _copula_rows(symbol, rows, end_before):
        """Return one symbol's ``copula_bars`` as ``{date: close}`` (a nonfinite or nonpositive close kept as NaN).

        Refused: a row of another symbol, a noncanonical or duplicate date, or a date at or after ``end_before`` (the
        last entry bound): the copula reads only dates strictly before each decision, and none after the entries.
        """
        out = {}
        for row in rows:
            day = row.get("date") if isinstance(row, dict) else None
            if (row.get("symbol") != symbol if isinstance(row, dict) else True) or not isinstance(day, str):
                raise ValueError("copula_bars contains another symbol or an undated row")
            try:
                canonical = date.fromisoformat(day).isoformat() == day
            except ValueError:
                canonical = False
            if not canonical or day in out or not day < end_before:
                raise ValueError("copula_bars holds a noncanonical, duplicate or post-entry date: "+symbol)
            close = row.get("close")
            out[day] = float(close) if number_ok(close) and close > 0 else math.nan
        return out

    def _joint_history(self, day, spec, names):
        """Return the copula's daily log returns strictly before ``day`` for ``names``, and the names it drops.

        Source: ``copula_bars`` when the study received them (the longer point-in-time history), else the study's
        ``bars`` over its history calendar. The reference dates are the source's dates before ``day`` that at least
        half of ``names`` carry (the history calendar for ``bars``); the last ``window + 1`` of them give the returns.
        A name missing any of those dates, or with a nonfinite return there, is dropped (and so are its candidates).
        Returns ``{"source", "names", "dropped", "matrix" ((M, names) array), "returns" (M), "first", "last"}``.
        """
        import numpy as np

        if self._copula_bars:
            source, closes = self.COPULA_BARS, {s: self._copula_bars[s] for s in names}
            counts = Counter(d for s in names for d in closes[s] if d < day)
            dates = sorted(d for d, k in counts.items() if 2*k >= len(names))
        else:
            source, closes = "bars", {s: self._bars[s] for s in names}
            dates = [d for d in self.history_calendar if d < day]
        dates = dates[-(spec["window"]+1):]
        kept, columns = [], []
        with np.errstate(divide="ignore", invalid="ignore"):
            for s in names:
                series = np.array([closes[s].get(d, math.nan) for d in dates], dtype=float)
                returns = np.diff(np.log(series))
                if len(dates) >= 2 and np.all(np.isfinite(returns)):
                    kept.append(s)
                    columns.append(returns)
        rows = max(0, len(dates)-1)
        return {"source": source, "names": kept, "dropped": [s for s in names if s not in kept],
                "matrix": np.column_stack(columns) if columns else np.zeros((rows, 0)), "returns": rows,
                "first": dates[0] if dates else None, "last": dates[-1] if dates else None}

    def _joint_week_history(self, day, spec, groups, metadata, record):
        """Read the joint-scenario history for the week's candidate names; drop the names it cannot cover.

        Returns ``(groups, metadata, history)`` without the dropped names' candidates. The counts in ``record`` are
        rewritten for the candidates the week can trade, ``record["kelly"]["joint_scenarios"]`` records the history,
        and a history too short for the spec makes the week a ``kelly_risk_input`` (status ``joint_insufficient_history``).
        """
        history = self._joint_history(day, spec, sorted({m["symbol"] for m in metadata}))
        if history["dropped"]:
            kept = [i for i, m in enumerate(metadata) if m["symbol"] not in history["dropped"]]
            groups, metadata = [groups[i] for i in kept], [metadata[i] for i in kept]
            record.update(candidate_books=len(groups), candidate_contracts=self._candidate_contracts(groups, metadata),
                          eligible_by_symbol=dict(Counter(m["symbol"] for m in metadata)))
            if self.pairs is not None:
                record["eligible_by_pair"] = dict(Counter(m["pair_id"] for m in metadata))
                record["fitted"] = sum(bool(m["method_fitted"]) for m in metadata)
                record["fallback"] = len(metadata)-record["fitted"]
            record["kelly"]["candidates"] = len(metadata)
        minimum = joint_scenario_generator(spec).minimum(self.params["correlation_min_pairs"])
        record["kelly"][self._JOINT_SCENARIOS] = {
            "history_source": history["source"], "history_returns": history["returns"],
            "history_first": history["first"], "history_last": history["last"], "history_minimum": minimum,
            "dropped": list(history["dropped"])}
        if record["kelly"]["status"] == "estimated" and history["returns"] < minimum:
            record["kelly"]["status"] = self._JOINT_SHORT
        return groups, metadata, history

    def _joint_utility(self, day, spec, program, configured, metadata, history, record):
        """Replace the scored program's basket-move scenarios by the spec's sampled joint scenarios (atom form).

        Each group's horizon is the sessions its DTE spans, counted back from ``day`` on the history calendar
        (:meth:`_horizon_sessions`: no future session is read). The toolkit derives each scenario's profit from the
        group's own loss rows, centred on the sampled mean, so every item's expectation stays its forecast's.
        """
        horizons = {dte: self._horizon_sessions(day, dte) for dte in sorted({int(meta["dte"]) for meta in metadata})}
        draw = joint_scenario_generator(spec).draw({
            "day": day, "names": history["names"], "returns": history["matrix"],
            "min_returns": self.params["correlation_min_pairs"],
            "groups": [{"id": g["id"], "name": meta["symbol"], "horizon": horizons[int(meta["dte"])],
                        "masses": g["masses"]} for g, meta in zip(configured, metadata, strict=True)]})
        program["utility"]["joint"] = []
        program["utility"]["atom_scenarios"] = {"weights": draw["weights"], "atoms": draw["atoms"]}
        record["kelly"][self._JOINT_SCENARIOS].update(draw["record"])

    def _horizon_sessions(self, day, days):
        """Return how many sessions the calendar holds in the ``days`` calendar days ending at ``day``, at least 1."""
        from datetime import date, timedelta

        start = (date.fromisoformat(day)-timedelta(days=days)).isoformat()
        return max(1, sum(start < d <= day for d in self.history_calendar))

    @staticmethod
    def _mean_dte(metadata):
        """Return the mean DTE of the week's candidates, each candidate counting once (0 for none).

        The move horizon is this, not the longest candidate's: a week of mostly short books must not be
        scaled to its one long expiry (60 days left the quiet regime 0.15 to 0.30 of the weight).
        """
        return sum(m["dte"] for m in metadata)/len(metadata) if metadata else 0

    def _move_weights(self, day, kelly, horizon_days, names=None):
        """Estimate each move's probability from the basket's trailing volatility, strictly before ``day``.

        The equal-weight basket of ``names`` (every symbol when None; the
        kelly week passes the names whose window is finite) and its daily
        log returns over ``beta_lookback`` sessions before ``day`` (the
        betas' own window) give a daily volatility, scaled by the square
        root of the sessions in ``horizon_days`` calendar days (the week's
        candidate-count-weighted mean DTE, rounded; ``_mean_dte``). A Student
        t with ``_KELLY_TAIL_DF`` degrees of freedom and that variance (scale
        sigma / sqrt(df / (df - 2))) assigns each move the mass of its cell on
        the real line: the cells are the Voronoi cells of ``log(1+move)`` and
        ``0`` (the quiet regime). Fewer returns than correlation_min_pairs is
        ``insufficient_history``; no name with a finite window, or a
        nonfinite basket, is ``nonfinite_history``; a zero volatility gives
        the moves no weight. Only those two statuses are refusals: neither is
        ``estimated``.
        """
        import numpy as np
        from dskit.pipeline.stats import student_t_sf

        returns, count = self._returns(day, kelly["beta_lookback"])
        sessions = self._horizon_sessions(day, int(round(horizon_days)))
        result = {"observations": count, "horizon_days": horizon_days, "horizon_sessions": sessions,
                  "tail_df": self._KELLY_TAIL_DF, "sigma_daily": None,
                  "weights": {str(move): 0. for move in kelly["moves"]}, "quiet": 1.,
                  "status": "insufficient_history"}
        if count < self.params["correlation_min_pairs"]:
            return result
        names = self.params["symbols"] if names is None else list(names)
        basket = np.mean([returns[s] for s in names], axis=0) if names else np.array([math.nan])
        if not np.all(np.isfinite(basket)):
            result["status"] = "nonfinite_history"
            return result
        daily = float(np.std(basket))
        sigma = daily*math.sqrt(sessions)
        result.update(sigma_daily=daily, status="estimated")
        if not math.isfinite(sigma) or sigma <= 0:
            return result
        df = self._KELLY_TAIL_DF
        scale = sigma/math.sqrt(df/(df-2.))
        points = sorted({0., *(math.log1p(move) for move in kelly["moves"])})
        edges = [-math.inf, *((a+b)/2. for a, b in zip(points, points[1:])), math.inf]

        def upper_tail(edge):
            return 1. if edge == -math.inf else 0. if edge == math.inf else student_t_sf(edge/scale, df)

        def cell(point):
            k = points.index(point)
            return upper_tail(edges[k])-upper_tail(edges[k+1])
        weights = {str(move): cell(math.log1p(move)) for move in kelly["moves"]}
        result.update(weights=weights, quiet=1.-sum(weights.values()))
        return result

    @staticmethod
    def _active_position(book):
        """Return the held terms, leaving entry terms intact for audit and fees."""
        return book.get("active_legs", book["legs"]), book.get("active_factor", book["factor"])

    def _settleable(self, meta):
        """Return whether a candidate's book can be marked and settled on its decision basis (ADR-0315 Amendment 2).

        The ledger's own conditions, asked before the solve: the expiry has a bar and a basis factor equal to the
        book's (:meth:`_settlements`), and no session between the decision and the expiry observes another basis or lacks a bar
        (:meth:`_ledger_pass`). A pinned split event of the name moves the expected basis from its effective day on,
        as :meth:`_apply_adjustments` converts the book. This reads the basis series AFTER the decision date: it
        only removes candidates, never prices one.
        """
        symbol, start, expiry, factor = meta["symbol"], meta["decision_date"], meta["expiry"], meta["factor"]
        factors, event = self._factors[symbol], self.adjustments.get(symbol)

        def same(day):
            converted = (event is not None and start < event.effective.isoformat() <= day
                         and math.isclose(factor, event.basis_before, rel_tol=1e-9))
            return math.isclose(factors.get(day, math.nan), event.basis_after if converted else factor, rel_tol=1e-9)

        bars = self._bars[symbol]
        return (expiry in bars and same(expiry)
                and all(same(day) for day in factors if start < day < expiry)
                and all(day in bars for day in self.calendar if start < day <= expiry))

    def _settleable_candidates(self, groups, metadata):
        """Return ``(groups, metadata, refusals)`` without the candidates :meth:`_settleable` refuses."""
        kept = [i for i, meta in enumerate(metadata) if self._settleable(meta)]
        held = set(kept)
        refusals = [{"symbol": meta["symbol"], "expiry": meta["expiry"], "reason": self._UNSETTLEABLE}
                    for i, meta in enumerate(metadata) if i not in held]
        return [groups[i] for i in kept], [metadata[i] for i in kept], refusals

    @staticmethod
    def _short_call_at_exercise(leg, spot):
        """Return whether ``leg`` sells a call at a ``price`` at or below its exercise value ``max(spot - strike, 0)`` (ADR-0320).

        ``price`` is the decision item's (mid less half-spread, the bid up to float order) or the fill bid; a price
        within :data:`_EXERCISE_FLOAT_ORDER` above the intrinsic counts as at it, so both tests agree on a bid AT it.
        """
        from dskit.pipeline.option_structures import leg_intrinsic

        return (leg["sign"] < 0 and leg["right"] == "call"
                and leg["price"] <= leg_intrinsic("call", float(leg["strike"]), float(spot))
                + WeeklyOptionPortfolioStudy._EXERCISE_FLOAT_ORDER)

    @staticmethod
    def _sold_in_the_money(leg, spot):
        """Return whether ``leg`` sells an option strictly in the money at ``spot`` (ADR-0323).

        A sold put struck above spot or a sold call struck below it; a strike at spot is not in the money.
        """
        strike = float(leg["strike"])
        return leg["sign"] < 0 and ((leg["right"] == "put" and strike > spot)
                                    or (leg["right"] == "call" and strike < spot))

    @classmethod
    def _above_exercise_candidates(cls, groups, metadata):
        """Return ``(groups, metadata, refusals, cut)`` without the short-call items sold at or below exercise value.

        :meth:`_cut_items` with :meth:`_short_call_at_exercise`; a group left empty is refused ``short_call_at_exercise``.
        """
        return cls._cut_items(groups, metadata, cls._short_call_at_exercise, cls._AT_EXERCISE)

    @classmethod
    def _in_the_money_candidates(cls, groups, metadata):
        """Return ``(groups, metadata, refusals, cut)`` without the items that sell an option in the money (ADR-0323).

        :meth:`_cut_items` with :meth:`_sold_in_the_money`; a group left empty is refused ``short_in_the_money``.
        """
        return cls._cut_items(groups, metadata, cls._sold_in_the_money, cls._IN_THE_MONEY)

    @staticmethod
    def _option_credit(sign, price, mult, fee):
        """Return one option contract's credit: the premium received (``sign`` -1) or paid (+1) at ``price``, less its fee."""
        return -sign*price*mult-fee

    @staticmethod
    def _premium_cover_coefficient(sign, credit, beta):
        """Return one contract's term in ADR-0324's cover row: its cost ``-credit`` when bought, ``-beta x credit`` when sold."""
        return -credit if sign > 0 else -beta*credit

    def _with_book_rows(self, groups, metadata, rows):
        """Return the groups, each with ``rows(meta, credits, mult)`` appended to its linear rows (inputs never mutated).

        ``credits`` are the items' :meth:`_option_credit` at their decision prices (the program's own credit before
        any hedge cost; a hedged twin is the same option, so the same credit) and ``mult`` the node's multiplier: the
        one seam ADR-0324's cover row and ADR-0325's floor rows are built through.
        """
        out = []
        for group, meta in zip(groups, metadata, strict=True):
            solver = self._nodes[meta["symbol"]].params["solver"]
            mult = solver["multiplier"]
            credits = [self._option_credit(item["sign"], item["price"], mult, solver["fee_per_contract_usd"])
                       for item in meta["items"]]
            out.append({**group, "linear_rows": [*group["linear_rows"], *rows(meta, credits, mult)]})
        return out

    def _premium_cover_candidates(self, groups, metadata, beta):
        """Return the groups, each with ADR-0324's cover row appended (``sum_i term_i q_i <= 0``; inputs never mutated).

        Each item's term is :meth:`_premium_cover_coefficient` of its decision credit (:meth:`_with_book_rows`).
        """
        return self._with_book_rows(groups, metadata, lambda meta, credits, _mult: [{
            "coefficients": [self._premium_cover_coefficient(item["sign"], credit, beta)
                             for item, credit in zip(meta["items"], credits, strict=True)], "upper": 0.}])

    @staticmethod
    def _credit_floor_coefficient(credit, loss, rho):
        """Return one contract's term in an ADR-0325 floor row: ``rho x (loss - credit) - credit``.

        ``loss`` is the contract's terminal loss at the row's kink, ``credit`` its decision credit.
        """
        return rho*loss-(1.+rho)*credit

    @classmethod
    def _credit_floor_rows(cls, items, credits, mult, hedge, rho):
        """Return ADR-0325's floor rows for one group: one per kink ``s`` in 0 and every strike, each ``<= 0``.

        Row ``s`` reads ``rho x (L_s . q - c . q) - c . q``, ``L_s`` the study's one :meth:`_loss_row` (with the
        program's ``hedge``, ``(units, references)``, or ``None``) and ``c`` the decision ``credits``. The worst-case
        loss ``max_s (L_s . q - c . q)`` is :func:`structure_max_loss` (its kinks; the group's slope row bounds it
        above the top strike), so all rows together hold ``c . q >= rho x max loss`` exactly.
        """
        return [{"coefficients": [cls._credit_floor_coefficient(credit, loss, rho)
                                  for credit, loss in zip(credits, cls._loss_row(items, s, mult, hedge), strict=True)],
                 "upper": 0.}
                for s in [0., *sorted({item["strike"] for item in items})]]

    def _credit_floor_candidates(self, groups, metadata, rho):
        """Return the groups, each with :meth:`_credit_floor_rows` appended (inputs never mutated; ADR-0325).

        A program-hedged group's rows read its items' held-share units at each item's own reference (the rewrite's
        loss rows); its hedge costs stay outside the credit, as in the recorded ``decision_credit`` and ``max_loss``.
        """
        def rows(meta, credits, mult):
            program = meta.get("program_hedge")
            hedge = None if program is None else (program["units"], program["references"])
            return self._credit_floor_rows(meta["items"], credits, mult, hedge, rho)
        return self._with_book_rows(groups, metadata, rows)

    def _fill_credit_floor(self, filled, rho):
        """Return ``credit_below_floor`` when a filled book's ``credit`` is under rho x its ``max_loss``, else ``None``.

        The book's fill credit and its (hedged, once attached) maximum loss, within the program's ``parity_tolerance``;
        an unbounded loss is under any floor.
        """
        short = rho*filled["max_loss"]-filled["credit"]
        return self._BELOW_FLOOR if short > self.params["solver"]["parity_tolerance"] else None

    def _fill_premium_uncovered(self, filled, beta):
        """Return ``premium_uncovered`` when the filled book breaks ADR-0324's cover row at its fill prices, else ``None``.

        The row's own terms at each leg's ``fill_price``, within the program's ``parity_tolerance`` (the tolerance its
        rows are held to).
        """
        solver = self._nodes[filled["symbol"]].params["solver"]
        activity = sum(leg["quantity"]*self._premium_cover_coefficient(
                           leg["sign"], self._option_credit(leg["sign"], leg["fill_price"], solver["multiplier"],
                                                            solver["fee_per_contract_usd"]), beta)
                       for leg in filled["legs"] if leg["quantity"])
        return self._PREMIUM_UNCOVERED if activity > self.params["solver"]["parity_tolerance"] else None

    @staticmethod
    def _cut_items(groups, metadata, flagged, reason):
        """Return ``(groups, metadata, refusals, cut)`` without the items ``flagged(item, spot)`` marks.

        ``spot`` is the group's decision ``spot``. Each flagged item is cut from its group through the one per-item
        cutter (:meth:`ReplayHedge.restrict`; the inputs are never mutated); ``cut`` counts them and a group left
        empty is refused ``reason``.
        """
        out_groups, out_meta, refusals, cut = [], [], [], 0
        for group, meta in zip(groups, metadata, strict=True):
            keep = [i for i, item in enumerate(meta["items"]) if not flagged(item, meta["spot"])]
            cut += len(meta["items"]) - len(keep)
            if not keep:
                refusals.append({"symbol": meta["symbol"], "expiry": meta["expiry"], "reason": reason})
                continue
            group, meta, _ = ReplayHedge.restrict(group, meta, [None] * len(meta["items"]), keep)
            out_groups.append(group)
            out_meta.append(meta)
        return out_groups, out_meta, refusals, cut

    def _apply_adjustments(self, account, day, charge):
        """Convert every affected open book before today's account activity."""
        mult = self.params["bridge"]["solver"]["multiplier"]
        tolerance = max(1e-6, self.params["solver"]["parity_tolerance"])
        for event in self.adjustments.values():
            if event.effective.isoformat() != day:
                continue
            symbol = event.symbol
            position = [b for b in account.open.values() if b["symbol"] == symbol]
            if not position:
                continue
            prior = self.history_calendar[self.history_calendar.index(day)-1]
            if (not math.isclose(self._factors[symbol].get(prior, math.nan),
                                 event.basis_before, rel_tol=1e-9)
                    or not math.isclose(self._factors[symbol].get(day, math.nan),
                                        event.basis_after, rel_tol=1e-9)):
                raise ValueError("split basis transition differs from pinned event")
            staged = []
            for book in position:
                if (book.get("applied_adjustments")
                        or not math.isclose(book["factor"], event.basis_before, rel_tol=1e-9)):
                    raise ValueError("split book has incompatible entry basis")
                original = tuple((leg["right"], leg["sign"]*leg["quantity"]) for leg in book["legs"])
                signed, strikes = event.convert(original, [leg["strike"] for leg in book["legs"]])
                active = [{"right": right, "sign": 1 if quantity > 0 else -1,
                           "quantity": abs(quantity), "strike": strike}
                          for (right, quantity), strike in zip(signed, strikes, strict=True)]
                node = self._nodes[symbol]
                for leg in active:
                    raw = self._quotes[symbol].get((day, book["expiry"], leg["right"], leg["strike"]))
                    if node._usable_quote(raw, event.basis_after) is None:
                        raise ValueError("missing or unusable converted split quote")
                loss = structure_max_loss(signed, strikes, book["credit"], mult)
                reserve = self._floor(max(0., loss, -book["credit"]), charge, active, mult)
                if (not math.isclose(loss, book["max_loss"], rel_tol=1e-9, abs_tol=tolerance)
                        or not math.isclose(reserve, book["reserve"], rel_tol=1e-9,
                                            abs_tol=tolerance)):
                    raise ValueError("split changed economic loss or capital reserve")
                staged.append((book, active))
            for book, active in staged:
                book["active_legs"] = active
                book["active_factor"] = event.basis_after
                book["applied_adjustments"] = [event.record()]

    def _account_shock(self, books, day, shock, hedged=False):
        """Return the betas and each move's net terminal loss of books at the day's close.

        Each book loses its fee-adjusted credit plus multiplier times its
        payoff at max(0, close x (1 + beta x move)), the close in the book's
        basis and beta from strictly earlier sessions. The losses are None when
        a required input is missing or nonfinite, or the day's observed basis
        is not the book's, so the caller fails closed. ``hedged`` (a program-mode hedge) adds each hedged book's
        forward leg, net of its trade costs, at the shocked level: the gate sees the hedged risk.
        """
        from dskit.pipeline.option_structures import structure_payoff

        estimate = self._betas(day, shock["beta_lookback"])
        mult = self.params["bridge"]["solver"]["multiplier"]
        losses = {str(move): 0. for move in shock["moves"]}
        for book in books:
            symbol = book["symbol"]
            active, factor = self._active_position(book)
            close, observed = self._bars[symbol].get(day), self._factors[symbol].get(day)
            if (not number_ok(close) or close <= 0 or not number_ok(factor) or factor <= 0
                    or not number_ok(book["credit"])
                    or not number_ok(observed) or not math.isclose(observed, factor, rel_tol=1e-9)):
                return estimate, None
            legs = [(leg["right"], leg["sign"]*leg["quantity"]) for leg in active]
            strikes = [leg["strike"] for leg in active]
            for move in shock["moves"]:
                spot = max(0., close/factor*(1.+estimate["betas"][symbol]*move))
                losses[str(move)] -= book["credit"]+mult*structure_payoff(legs, spot, strikes)
                if hedged and book.get("hedge", {}).get("units"):
                    losses[str(move)] -= ReplayHedge.net_settle(book["hedge"], spot)
        if not all(math.isfinite(v) for v in losses.values()):
            return estimate, None
        return estimate, losses

    def _postfill_shock(self, account, day, shock, survivors, refusals, hedged=False):
        """Recompute the account's terminal loss with the surviving fills before admission."""
        limit = shock["loss_fraction"]*max(0., account.funding)
        tolerance = self.params["solver"]["parity_tolerance"]
        estimate, held = self._account_shock(list(account.open.values()), day, shock, hedged)
        _, losses = self._account_shock([*account.open.values(), *survivors], day, shock, hedged)
        existing = None if held is None else any(v > limit+tolerance for v in held.values())
        if held is None or losses is None:
            status = "shock_risk_input"
        elif any(v > limit+tolerance for v in losses.values()):
            status = "shock_risk_limit"
        elif not survivors:
            status = "no_survivors"
        else:
            status = "admissible"
        return {"date": day, "funding": account.funding, "limit": limit,
                "betas": dict(estimate["betas"]), "observations": estimate["observations"],
                "survivors": [b["id"] for b in survivors], "refusals": refusals,
                "held_ids": sorted(account.open), "held": held, "losses": losses,
                "existing_breach": existing, "status": status}

    @staticmethod
    def _shock_losses(rows, metadata, quantities):
        """Return each row's terminal loss of the selected quantities, keyed by its move."""
        return {row["id"].split(":", 1)[1]: float(sum(
                    sum(c*q for c, q in zip(row["terms"][meta["id"]], quantities[i]))
                    for i, meta in enumerate(metadata))) for row in rows}

    @staticmethod
    def _charge_coefficients(charge, items, mult):
        """Return one reserve row per declared floor, in solver item order."""
        rows = []
        if charge["reserve_per_contract"]:
            rows.append([charge["reserve_per_contract"]]*len(items))
        if charge["short_notional_fraction"]:
            rows.append([charge["short_notional_fraction"]*i["strike"]*mult if i["sign"] < 0 else 0.
                         for i in items])
        return rows

    @classmethod
    def _floor(cls, reserve, charge, legs, mult):
        """Apply the one capital-charge floor the solver, books, fills and ledger share."""
        floors = [sum(row[j]*leg["quantity"] for j, leg in enumerate(legs))
                  for row in cls._charge_coefficients(charge, legs, mult)]
        return max(reserve, *floors) if floors else reserve

    def _components(self, day):
        """Build connected components from strictly earlier adjusted returns."""
        import numpy as np

        if day in self._component_cache:
            return self._component_cache[day]
        p, symbols = self.params, self.params["symbols"]
        returns, observations = self._returns(day, p["correlation_lookback"])
        parent = {s: s for s in symbols}
        def root(s):
            while parent[s] != s:
                s = parent[s]
            return s
        edges = []
        for i, a in enumerate(symbols):
            for b in symbols[i+1:]:
                x, y = returns[a], returns[b]
                missing = len(x) < p["correlation_min_pairs"] or np.std(x) == 0 or np.std(y) == 0
                corr = None if missing else float(np.corrcoef(x, y)[0, 1])
                if missing or not math.isfinite(corr) or abs(corr) >= p["correlation_threshold"]:
                    parent[root(a)] = root(b)
                    edges.append([a, b, corr])
        groups = {}
        for s in symbols:
            groups.setdefault(root(s), []).append(s)
        result = {"groups": sorted(groups.values()), "pairs": edges, "observations": observations}
        self._component_cache[day] = result
        return result

    @classmethod
    def _declared_components(cls, method):
        """ADR-0326: the method's declared groups as the components object the caps, the fill and the record read.

        ``groups`` has :meth:`_components`' shape (each group's sorted members, the groups sorted); ``labels`` maps each
        label to its sorted members and ``source`` says the groups were declared, not estimated. No history is read.
        """
        declared = method[cls._COMPONENT_GROUPS]
        return {"groups": sorted(sorted(members) for members in declared.values()),
                "labels": {label: sorted(members) for label, members in sorted(declared.items())},
                "source": "declared"}

    @staticmethod
    def _component_groups_valid(groups, symbols):
        """Return whether ``groups`` partitions ``symbols`` exactly under nonempty string labels.

        Each label maps to a nonempty list of nonempty string symbols; no symbol is listed twice (within or across
        groups), none is missing and none is outside ``symbols``.
        """
        if not isinstance(groups, dict):
            return False
        members = []
        for label, names in groups.items():
            if (not isinstance(label, str) or not label or not isinstance(names, list) or not names
                    or any(not isinstance(s, str) or not s for s in names)):
                return False
            members.extend(names)
        return len(members) == len(set(members)) and set(members) == set(symbols)

    def _returns(self, day, lookback):
        """Return each name's trailing log returns from sessions strictly before the day."""
        import numpy as np

        past = [d for d in self.history_calendar if d < day][-lookback-1:]
        returns = {s: np.diff(np.log(np.array([self._bars[s][d] for d in past], dtype=float)))
                   for s in self.params["symbols"]}
        return returns, max(0, len(past)-1)

    def _betas(self, day, lookback):
        """Estimate each name's beta on the equal-weight basket from strictly earlier sessions."""
        import numpy as np

        if (day, lookback) in self._beta_cache:
            return self._beta_cache[day, lookback]
        symbols = self.params["symbols"]
        returns, count = self._returns(day, lookback)
        result = {"betas": self._fit_betas(returns, symbols, count), "observations": count}
        self._beta_cache[day, lookback] = result
        return result

    def _fit_betas(self, returns, symbols, count):
        """Fit each name's beta on the equal-weight basket of ``symbols``; all 1.0 when the window cannot fit them."""
        import numpy as np

        betas = {s: 1. for s in symbols}
        if count >= self.params["correlation_min_pairs"] and symbols:
            market = np.mean([returns[s] for s in symbols], axis=0)
            variance = float(np.var(market))
            if variance > 0:
                fitted = {s: float(np.mean((returns[s]-returns[s].mean())*(market-market.mean()))/variance)
                          for s in symbols}
                if all(math.isfinite(b) for b in fitted.values()):
                    betas = fitted
        return betas

    def _kelly_estimate(self, day, lookback):
        """Return the betas of the names whose window is finite, the names dropped for a nonfinite bar, and the count.

        A nonfinite return (a NaN or non-positive bar that reached the
        window) drops that name from the basket and from the week's
        candidates, visibly, instead of blanking the week.
        """
        import numpy as np

        returns, count = self._returns(day, lookback)
        finite = [s for s in self.params["symbols"] if np.all(np.isfinite(returns[s]))]
        dropped = [s for s in self.params["symbols"] if s not in finite]
        return {"betas": self._fit_betas(returns, finite, count), "observations": count,
                "dropped": dropped, "names": finite}

    def _prepare_identity_now(self):
        """The prepared-week key's fixed part, or None when a producing function is not this code's own.

        It names the code (every source file of this package and of ``dskit.pipeline``, so any edit is a new key),
        the runtime versions and every study parameter but ``methods`` (the bridge, clocks, pairs and node
        parameters that :meth:`_prepare_week` reads; the methods never reach it).
        """
        from pathlib import Path
        import dskit.pipeline
        from dskit.pipeline.base import value_hash
        from dskit.pipeline.value_cache import runtime_versions, source_digest

        own = WeeklyOptionPortfolioStudy.__dict__
        if (any(own.get(name) is not original for name, original in _PREPARE_FUNCTIONS.items())
                or any(getattr(type(self), name) is not getattr(WeeklyOptionPortfolioStudy, name)
                       for name in _PREPARE_FUNCTIONS)
                or any(getattr(node._prepare, "__func__", None) is not _NODE_PREPARE
                       or type(node).CDF_NOISE != _AllQuotedOptionContext.CDF_NOISE
                       for node in self._nodes.values())
                or _SQLiteQuoteView.__dict__.get("iter_for") is not _QUOTE_ITER_FOR):
            return None  # a replaced producer (a test double, a subclass) is recomputed, never cached
        if self._prepare_identity is None:
            pipeline = Path(dskit.pipeline.__file__).parent
            files = {*Path(__file__).parent.glob("*.py"), *pipeline.glob("*.py"), *(pipeline/"libs").glob("*.py")}
            # Plus the imported-module closure: every loaded module of this repository (so a helper in any dskit or
            # index_options module a producer calls moves the key), tests excluded.
            root = pipeline.parent.parent.resolve()
            for module in list(sys.modules.values()):
                name = getattr(module, "__file__", None)
                if name and name.endswith(".py"):
                    path = Path(name).resolve()
                    if root in path.parents and "tests" not in path.relative_to(root).parts:
                        files.add(path)
            self._prepare_identity = [source_digest(files), runtime_versions("numpy", "scipy", "highspy"),
                                      value_hash({k: v for k, v in self.params.items() if k != "methods"})]
        return self._prepare_identity

    def _prepared_key(self, day):
        """The content key of ``day``'s prepared week, or None when the week is not cacheable.

        Beside the fixed part it digests, per symbol in order, everything :meth:`_prepare_week` reads for the day:
        every context row of the day (a superset of the eligible ones), their forecast rows, the day's basis factor
        and the quotes: the SQLite index's verified content digest, or the day's in-memory quote rows.
        """
        from dskit.pipeline.value_cache import key_digest

        if self._prepared_store is None:
            return None
        identity = self._prepare_identity_now()
        if identity is None:
            self._prepared_store.count_uncacheable()
            return None
        parts = []
        for symbol in self.params["symbols"]:
            contexts = [[e, c] for (d, e), c in self._contexts[symbol].items() if d == day]
            forecasts = [[e, self._forecasts[symbol][day, e]] for e, _c in contexts
                         if (day, e) in self._forecasts[symbol]]
            view = self._quotes[symbol]
            quotes = ({"sqlite_sha256": view.index.digest} if isinstance(view, _SQLiteQuoteView)
                      else {"rows": [[list(k), r] for k, r in self._by_day[symbol].get(day, {}).items()]})
            parts.append([symbol, contexts, forecasts, self._factors[symbol].get(day), quotes])
        try:
            return key_digest("mio-prepared-week/1", identity, day, parts)
        except (TypeError, ValueError):
            self._prepared_store.count_uncacheable()
            return None  # a non-JSON or non-finite input is recomputed, never cached

    @staticmethod
    def _prepared_shape(found):
        return (type(found) is tuple and len(found) == 3 and all(type(part) is list for part in found)
                and all(type(g) is dict for g in found[0]) and all(type(m) is dict for m in found[1]))

    def _prepare(self, day):
        """Collect every eligible expiry and strike using only date-D rows (:meth:`_prepare_week`), once per content.

        With a shared cache (``cache_root``) the week is read back from a content-addressed, digest-verified entry
        keyed by :meth:`_prepared_key`, so the replay pass and later runs of the same quarter do not re-project
        the quotes: the value is the exact object :meth:`_prepare_week` returned (types, floats and sharing kept).
        Any miss, refusal or uncacheable week recomputes; a computed week is stored before anyone can mutate it.
        """
        from dskit.pipeline.value_cache import MISS

        if day in self._prepared_cache:
            return self._prepared_cache[day]
        key = self._prepared_key(day)
        result = MISS
        if key is not None:
            result = self._prepared_store.load(key)
            if result is not MISS and not self._prepared_shape(result):
                result = MISS
        if result is MISS:
            result = self._prepare_week(day)
            if key is not None:
                self._prepared_store.store(key, result)
        # Keep only the latest date; past weekly matrices can be recomputed.
        self._prepared_cache = {day: result}
        return result

    def _prepare_week(self, day):
        """Collect every eligible expiry and strike using only date-D rows."""
        from datetime import date
        import numpy as np

        groups, metadata, refusals = [], [], []
        require_live = self.params.get("require_fill_before_expiry", False)
        fill_day = next((session for session in self.calendar if session > day), None) if require_live else None
        for symbol in self.params["symbols"]:
            node = self._nodes[symbol]
            available = [(e, c) for (d, e), c in self._contexts[symbol].items()
                         if d == day and (d, e) in self._forecasts[symbol]
                         and self._pair(symbol, d, e) is not None
                         and c["settlement_date"] == e
                         and (not self.clocks or e < self.clocks["tail_end_before"])]
            if not available:
                refusals.append({"symbol": symbol, "reason": "no_eligible_forecast_expiry"})
            for expiry, context in sorted(available):
                if require_live and fill_day is None:
                    refusals.append({"symbol": symbol, "expiry": expiry, "reason": "no_fill_session"})
                    continue
                if require_live and expiry <= fill_day:
                    refusals.append({"symbol": symbol, "expiry": expiry, "reason": "expiry_not_after_fill",
                                     "fill_date": fill_day})
                    continue
                forecast = self._forecasts[symbol][day, expiry]
                try:
                    quote_view = self._quotes[symbol]
                    day_quotes = (quote_view.iter_for(day, expiry)
                                  if isinstance(quote_view, _SQLiteQuoteView)
                                  else self._by_day[symbol].get(day, {}))
                    prepared, projection = node._prepare(
                        forecast, context, day, expiry, day_quotes,
                        {day: self._factors[symbol].get(day)}, cdf_noise=node.CDF_NOISE)
                except ValueError as exc:
                    allowed = {"insufficient_eligible_legs", "missing spot, scale or basis"}
                    if forecast.get("fitted") is False:
                        allowed.add("method_not_fitted")
                    if str(exc) not in allowed:
                        raise
                    refusals.append({"symbol": symbol, "expiry": expiry, "reason": str(exc)})
                    continue
                items, physical = [], {}
                for role in ("LP", "SP", "LC", "SC"):
                    for contract in prepared["legs"][role]:
                        right = "put" if role in ("LP", "SP") else "call"
                        sign = 1 if role in ("LP", "LC") else -1
                        strike = prepared["grid"][contract["index"]]
                        price = contract["price"]+sign*contract["haircut"]
                        item = {"right": right, "strike": strike, "sign": sign,
                                "price": price, "capacity": contract["max_quantity"]}
                        physical.setdefault((right, strike), []).append(len(items))
                        items.append(item)
                mult = node.params["solver"]["multiplier"]
                fee = node.params["solver"]["fee_per_contract_usd"]
                credit = np.array([self._option_credit(i["sign"], i["price"], mult, fee) for i in items])
                losses = [self._loss_row(items, s, mult) for s in prepared["grid"]]
                # This is the linear epigraph of the shared maximum-loss owner;
                # the selected book is checked independently against that owner.
                reserves = [(np.asarray(self._loss_row(items, s, mult))-credit).tolist()
                            for s in [0., *sorted({i["strike"] for i in items})]]
                reserves.append((-credit).tolist())
                key = f"{day}:{symbol}:{expiry}"
                groups.append({"id": key, "grid": prepared["grid"], "masses": prepared["masses"],
                    "radius": 0., "scale": prepared["spot"], "credit": credit.tolist(),
                    "losses": losses, "capacity": [i["capacity"] for i in items],
                    "exclusive": [v for v in physical.values() if len(v) == 2],
                    "reserve_rows": reserves,
                    "linear_rows": [{"coefficients": [-i["sign"] if i["right"] == "call" else 0.
                                                      for i in items], "upper": 0.}]})
                metadata.append({"id": key, "symbol": symbol, "expiry": expiry, "decision_date": day,
                    "dte": (date.fromisoformat(expiry)-date.fromisoformat(day)).days,
                    "factor": self._factors[symbol][day], "spot": prepared["spot"],
                    "items": items, "projection": projection, "method_fitted": forecast["fitted"]})
                if "cdf_noise_raised" in projection:
                    # Kept beside the projection (which the books drop) so a repaired row stays traceable.
                    metadata[-1]["cdf_noise_raised"] = projection["cdf_noise_raised"]
                if self.pairs is not None:
                    metadata[-1]["pair_id"] = self._pair(symbol, day, expiry)
        return groups, metadata, refusals

    def _group_scale(self, method, group, meta):
        """Return the group's W1 scale: the spot, or the spot x the row's reference_scale when asked."""
        if "radius_scale" not in method:
            return group["scale"]
        context = self._contexts[meta["symbol"]][meta["decision_date"], meta["expiry"]]
        return group["scale"]*float(context["reference_scale"])

    def _limits(self, account, method, components, solve=False, stage1=False):
        """Use one remaining-headroom policy at decision and next-session fill.

        ``solve`` is the decision's program only: a kelly method then keeps ``cash_buffer`` of funding out of
        the cash row, so the next session's reprice of the books has room before the fill's own (whole) limit.
        ``stage1`` (ADR-0307) asks a local-search kelly method for its start program's caps: the dollar formulation's
        (weekly, per-name and component caps), as a sized arm's stage 1 has them. ADR-0326: a kelly method's group cap
        (``component_fraction`` over its declared ``components``) adds one row per group at the decision and the fill;
        a declared ``cap_buffer`` keeps (1 - cap_buffer) of each name cap below 1 and of each group cap in both decision
        programs (``solve``, stage one included), for the cash buffer's reason. The cash and weekly rows, the fill and
        the existing-breach rule (``solve`` False) are untouched by it.
        """
        symbols = self.params["symbols"]
        kelly = self._kelly(method)
        name_cap, group_cap = method["name_fraction"], method["component_fraction"]
        cap_buffer = (kelly or {}).get(self._CAP_BUFFER) if solve else None
        if cap_buffer is not None:
            # ADR-0326: the decision's room under each whole cap; a name fraction of 1 (no name cap) stays whole.
            name_cap = name_cap*(1.-cap_buffer) if name_cap < 1 else name_cap
            group_cap = None if group_cap is None else group_cap*(1.-cap_buffer)
        if kelly is not None and not stage1:
            # The cash rule: new reserves within funding less open reserves (portfolio_fraction is 1).
            held_back = kelly["cash_buffer"] if solve else 0.
            limits = [{"members": symbols,
                       "upper": account.remaining(symbols, method["portfolio_fraction"]-held_back)}]
            if method["name_fraction"] < 1:
                # ADR-0321: the opt-in hard per-name cap: each name's open plus new reserve within name_fraction of funding,
                # at the decision and at the fill alike (the cash buffer is the cash row's alone; a declared cap_buffer
                # holds back its own share of this row at the decision, ADR-0326).
                limits.extend({"members": [s], "upper": account.remaining([s], name_cap)} for s in symbols)
            if group_cap is not None:
                # ADR-0326: the declared-group cap: each group's open plus new reserve within component_fraction
                # of funding, at the decision and at the fill alike.
                limits.extend({"members": members, "upper": account.remaining(members, group_cap)}
                              for members in components["groups"])
            return limits
        if self._sizer(method) is not None and not solve:
            # The fill admits a sizer's books under the cash rule alone: the growth program sized them past the dollar
            # caps on purpose, and a weekly or per-name cap at admission would undo it. The decision's own program
            # (``solve``) keeps every stage-1 cap, so the selection is the locked formulation's (ADR-0300).
            return [{"members": symbols, "upper": account.remaining(symbols, method["portfolio_fraction"])}]
        limits = [{"members": symbols, "upper": account.remaining(symbols, method["portfolio_fraction"])},
                  {"members": symbols, "upper": max(0., account.funding)*self.params["weekly_fraction"]}]
        limits.extend({"members": [s], "upper": account.remaining([s], name_cap)}
                      for s in symbols)
        if group_cap is not None:
            limits.extend({"members": members,
                           "upper": account.remaining(members, group_cap)}
                          for members in components["groups"])
        return limits

    @staticmethod
    def _caps(limits, metadata):
        """Translate economic name limits to the current optimizer group identities."""
        caps = []
        for limit in limits:
            keys = [m["id"] for m in metadata if m["symbol"] in limit["members"]]
            if keys:
                caps.append({"groups": keys, "upper": max(0., limit["upper"])})
        return caps

    def _strategy_records(self, kelly, strategy, selection):
        """ADR-0302: a kelly week's ``search`` and ``warm_start`` records, for the keys its method declares.

        A live solve takes them from the solver (``last_search``, ``last_warm_start``); a recorded replay from the
        recorded week's ``kelly`` record, a derived one from the foreign entry's ``kelly_strategy``: no replay solves,
        so what the search and the warm start did is evidence carried with the decision. Every route's records are
        checked against the decision they explain (:meth:`_check_strategy`); a policy week (no solve) records None.
        """
        import copy

        route, source = strategy
        declared = [key for key in self._KELLY_STRATEGY_KEYS if key in kelly]
        if route == "policy":
            return {key: None for key in declared}
        if not isinstance(source, dict) or any(key not in source for key in declared):
            raise ValueError("a kelly week lacks its search or warm-start record")
        out = {key: copy.deepcopy(source[key]) for key in declared}
        self._check_strategy(kelly, out, selection)
        return out

    def _check_strategy(self, kelly, out, selection):
        """Refuse a search or warm-start record that contradicts its declaration or the decision it explains.

        The search: its seed is the declared one; at most the declared iterations ran (all of them when the budget
        is exhausted); the accepted neighbourhoods are in iteration order, each at most ``neighbourhood`` groups, each
        strictly better by exact utility than the one before, the last the value after; and when no solve followed
        it (a declined or relaxation-certified week) the value after is the traded selection's value (or, when an
        over-cap warm start kept a better incumbent, the value that warm start began from); on a certified week the
        certification started from it, so the traded value is no worse. A week whose relaxation solved always has a
        search record (one that never ran has no value before); ``halted_by`` is None or "clock" (then the budget
        is not exhausted), ``failed`` counts neighbourhoods within those run, ``seconds`` is finite and nonnegative,
        ``allowance`` (the search's clock share) None or finite and nonnegative, and never None on a clock halt.
        The warm start: present only when a certification ran (so a certified week has one, a relaxation-decided week
        none); a declined week that ran one ran it above the action limit; nothing accepted that was not supplied;
        ``kept`` only on a declined over-cap week stopped deterministically, whose kept value beats its start and is
        the traded value; a declined week that kept nothing trades the start.
        """
        from dskit.pipeline.libs.pyomo import TransportPortfolioSolve

        tol = self.params["solver"]["parity_tolerance"]
        certificate = (selection.get("certificates") or [{}])[0]
        outcome = certificate.get("strategy_outcome")
        traded = selection.get("candidate") if "timeout" in selection else selection
        value = traded.get("value") if isinstance(traded, dict) else None
        bad = ValueError("recorded kelly search or warm-start record differs from its decision")
        w = out.get("warm_start")
        kept = isinstance(w, dict) and w.get("kept") is True
        if "search" in out and out["search"] is None and outcome != "relaxation_failed":
            raise bad
        if "search" in out and out["search"] is not None:
            s, declared = out["search"], kelly["search"]
            if (not isinstance(s, dict) or set(s) != set(TransportPortfolioSolve.SEARCH_RECORD_KEYS)
                    or type(s["seed"]) is not int or s["seed"] != declared["seed"]
                    or type(s["iterations"]) is not int or not 0 <= s["iterations"] <= declared["iterations"]
                    or type(s["improved"]) is not bool or type(s["budget_exhausted"]) is not bool
                    or (s["budget_exhausted"] and s["iterations"] != declared["iterations"])
                    or s["halted_by"] not in (None, "clock") or (s["budget_exhausted"] and s["halted_by"] is not None)
                    or type(s["failed"]) is not int or not 0 <= s["failed"] <= s["iterations"]
                    or not number_ok(s["seconds"]) or s["seconds"] < 0
                    or (s["allowance"] is not None and (not number_ok(s["allowance"]) or s["allowance"] < 0))
                    or (s["halted_by"] == "clock" and s["allowance"] is None)
                    or not isinstance(s["accepted_neighbourhoods"], list)
                    or s["improved"] != bool(s["accepted_neighbourhoods"]) or outcome == "relaxation_failed"):
                raise bad
            accepted, before, after = s["accepted_neighbourhoods"], s["value_before"], s["value_after"]
            if before is None:
                if s["iterations"] or accepted or after is not None:
                    raise bad
            else:
                if not number_ok(before) or not number_ok(after):
                    raise bad
                last, previous = before, -1
                for entry in accepted:
                    if (not isinstance(entry, dict) or set(entry) != {"iteration", "groups", "value"}
                            or type(entry["iteration"]) is not int
                            or not previous < entry["iteration"] < s["iterations"]
                            or not isinstance(entry["groups"], list)
                            or not 0 < len(entry["groups"]) <= declared["neighbourhood"]
                            or any(not isinstance(g, str) for g in entry["groups"])
                            or not number_ok(entry["value"]) or entry["value"] <= last):
                        raise bad
                    last, previous = entry["value"], entry["iteration"]
                if last != after:
                    raise bad
                # What the search left is what was traded, unless a warm start then kept a better point from it.
                reached = w["value_before"] if kept and number_ok(w.get("value_before")) else value
                if (outcome in ("declined", "relaxation_certified") and after > tol
                        and (not number_ok(reached) or abs(after-reached) > tol)):
                    raise bad
                if outcome == "certified" and number_ok(value) and after > value+2*tol:
                    raise bad
        if "warm_start" in out:
            if w is None:
                if outcome == "certified" or (outcome == "declined" and value is not None):
                    raise bad
            elif (not isinstance(w, dict) or set(w) != set(TransportPortfolioSolve.WARM_START_RECORD_KEYS)
                    or any(type(w[k]) is not bool for k in ("supplied", "accepted", "over_cap", "kept"))
                    or not isinstance(w["termination"], str) or outcome not in ("certified", "declined")
                    or any(w[k] is not None and not number_ok(w[k]) for k in ("value_before", "value_after"))
                    or (w["accepted"] and not w["supplied"]) or (outcome == "declined" and not w["over_cap"])):
                raise bad
            elif kept and (outcome != "declined"
                           or w["termination"] not in TransportPortfolioSolve.DETERMINISTIC_TERMINATIONS
                           or w["value_before"] is None or w["value_after"] is None
                           or not w["value_after"] > w["value_before"]+tol
                           or not number_ok(value) or abs(value-w["value_after"]) > tol):
                raise bad
            elif (not kept and outcome == "declined" and number_ok(value) and w["value_before"] is not None
                  and abs(value-w["value_before"]) > tol):
                raise bad

    def _books(self, selection, metadata, charge=None):
        """Freeze selected positions and verify exact full-domain reserve parity."""
        from dskit.pipeline.option_structures import classify_option_strategy

        books = []
        for i, meta in enumerate(metadata):
            legs = [{**item, "quantity": q} for q, item in zip(selection["quantities"][i], meta["items"]) if q]
            if not legs:
                continue
            signed = [(leg["right"], leg["sign"]*leg["quantity"]) for leg in legs]
            strikes = [leg["strike"] for leg in legs]
            mult = self.params["bridge"]["solver"]["multiplier"]
            fee = self.params["bridge"]["solver"]["fee_per_contract_usd"]
            count = sum(leg["quantity"] for leg in legs)
            credit = sum(-leg["sign"]*leg["price"]*mult*leg["quantity"] for leg in legs)-fee*count
            program = meta.get("program_hedge")
            if program is None:
                loss = structure_max_loss(signed, strikes, credit, mult)
                reserve = self._floor(max(0., loss, -credit), charge or self._charge({}), legs, mult)
            else:
                # ADR-0312 program mode: the program's own book, hedged by the UNTRUNCATED net units and charged the
                # per-item costs, so the physical reserve is the solver's row for row; the fill truncates (once).
                held = selection["quantities"][i]
                raw = math.fsum(u*q for u, q in zip(program["units"], held, strict=True))
                cost = math.fsum(k*q for k, q in zip(program["costs"], held, strict=True))
                # ADR-0320: an item struck away from F_0 owes u_i (F_ref,i - F_0) per contract whatever the level, so
                # the hedge is the net units at F_0 with that basis taken from the credit (0 for the fixed kind).
                basis = math.fsum(u*q*(r-program["reference"])
                                  for u, q, r in zip(program["units"], held, program["references"], strict=True))
                loss = structure_max_loss(signed, strikes, credit-cost-basis, mult, hedge=(raw, program["reference"]))
                if math.isinf(loss) and abs(raw-round(raw)) < self._RAW_UNITS_SNAP:
                    # ADR-0316: a synthetic forward's deltas net to a whole number of shares up to float order (parity),
                    # which the program's slope row admits within its tolerance; the physical check reads it exactly.
                    raw = float(round(raw))
                    loss = structure_max_loss(signed, strikes, credit-cost-basis, mult,
                                              hedge=(raw, program["reference"]))
                reserve = max(self._floor(max(0., loss, -(credit-cost)), charge or self._charge({}), legs, mult),
                              program["margin_fraction"]*program["reference"]*abs(raw))
            if not math.isfinite(reserve) or abs(reserve-selection["reserves"][i]) > .001:
                raise ValueError("selected physical-domain reserve parity failed")
            books.append({k: v for k, v in meta.items()
                          if k not in ("items", "projection", "cdf_noise_raised", "program_hedge", "hedge_twins")})
            if program is not None:
                books[-1]["program_hedge"] = {"units_raw": raw, "reference": program["reference"], "cost_usd": cost}
                if basis:
                    # Only a book struck away from F_0 carries it, so a fixed-kind book's record is unchanged.
                    books[-1]["program_hedge"]["basis_usd"] = basis
            books[-1].update(legs=legs, credit=credit, reserve=reserve, max_loss=loss,
                            contracts=count, expected=selection["group_values"][i],
                            strategy=classify_option_strategy(signed, strikes),
                            status="selected")
            if "risk_charges" in selection:
                # expected stays the uncharged robust value; the charge is its own field.
                books[-1]["risk_charge"] = selection["risk_charges"][i]
        return books

    def _calibration_fields(self, books, program, selection, metadata, adjusts):
        """Add ``calibration_adjust``, ``expected_raw`` and ``radius_premium`` to each selected book (ADR-0313 A5).

        ``expected`` is the solver's value, the adjust included; ``expected_raw`` is the same book at its raw edge
        (``expected - calibration_adjust``) and ``radius_premium`` the W1 deduction ``worst - nominal`` of the same
        quantities, so the two discounts stay visible separately.
        """
        from dskit.pipeline.libs.pyomo import TransportActionScore

        quantities = selection["quantities"]
        components = TransportActionScore(program, {"parity_tolerance": self.params["solver"]["parity_tolerance"]}
                                          ).value(quantities)
        index = {m["id"]: i for i, m in enumerate(metadata)}
        for book in books:
            i = index[book["id"]]
            adjust = math.fsum(a*q for a, q in zip(adjusts[book["id"]], quantities[i], strict=True))
            book.update(calibration_adjust=adjust, expected_raw=book["expected"]-adjust,
                        radius_premium=components["uncertainty_deductions"][i])

    def _sizer_inputs(self, day, method, account):
        """Return the sizer's week record with its risk-input status, before any solve (ADR-0300).

        As the kelly method's estimate, this is read before stage 1 so a week
        the sizer cannot size (no positive uncommitted capital, or fewer
        strictly prior sessions than ``correlation_min_pairs``) solves
        nothing and is ``kelly_risk_input``; only ``estimated`` goes on.
        """
        from .kelly_sizer import scenario_seed

        p, sizer = self.params, self._sizer(method)
        symbols = p["symbols"]
        w0 = account.remaining(symbols, 1.)
        record = {"fraction": sizer["fraction"], "gamma": 1./sizer["fraction"], "mean": sizer["mean"],
                  "scenarios": sizer["scenarios"], "seed": scenario_seed(sizer["seed"], day),
                  "funding": account.funding, "w0": w0,
                  "open_reserve": sum(b["reserve"] for b in account.open.values()),
                  "cash_limit": max(0., account.remaining(symbols, method["portfolio_fraction"]-sizer["cash_buffer"])),
                  "wealth_lo": sizer["wealth_floor"]*w0,
                  "observations": self._returns(day, sizer["beta_lookback"])[1], "status": "estimated"}
        if w0 <= 0:
            record["status"] = "nonpositive_capital"
        elif record["observations"] < p["correlation_min_pairs"]:
            record["status"] = "insufficient_history"
        return record

    def _size_books(self, day, method, configured, metadata, account, selection, books, mult, record, claimed):
        """Size the stage-1 books by the sample-average Kelly program (ADR-0300).

        Each selected book becomes one unit (its legs over their gcd, the
        fill's own primitive unit) with a depth-limited count, the reserve one
        unit commits and its terminal profit in every sampled joint
        settlement, recentred to the mean the method names (``nominal`` or
        ``w1_worst``, both read from the stage-1 program's own valuation).
        Open books with a current forecast for their expiry enter at their
        sampled outcomes (a new book that hedges one is credited); the others
        at their reserve, their largest loss (ADR-0299's treatment). The
        copula's loadings come from the names' betas and volatilities over
        ``beta_lookback`` sessions strictly before ``day``.

        ``record`` is :meth:`_sizer_inputs`'s (status ``estimated``), extended
        in place. Returns ``status`` (``sized`` or ``timeout``), ``record``,
        ``certificate`` and, for a sized week, ``selection`` (the final
        quantities valued by the stage-1 program) and ``books``. ``claimed``
        is a recorded decision in a replay: this host re-solves and requires
        the same counts, then keeps the recorded certificate so the replay is
        exact.
        """
        import numpy as np
        from dskit.pipeline.libs.pyomo import TransportActionScore
        from .kelly_sizer import (BookKellySizer, component_loadings, factor_correlations, joint_atoms, scenario_seed,
                                  shrink_targets, stressed, tilt_weights)

        p, sizer = self.params, self._sizer(method)
        tolerance = p["solver"]["parity_tolerance"]
        symbols = p["symbols"]
        w0 = record["w0"]
        if record["status"] != "estimated":
            raise ValueError("the sizer's risk inputs must be estimated before it sizes")
        returns, count = self._returns(day, sizer["beta_lookback"])
        finite = [s for s in symbols if np.all(np.isfinite(returns[s]))]
        betas = self._fit_betas(returns, finite, count)
        # The copula's factors: the market, and with ``market_component`` one factor per correlation component of
        # the study (``_components``, strictly prior sessions), loaded by the members' residual equicorrelation.
        groups = self._components(day)["groups"] if sizer["factors"] == "market_component" else ()
        factor = factor_correlations(returns, {s: betas[s] for s in finite}, finite, groups)
        if sizer["loadings"] == "stressed":
            # The larger of the trailing loadings and the last _SIZER_STRESS_LOOKBACK sessions', name by name.
            short_returns, short_count = self._returns(day, self._SIZER_STRESS_LOOKBACK)
            short_finite = [s for s in symbols if np.all(np.isfinite(short_returns[s]))]
            short_betas = self._fit_betas(short_returns, short_finite, short_count)
            factor = stressed(factor, factor_correlations(short_returns, {s: short_betas[s] for s in short_finite},
                                                          short_finite, groups))
        # Units: one per stage-1 book, in the book order (the books are in group order).
        index = {meta["id"]: i for i, meta in enumerate(metadata)}
        units = []
        for book in books:
            i = index[book["id"]]
            quantities = selection["quantities"][i]
            g = self._units(book["legs"])
            unit = [q//g for q in quantities]
            units.append({"id": book["id"], "group": i, "unit": unit, "units_selected": g,
                          "k_max": min(cap//u for u, cap in zip(unit, configured[i]["capacity"]) if u)})
        involved = [u["group"] for u in units]
        # The stage-1 program's own valuation of a unit (its reserve rows, radius, scale and charge): the scorer needs a
        # cap over every group, and ``value`` reads none, so one unbounded cap stands in.
        scorer = TransportActionScore({"groups": [configured[i] for i in involved],
                                       "caps": [{"groups": [configured[i]["id"] for i in involved], "upper": 1e15}]},
                                      {"parity_tolerance": tolerance})
        valued = scorer.value([u["unit"] for u in units])
        # Scenarios: every unit's group and every open book's current group share their name's draw.
        masses = {configured[i]["id"]: configured[i]["masses"] for i in involved}
        symbol_of = {configured[i]["id"]: metadata[i]["symbol"] for i in involved}
        held_group = {}
        for key, book in account.open.items():
            j = next((i for i, m in enumerate(metadata) if m["symbol"] == book["symbol"]
                      and m["expiry"] == book["expiry"]), None)
            held_group[key] = j
            if j is not None:
                masses[configured[j]["id"]] = configured[j]["masses"]
                symbol_of[configured[j]["id"]] = metadata[j]["symbol"]
        names = sorted(set(symbol_of.values()))
        correlations = {a: factor["correlations"].get(a, 0.) for a in names}   # a nonfinite window loads nothing
        components = component_loadings(correlations, {a: i for a, i in factor["component_of"].items() if a in names},
                                        factor["component_correlations"])
        credit = {u["id"]: float(np.dot(configured[u["group"]]["credit"], u["unit"])) for u in units}
        loss = {u["id"]: np.asarray(configured[u["group"]]["losses"], dtype=float) @ np.asarray(u["unit"], dtype=float)
                for u in units}
        unshrunk = [valued["nominal_values" if sizer["mean"] == "nominal" else "group_values"][slot]
                    for slot in range(len(units))]
        # Cross-sectional pooling of the selected units' edges per reserve, by the declared share (0: none). A unit
        # without a positive reserve cannot be pooled (unreachable with the required floor): then no pooling, recorded.
        if sizer["shrink"] > 0 and all(r > 0 for r in valued["reserves"]):
            targets, pooled = shrink_targets(unshrunk, valued["reserves"], sizer["shrink"])
            targets, shrink_applied = [float(t) for t in targets], True
        else:
            targets, pooled, shrink_applied = list(unshrunk), None, False
        held_rows, held_loss, held_exact = [], {}, 0.
        for key, book in account.open.items():
            j = held_group[key]
            if j is None:
                # No current forecast for its expiry: at its reserve, its largest loss (the reserve is at least that).
                held_rows.append({"id": key, "modelled": False})
                held_exact -= book["reserve"]
            else:
                group = configured[j]
                held_loss[key] = np.array([sum(c*leg["quantity"] for c, leg in zip(self._loss_row(book["legs"], s, mult),
                                                                                   book["legs"])) for s in group["grid"]])
                held_rows.append({"id": key, "modelled": True, "group": group["id"]})
                held_exact += book["credit"]-float(np.dot(group["masses"], held_loss[key]))

        def draw(seed):
            """One sample: each unit's raw profits (units x scenarios), the tilt to the targets, the open books' P&L."""
            sample = joint_atoms(masses, symbol_of, correlations, sizer["scenarios"], seed, components)
            raw = np.array([credit[u["id"]]-loss[u["id"]][sample["atoms"][configured[u["group"]]["id"]]] for u in units])
            # Reweighting, never a shift: every sampled profit stays inside [-reserve, credit] of its unit.
            tilt = tilt_weights(raw, targets)
            tilt["applied"] = "tilt"
            if (not tilt["converged"]
                    or tilt["effective_scenarios"] < self._SIZER_MIN_EFFECTIVE_SHARE*sizer["scenarios"]):
                # A tilt that missed its targets or sits on a handful of draws is not sized on: the untilted sample is,
                # and the record says so (the lens-2 review's gate).
                untilted = tilt_weights(raw, raw.mean(axis=1))
                tilt = {**untilted, "applied": "untilted_fallback", "refused": {k: tilt[k] for k in (
                    "converged", "gap", "effective_scenarios", "max_weight", "kl")}}
            held = np.zeros(sizer["scenarios"])
            for key, book in account.open.items():
                j = held_group[key]
                held += (-book["reserve"] if j is None
                         else book["credit"]-held_loss[key][sample["atoms"][configured[j]["id"]]])
            return raw, tilt, held
        raw, tilt, held = draw(record["seed"])
        rows = []
        for slot, u in enumerate(units):
            group = configured[u["group"]]
            rows.append({"id": u["id"], "group": group["id"], "symbol": symbol_of[group["id"]],
                         "stage1_contracts": int(sum(selection["quantities"][u["group"]])),
                         "unit_contracts": int(sum(u["unit"])), "units_selected": u["units_selected"],
                         "k_max": u["k_max"], "reserve": valued["reserves"][slot], "credit": credit[u["id"]],
                         "mean_nominal": valued["nominal_values"][slot], "mean_w1_worst": valued["group_values"][slot],
                         "mean_unshrunk": unshrunk[slot], "mean_shrunk": targets[slot],
                         "mean_target": float(tilt["targets"][slot]), "target_clamped": tilt["clamped"][slot],
                         "weighted_mean": float(tilt["means"][slot]), "sample_mean_raw": float(raw[slot].mean()),
                         "sample_sd": float(raw[slot].std()), "worst_profit": float(raw[slot].min()),
                         "best_profit": float(raw[slot].max())})
        stage1_reserve = float(sum(selection["reserves"]))
        cash_limit = record["cash_limit"]
        if sizer["exposure"] == "stage1_reserve":
            # The leverage-matched arm: stage 2 may only reallocate what the dollar program would have committed.
            cash_limit = min(cash_limit, stage1_reserve)
        record.update(sigma_daily=factor["sigma_m"], names=names,
                      betas={a: betas.get(a) for a in names}, correlations=correlations,
                      nonfinite=[a for a in names if a not in finite], units=rows, held=held_rows,
                      factors=sizer["factors"], loadings=sizer["loadings"],
                      sigma_daily_short=factor.get("sigma_m_short"),
                      component_loadings={a: {"component": i, "loading": s} for a, (i, s) in components.items()},
                      component_correlations={str(i): r for i, r in factor["component_correlations"].items()
                                              if any(c == i for c, _s in components.values())},
                      component_correlations_raw={str(i): r for i, r in factor["component_correlations_raw"].items()
                                                  if any(c == i for c, _s in components.values())},
                      component_stress_unmatched=list(factor.get("unmatched", [])),
                      shrink=sizer["shrink"], shrink_applied=shrink_applied, pooled_mean_per_reserve=pooled,
                      held_mean_exact=held_exact, held_mean_weighted=float(held @ tilt["weights"]),
                      tilt={k: tilt[k] for k in ("kl", "max_weight", "effective_scenarios", "converged", "gap", "applied",
                                                 *(("refused",) if "refused" in tilt else ()))},
                      exposure=sizer["exposure"], stage1_reserve=stage1_reserve, cash_limit_applied=cash_limit)
        claimed_sizer = (claimed or {}).get("sizer") or {}
        if claimed_sizer.get("status") == "timeout":
            # A recorded stage-2 timeout is kept as recorded: whether this host would finish in the limit cannot be
            # told from the record, and a replay that solved would disagree with it by construction. The record must
            # be a timeout's: a skipped week, a maxTimeLimit certificate, a stated incumbent flag.
            solve = claimed_sizer.get("solve")
            if (claimed.get("status") != "timeout_skipped" or not isinstance(solve, dict)
                    or solve.get("termination") != "maxTimeLimit" or type(claimed_sizer.get("incumbent")) is not bool):
                raise ValueError("recorded sizer timeout is malformed")
            record.update(status="timeout", incumbent=claimed_sizer["incumbent"], solve=solve)
            return {"status": "timeout", "record": record, "certificate": solve}
        options = {k: v for k, v in (p["solver"].get("solver_options") or {}).items() if k == "time_limit"}
        node = BookKellySizer("sizer", {"gamma": record["gamma"], "n_tangents": sizer["n_tangents"],
                                        "core": sizer["core"], "parity_tolerance": tolerance,
                                        "solver_options": options})

        def solve(raw, tilt, held):
            return node.run(None, {"units": [{"id": u["id"], "reserve": r["reserve"], "k_max": r["k_max"],
                                              "profits": raw[slot].tolist()} for slot, (u, r) in enumerate(zip(units, rows))],
                                   "held": held.tolist(), "weights": tilt["weights"].tolist(),
                                   "funding": account.funding, "w0": w0, "cash_limit": cash_limit,
                                   "wealth_lo": record["wealth_lo"]})["selection"]
        out = solve(raw, tilt, held)
        if out.get("timeout"):
            record.update(status="timeout", incumbent=out["incumbent"], solve=out["certificate"])
            return {"status": "timeout", "record": record, "certificate": out["certificate"]}
        final = [[0]*len(g["capacity"]) for g in configured]
        for u in units:
            final[u["group"]] = [out["k"][u["id"]]*q for q in u["unit"]]
        scored = scorer.value([final[i] for i in involved])
        reserves, values, nominal = ([0.]*len(configured) for _ in range(3))
        for slot, i in enumerate(involved):
            reserves[i], values[i], nominal[i] = (scored[k][slot] for k in ("reserves", "group_values", "nominal_values"))
        sized = {"quantities": final, "reserves": reserves, "group_values": values, "nominal_values": nominal,
                 "value": float(sum(values)), "stage": "sizer"}
        for row, u in zip(rows, units):
            row.update(k=out["k"][u["id"]], contracts=int(sum(final[u["group"]])))
        stage1_contracts = sum(r["stage1_contracts"] for r in rows)
        # Two more seeds, a record only: how far the sample alone moves the counts (the traded seed is the declared one).
        alternates = []
        for extra in range(1, self._SIZER_ALTERNATE_SEEDS+1):
            seed = scenario_seed(sizer["seed"]+extra, day)
            other = solve(*draw(seed))
            alternates.append({"seed": seed, "timeout": True} if other.get("timeout")
                              else {"seed": seed, "k": other["k"], "reserve": other["reserve"]})
        certificate = out["certificate"]
        if claimed is not None:
            if claimed.get("selection", {}).get("quantities") != final:
                raise ValueError("recorded sizer counts differ from this host's replay")
            recorded_cert = (claimed.get("sizer") or {}).get("solve")
            if (not isinstance(recorded_cert, dict) or not number_ok(recorded_cert.get("objective"))
                    or abs(recorded_cert["objective"]-out["value"]) > tolerance):
                raise ValueError("recorded sizer certificate differs from this host's replay")
            certificate = recorded_cert
        record.update(status="sized", solve=certificate, value=out["value"], exact=out["exact"],
                      reserve=out["reserve"], wealth_min=out["wealth_min"], wealth_max=out["wealth_max"],
                      knots=out["knots"], envelope_error=out["envelope_error"], core_error=out["core_error"],
                      stake_ratio=(sum(r["contracts"] for r in rows)/stage1_contracts if stage1_contracts else None),
                      # The diagnostic that matters: how much more (or less) capital the sizer commits than stage 1 did.
                      reserve_ratio=(out["reserve"]/stage1_reserve if stage1_reserve > 0 else None),
                      alternates=alternates)
        return {"status": "sized", "record": record, "selection": sized, "certificate": certificate,
                "books": self._books(sized, metadata, self._charge(method))}

    #: The local-search certificate's fixed fields: it bounds nothing, so it is never read as a certified solve.
    _LOCAL_OUTCOME = "local_search"

    @staticmethod
    def _contract_key(meta, item):
        """The identity of one leg across weeks: underlying, expiry, right, strike and side (the group id carries the day)."""
        return (meta["symbol"], meta["expiry"], item["right"], item["strike"], item["sign"],
                bool(item.get("hedged")))

    @staticmethod
    def _contract_book(groups, metadata, quantities):
        """``{(symbol, expiry, right, strike, sign): quantity}`` of the positive quantities (by contract, not by index)."""
        meta = {m["id"]: m for m in metadata}
        book = {}
        for group, row in zip(groups, quantities):
            m = meta.get(group["id"])
            if m is None or len(row) != len(m["items"]):
                continue
            for item, quantity in zip(m["items"], row):
                if quantity:
                    key = WeeklyOptionPortfolioStudy._contract_key(m, item)
                    book[key] = book.get(key, 0)+int(quantity)
        return book

    def _warm_remember(self, method_id, mode, groups, metadata, quantities):
        """Keep, per method, the contract book of the week's stage-one selection or climb picks (None when none)."""
        if not hasattr(self, "_warm_books"):
            self._warm_books = {}
        self._warm_books[method_id] = (None if quantities is None
                                       else self._contract_book(groups, metadata, quantities))

    def _warm_start_quantities(self, method_id, groups, metadata):
        """The previous book mapped onto this week's groups by contract (a contract gone gets 0), or None."""
        book = getattr(self, "_warm_books", {}).get(method_id)
        if not book:
            return None
        meta = {m["id"]: m for m in metadata}
        out = []
        for group in groups:
            m = meta.get(group["id"])
            if m is None or len(m["items"]) != len(group["capacity"]):
                return None
            out.append([book.get(self._contract_key(m, i), 0) for i in m["items"]])
        return out if any(any(row) for row in out) else None

    def _local_search_week(self, day, method, kelly, program, configured, metadata, account, components, mult,
                           derived, recorded, close=None):
        """Return one local-search week (ADR-0307): the stage-one start, the climb, and the evidence for a replay.

        Stage one is the dollar program of the method's ``local_search.start`` (its radius and shock gate, the dollar
        caps, the same groups): solved live, replayed from the record (``recorded``: the week's recorded ``stage1``) or
        derived from a foreign worker's actions (``derived``: the entry's ``stage1``). Its selection is the search's
        start; a stage one that timed out or found no book starts from cash and says so. The search then climbs the
        exact one-stage objective of ``program`` (:class:`~index_options.kelly_local.KellyLocalSearch`; the program is
        scored, never built). Nothing the decision depends on reads the clock, so BOTH routes run the search again and
        refuse a selection that differs from the recorded or claimed one.
        """
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportActionScore, TransportPortfolioSolve
        from .kelly_local import KellyLocalSearch

        p, search = self.params, kelly["local_search"]
        if "risk" in kelly:
            search = {**search, "risk": kelly["risk"]}      # ADR-0319: the priced risk terms ride on the search
        if "multistart" in search:
            return self._multistart_week(day, search, program, derived, recorded)
        start = search["start"]
        dollar_groups = [{**g, "radius": start["rho"]} for g in configured]
        betas = self._betas(day, start["shock"]["beta_lookback"])["betas"]
        dollar = {"groups": dollar_groups,
                  "caps": self._caps(self._limits(account, method, components, solve=True, stage1=True), metadata),
                  "joint_rows": self._shock_rows(start["shock"], betas, metadata, dollar_groups, mult, account.funding)}
        solver_params = p["solver"]
        if self._hedged_search(method) and solver_params.get("timeout_policy", "raise") == "return":
            # ADR-0316 Amendment 3: the hedged stage one is a start, never a traded selection; an incumbent whose
            # value checks miss is an uncertified start, not a crash. Amendment 4: the incumbent is priced at its
            # integers before it is recorded (the value every route recomputes), and a solver bound below that value
            # (2020Q1 week 2020-02-18: 46.7 under it, the loaded duals 138.0 under it) is the start's named audit.
            solver_params = {**solver_params, "incumbent_audit": "uncertified"}
        relax_fix = start.get("strategy") == "relax_fix"
        if relax_fix:
            solver_params = self._relax_fix_params(solver_params, start)
        if "stage1_time_limit" in search:
            # ADR-0307 Amendment 1: stage one's own time limit (the integer program is never built here).
            solver_params = {**solver_params, "solver_options": {**solver_params.get("solver_options", {}),
                                                                 "time_limit": search["stage1_time_limit"]}}
        solver = self._solver(solver_params)
        record_selection = search.get("record_stage1_selection", False)
        program_sha256 = None
        if record_selection:
            try:
                program_sha256 = self._stage1_program_sha256(dollar, solver_params)
            except Exception as exc:  # a non-finite program value: name the week
                raise RecordedCheckRefusal("stage-one program cannot be digested: "+str(exc),
                                           "stage1_program_digest", "other", week=day)
        if derived is not None:
            claim = derived["stage1"]
            base = {"actions", "certificates"}
            if (not isinstance(claim, dict)
                    or set(claim) not in (base, base | set(self._STAGE1_SELECTION_KEYS)) or (
                        len(claim) > len(base) and not record_selection)):
                raise ValueError("derived local-search week lacks its stage-one evidence")
            try:
                if "selection" in claim:
                    # The recorded selection stands in for the re-solve AND the integer re-derivation: it is checked
                    # against this program's digest and its own, then audited by ``_recorded`` exactly as a record is.
                    self._check_stage1_selection(claim, program_sha256, day)
                    if TransportPortfolioSolve.actions(claim["selection"]) != claim["actions"]:
                        raise RecordedCheckRefusal("recorded stage-one actions differ from the recorded selection",
                                                   "stage1_selection_actions", "file", week=day)
                    first = solver._recorded(dollar, claim["selection"], claim["certificates"])
                else:
                    first = solver.derived(dollar, claim["actions"], claim["certificates"])["selection"]
            except QuoteIndexIntegrityError:
                raise
            except Exception as exc:  # name the week of any refusal, typed or not
                if not isinstance(exc, RecordedCheckRefusal):
                    exc = RecordedCheckRefusal(str(exc), "derived_actions", "other")
                exc.week = day
                raise exc
        elif recorded is None:
            warm = start.get("warm", "none")
            offered = None
            if warm != "none":
                offered = self._warm_start_quantities(method["id"], dollar_groups, metadata)
                solver.warm_quantities = offered
            first = solver.run(None, dollar)["selection"]
        else:
            claim = recorded.get("stage1")
            if not isinstance(claim, dict) or "selection" not in claim or "certificates" not in claim:
                raise ValueError("eligible decision lacks recorded solve evidence")
            if record_selection or any(k in claim for k in self._STAGE1_SELECTION_KEYS[1:]):
                self._check_stage1_selection(claim, program_sha256, day)
            first = solver._recorded(dollar, claim["selection"], claim["certificates"])
        screen = dict(solver.last_screen)
        warm = start.get("warm", "none")
        # What the week still reads off stage one after the release: the warm start's record (a live solve), the
        # relax-and-fix record and, for a stage-one warm mode, the groups its book is remembered on. Small values only.
        started = solver.last_start
        dollar_solve = None if solver.last_dollar_solve is None else dict(solver.last_dollar_solve)
        warm_groups = dollar_groups if warm not in ("none", "previous_climb") else None
        # Memory only (owner 2026-11-16): stage one is done; its solver (with its checked copy of the dollar program),
        # its pyomo model, the HiGHS instance and the group-screen LPs are never read again. The model and solver are
        # cyclic garbage the collector would free only at a rare full pass, and glibc keeps HiGHS's freed heap, so
        # without this they stay resident under the climb's scorer. No value, order, seed or option changes.
        solver = dollar = dollar_groups = None
        self._release_stage_one()
        timed_out = "timeout" in first
        # ADR-0307 Amendment 1: a stage one stopped at its limit WITH an incumbent (the "return" policy's timeout
        # envelope, candidate actions present) starts the climb from that incumbent when the block says so.
        incumbent = timed_out and search.get("incumbent_start", False) and first.get("candidate") is not None
        score_params = {"parity_tolerance": p["solver"]["parity_tolerance"]}
        holds, hold_start, closing = None, True, None
        if close is None:
            scorer = TransportActionScore(program, score_params)
        else:
            # P2 (close_candidates): the program carries one hold/close group per closable open book after the
            # candidates. The reference selection keeps every hold (or closes every hold when keeping breaches the
            # wealth floor); a week where neither reference is feasible falls back to the plain program.
            scorer = TransportActionScore(close["program"], score_params)
            holds = list(range(len(program["groups"]), len(close["program"]["groups"])))
            nothing = [[0]*len(g["capacity"]) for g in program["groups"]]
            if scorer.check_feasible([*nothing, *([1] for _ in holds)])["feasible"]:
                closing = "hold_start"
            elif scorer.check_feasible([*nothing, *([0] for _ in holds)])["feasible"]:
                closing, hold_start = "close_start", False
            else:
                closing, holds = "dropped_infeasible_baseline", None
                scorer = TransportActionScore(program, score_params)
        start = first["candidate"]["quantities"] if incumbent else None if timed_out else first["quantities"]
        if holds and start is not None:
            start = [*start, *([1 if hold_start else 0] for _ in holds)]
        out = KellyLocalSearch(scorer, {k: v for k, v in search.items()
                                        if k not in ("start", *self._LOCAL_STAGE1_KEYS,
                                                     *self._LOCAL_RECORD_KEYS)}, holds, hold_start).run(
            start, "stage1_incumbent" if incumbent else "stage1")
        local = out["record"]
        if timed_out and not incumbent:
            local["start_kind"] = "stage1_timeout_cash"
        if "incumbent_start" in search:
            local["stage1_timeout"] = first["timeout"] if timed_out else None
        if "audit" in first:
            local["stage1_audit"] = dict(first["audit"])
        if warm != "none":
            # Opt-in record of a live solve; a recorded replay echoes the recorded one (it never solves stage one,
            # and the replay compares the whole record); a derived week has none.
            if recorded is not None:
                echoed = recorded.get("kelly", {}).get("local", {}).get("stage1_warm")
                if echoed is not None:
                    local["stage1_warm"] = dict(echoed)
            elif derived is None:
                started = started or {"used": False, "reason": "no_previous_book", "objective": None,
                                                "scored": None, "scale": None}
                # No wall-clock in the record: the replay compares kelly.local whole.
                local["stage1_warm"] = {"mode": warm, **{k: v for k, v in started.items() if k != "seconds"}}
            carried = first["candidate"] if timed_out else first
            self._warm_remember(method["id"], warm, program["groups"] if warm == "previous_climb" else warm_groups,
                                metadata,
                                out["quantities"] if warm == "previous_climb"
                                else carried["quantities"] if carried is not None else None)
        if relax_fix:
            # The strategy, its LP bound, the restricted program's objective, its seconds and its support size. A live
            # solve reads them off the solver; a recorded replay carries the recorded ones (a measurement, never
            # re-derived: its selection is what the replay checks); a foreign worker's derived week has none.
            local["stage1_solve"] = (dollar_solve if dollar_solve is not None
                                     else None if recorded is None
                                     else (recorded.get("kelly", {}).get("local", {}) or {}).get("stage1_solve"))
        stage1_certificates = [{k: v for k, v in c.items() if k != "binding"} for c in first.get("certificates", [])]
        certificate = {"strategy_outcome": self._LOCAL_OUTCOME, "certified": False, "objective": local["end_value"],
                       "bound": None, "gap": None, "seconds": None, "bound_source": None}
        if derived is not None:
            claimed_certificates = derived["certificates"]
            final = (claimed_certificates[0] if isinstance(claimed_certificates, list)
                     and len(claimed_certificates) == 1 else None)
            valid_final = (isinstance(final, dict) and set(final) == set(certificate)
                           and all(type(final[k]) is type(v) and final[k] == v for k, v in certificate.items()
                                   if k != "objective")
                           and number_ok(final["objective"])
                           and math.isclose(final["objective"], certificate["objective"],
                                            rel_tol=p["solver"]["parity_tolerance"],
                                            abs_tol=p["solver"]["parity_tolerance"]))
            claimed = derived["actions"]
            if (not isinstance(claimed, list) or any(not isinstance(group, list)
                    or any(type(quantity) is not int for quantity in group) for group in claimed)
                    or claimed != out["quantities"] or not valid_final):
                refusal = RecordedCheckRefusal("derived local-search actions or certificate differ from this host's search",
                                               "derived_actions", "other")
                refusal.week = day
                raise refusal
        if recorded is not None and (recorded.get("selection", {}).get("quantities") != out["quantities"]):
            raise ValueError("recorded local-search selection differs from this host's replay")
        stage1 = {"selection": {k: v for k, v in first.items() if k != "certificates"},
                  "certificates": stage1_certificates}
        if record_selection:
            from dskit.pipeline.base import value_hash

            stage1.update(program_sha256=program_sha256, selection_sha256=value_hash(stage1["selection"]))
        week = {"selection": out["selection"], "local": local, "screen": screen, "stage1": stage1,
                "certificates": [*stage1_certificates, certificate]}
        if close is not None:
            ids = close["week"]["books"] if holds else []
            week["close"] = {"state": closing, "books": ids,
                             "closing": [key for key, g in zip(ids, holds or ()) if out["quantities"][g][0] == 0]}
        return week

    def _close_program(self, program, week, metadata, terms, kelly, kelly_record, account, method, components):
        """The week's one-stage program with the closable books' hold groups added (P2).

        The groups follow the candidates; their scenario terms join the candidates' before the centring, the name
        aggregate covers them, the shared reserve caps list them (their reserve row is zero) and the utility's ``w0``
        carries the scenario-free close proceeds the hold items are measured against.
        """
        joint_terms = {move: {**terms[move], **week["terms"][move]} for move in terms}
        utility = {**program["utility"], "w0": program["utility"]["w0"]+week["shift"],
                   "aggregate": {**program["utility"]["aggregate"], **{m["id"]: m["symbol"] for m in week["meta"]}},
                   "joint": self._centred_scenarios(joint_terms, kelly["moves"], kelly_record["weights"],
                                                    kelly_record["quiet"])}
        limits = self._limits(account, method, components, solve=True)
        return {**program, "groups": [*program["groups"], *week["groups"]],
                "caps": self._caps(limits, [*metadata, *week["meta"]]), "utility": utility}

    #: The keys a recorded stage-one selection adds to a week's (or an action entry's) ``stage1`` evidence.
    _STAGE1_SELECTION_KEYS = ("selection", "program_sha256", "selection_sha256")

    @staticmethod
    def _stage1_program_sha256(dollar, solver_params):
        """Return the digest of the stage-one program a recorded selection is valid for.

        The dollar program (groups, caps, joint rows) and the solver parameters the selection was solved under, each
        number by its exact value (numpy arrays and scalars by their Python values), so two hosts that build the same
        program agree and any changed group, cap, shock row or solver parameter does not.
        """
        import numpy as np
        from dskit.pipeline.base import value_hash

        def plain(value):
            if isinstance(value, float):
                return float(f"{value:.12g}")   # 12 significant digits: a last-bit BLAS difference is not a program
            if isinstance(value, np.ndarray):
                return plain(value.tolist())
            if isinstance(value, np.generic):
                return plain(value.item())
            if isinstance(value, dict):
                return {str(k): plain(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [plain(v) for v in value]
            return value

        return value_hash({"program": plain(dollar), "solver": plain(solver_params)})

    @classmethod
    def _check_stage1_selection(cls, claim, program_sha256, day):
        """Refuse a recorded stage-one selection whose program or own digest is not this week's, never reuse it."""
        from dskit.pipeline.base import value_hash
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

        if program_sha256 is None or any(key not in claim for key in cls._STAGE1_SELECTION_KEYS):
            raise RecordedCheckRefusal("recorded stage-one selection is not declared by this method",
                                       "stage1_selection_shape", "file", week=day)
        if claim["program_sha256"] != program_sha256:
            raise RecordedCheckRefusal("recorded stage-one selection belongs to a different stage-one program",
                                       "stage1_program_digest", "replay", week=day)
        if claim["selection_sha256"] != value_hash(claim["selection"]):
            raise RecordedCheckRefusal("recorded stage-one selection differs from its digest",
                                       "stage1_selection_digest", "file", week=day)

    def _multistart_week(self, day, search, program, derived, recorded):
        """Return one multi-start local-search week (ADR-0315): no stage one, the LP-rounded starts and the climbs.

        The starts are the one-stage program's own per-group LP books (:class:`~index_options.kelly_multistart.
        KellyMultiStart`); nothing is solved but those LPs and nothing reads the clock, so the recorded and the derived
        routes rerun the whole search and refuse a selection (or a recorded start digest, chosen start or end book,
        all inside ``kelly.local``, which the replay compares whole) that differs. The week carries no ``stage1``.
        """
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportActionScore
        from .kelly_multistart import KellyMultiStart

        p = self.params
        scorer = TransportActionScore(program, {"parity_tolerance": p["solver"]["parity_tolerance"]})
        out = KellyMultiStart(scorer, {k: v for k, v in search.items() if k != "multistart"},
                              search["multistart"]).run_multistart()
        local = out["record"]
        certificate = {"strategy_outcome": self._LOCAL_OUTCOME, "certified": False, "objective": local["end_value"],
                       "bound": None, "gap": None, "seconds": None, "bound_source": None}
        if derived is not None:
            claimed, finals = derived["actions"], derived["certificates"]
            final = finals[0] if isinstance(finals, list) and len(finals) == 1 else None
            valid_final = (isinstance(final, dict) and set(final) == set(certificate)
                           and all(type(final[k]) is type(v) and final[k] == v for k, v in certificate.items()
                                   if k != "objective")
                           and number_ok(final["objective"])
                           and math.isclose(final["objective"], certificate["objective"],
                                            rel_tol=p["solver"]["parity_tolerance"],
                                            abs_tol=p["solver"]["parity_tolerance"]))
            if (not isinstance(claimed, list) or any(not isinstance(group, list)
                    or any(type(quantity) is not int for quantity in group) for group in claimed)
                    or claimed != out["quantities"] or not valid_final):
                refusal = RecordedCheckRefusal("derived multi-start actions or certificate differ from this host's search",
                                               "derived_actions", "other")
                refusal.week = day
                raise refusal
        if recorded is not None:
            if recorded.get("selection", {}).get("quantities") != out["quantities"]:
                raise ValueError("recorded multi-start selection differs from this host's replay")
            claim = (recorded.get("kelly") or {}).get("local")
            mine = local["multistart"]
            if (not isinstance(claim, dict) or not isinstance(claim.get("multistart"), dict)
                    or any(claim["multistart"].get(k) != mine[k] for k in ("seed", "starts_digest", "chosen_start"))):
                raise ValueError("recorded multi-start seed, starts digest or chosen start differs from this host's replay")
        return {"selection": out["selection"], "local": local, "screen": out["screen"], "stage1": None,
                "certificates": [certificate]}

    @staticmethod
    def _units(legs):
        """Return g, the gcd of the legs' quantities (0 when every leg is zero)."""
        return math.gcd(*(leg["quantity"] for leg in legs))

    @staticmethod
    def _depth_multiple(quantity, units, depth):
        """Return how many primitive units one leg's side depth shows, None when short.

        units 0 is all-or-none: the leg needs its whole quantity and returns 0.
        Otherwise the leg needs quantity/units per unit; a zero leg never binds.
        """
        if not units:
            return None if depth < quantity else 0
        unit = quantity//units
        if not unit:
            return units
        return depth//unit if depth >= unit else None

    def _partial(self, trades):
        """Return ``{"partial": n}`` under fill_sizing "available_size", else ``{}`` (ADR-0337).

        ``n`` counts the admitted books that filled below their selected quantity (:meth:`_resize`); under
        all-or-none no book can, so the field is absent and the result keeps exactly its existing fields.
        """
        if self.params.get("fill_sizing") != WeeklyOptionPortfolioStudy._AVAILABLE_SIZE:
            return {}
        return {"partial": sum(any(leg["quantity"] < leg.get("selected_quantity", leg["quantity"])
                                   for leg in t["legs"]) for t in trades)}

    @staticmethod
    def _resize(book, units, multiple):
        """Execute every leg at multiple primitive units, keeping its selected quantity."""
        for leg in book["legs"]:
            leg["selected_quantity"] = leg["quantity"]
            leg["quantity"] = leg["quantity"]//units*multiple
        book["contracts"] = sum(leg["quantity"] for leg in book["legs"])

    def _fill(self, book, day, charge=None):
        """Preflight one frozen book at the next session without seeing maturity.

        All-or-none by default. With fill_sizing "available_size" each leg
        needs side depth for one primitive unit q_i/g (g the gcd of the
        quantities) and every leg executes k*q_i/g, k = min(g, the depth
        multiples); k = g is the all-or-none fill unchanged.
        """
        import copy

        filled = copy.deepcopy(book)
        symbol, expiry, factor = book["symbol"], book["expiry"], book["factor"]
        node = self._nodes[symbol]
        if (day >= expiry or not math.isclose(self._factors[symbol].get(day, math.nan),
                                             factor, rel_tol=1e-9)):
            return None, "fill_basis_or_session"
        units = (WeeklyOptionPortfolioStudy._units(filled["legs"])
                 if self.params.get("fill_sizing") == WeeklyOptionPortfolioStudy._AVAILABLE_SIZE else 0)
        multiple, markets = units, []
        for leg in filled["legs"]:
            row = self._quotes[symbol].get((day, expiry, leg["right"], leg["strike"]))
            market = node._usable_quote(row, factor)
            if market is None:
                return None, "missing_fill_quote"
            side = "ask_size" if leg["sign"] > 0 else "bid_size"
            fits = WeeklyOptionPortfolioStudy._depth_multiple(leg["quantity"], units, row[side])
            if fits is None:
                return None, "insufficient_fill_size"
            multiple = min(multiple, fits)
            markets.append(market)
        if multiple < units:
            WeeklyOptionPortfolioStudy._resize(filled, units, multiple)
        premium, stress = 0., 0.
        mult = node.params["solver"]["multiplier"]
        for leg, (bid, ask) in zip(filled["legs"], markets):
            price = ask if leg["sign"] > 0 else bid
            leg["fill_price"] = price
            premium -= leg["sign"]*price*mult*leg["quantity"]
            stress += (ask-bid)*mult*leg["quantity"]*node.params["stress_spread_fraction"]
        fees = filled["contracts"]*node.params["solver"]["fee_per_contract_usd"]
        credit = premium-fees
        loss = structure_max_loss([(leg["right"], leg["sign"]*leg["quantity"]) for leg in filled["legs"]],
                                  [leg["strike"] for leg in filled["legs"]], credit, mult)
        filled.update(fill_date=day, decision_credit=book["credit"], credit=credit,
                      reserve=self._floor(max(0., loss, -credit), charge or self._charge({}),
                                          filled["legs"], mult),
                      max_loss=loss, premium=premium,
                      fees=fees, stress_extra=stress, status="filled")
        return filled, None

    def _fill_at_exercise(self, filled, day):
        """Return ``short_call_at_exercise`` when a filled book sells a call at or below the fill spot's intrinsic, else ``None``.

        ADR-0320's fill test: each sold call's ``fill_price`` (the fill bid, :meth:`_fill`) against
        ``max(S_fill - strike, 0)``, ``S_fill`` the fill session's close on the book's basis (a session without one
        refuses alike: the order cannot be shown to sell above exercise value).
        """
        return self._fill_sold_refusal(
            filled, day, ("call",),
            lambda leg, spot: self._short_call_at_exercise({**leg, "price": leg["fill_price"]}, spot),
            self._AT_EXERCISE)

    def _fill_in_the_money(self, filled, day):
        """Return ``short_in_the_money`` when a filled book sells an option in the money at the fill spot, else ``None``.

        ADR-0323's fill test: :meth:`_sold_in_the_money` on each sold put and call at :meth:`_fill_sold_refusal`'s
        fill spot.
        """
        return self._fill_sold_refusal(filled, day, ("call", "put"), self._sold_in_the_money, self._IN_THE_MONEY)

    def _fill_sold_refusal(self, filled, day, rights, flagged, reason):
        """Return ``reason`` when ``flagged(leg, S_fill)`` marks a sold leg whose right is in ``rights``, else ``None``.

        ``S_fill`` is the fill session's close on the book's basis (close over the book's ``factor``); a session
        without one refuses alike (the order cannot be shown to pass). A book selling no such leg is never refused.
        """
        close = self._bars[filled["symbol"]].get(day)
        sold = [leg for leg in filled["legs"] if leg["quantity"] and leg["sign"] < 0 and leg["right"] in rights]
        if not sold:
            return None
        if not (number_ok(close) and close > 0):
            return reason
        spot = close / filled["factor"]
        return reason if any(flagged(leg, spot) for leg in sold) else None

    def _close_fills(self, closer, account, pending, day):
        """Execute the closes decided last session at today's quotes (P2); a close that cannot fill leaves its book held.

        Closes run after today's settlements and before today's entry fills. Each is priced by
        :meth:`CloseCandidates.fill` from today's quotes only (the decision saw date-D quotes, the fill never moves
        them), then taken by :meth:`FundedOptionAccount.close_early`. The outcome joins the decision's own record.
        """
        done, refused = [], []
        for key in pending["ids"]:
            book = account.open.get(key)
            if book is None:
                refused.append({"id": key, "reason": "not_open"})
                continue
            fields, reason = closer.fill(book, day)
            if fields is None:
                refused.append({"id": key, "reason": reason})
                continue
            pnl = fields.pop("pnl")
            account.close_early(day, key, pnl, close_decision_date=pending["date"], **fields)
            done.append({"id": key, "fill_date": day, "pnl": pnl, "close_proceeds": fields["close_proceeds"],
                         "close_fees": fields["close_fees"]})
        record = pending["record"]["kelly"]["close_candidates"]
        record["filled"], record["unfilled"] = done, refused

    def _settlements(self, account, day):
        """Use only today's observed underlying for today's maturing books."""
        from dskit.pipeline.option_structures import structure_payoff

        result = {}
        for key, book in account.open.items():
            if book["expiry"] != day:
                continue
            symbol = book["symbol"]
            active, factor = self._active_position(book)
            if (day not in self._bars[symbol]
                    or not math.isclose(self._factors[symbol].get(day, math.nan), factor, rel_tol=1e-9)):
                raise ValueError(f"unsettleable selected book: {key}")
            legs = [(leg["right"], leg["sign"]*leg["quantity"]) for leg in active]
            strikes = [leg["strike"] for leg in active]
            result[key] = book["credit"]+self.params["bridge"]["solver"]["multiplier"]*structure_payoff(
                legs, self._bars[symbol][day]/factor, strikes)
            if book.get("hedge", {}).get("units"):
                # ADR-0312 A1 S3: the forward leg settles with the book (units x (S - F_fill) less its trade costs).
                result[key] += ReplayHedge.net_settle(book["hedge"], self._bars[symbol][day]/factor)
        return result

    def _ledger(self, trades, charge=None, hedge=None):
        """Delegate fills, daily mid marks and terminal cashflow to the shared ledger.

        Books carrying a hedge leg (``book["hedge"]["units"]`` nonzero) run in a second ledger pass with the shared
        ledger's ``fixed`` forward hedge and the ``hedge`` object's forwards; the passes are merged back into the
        account's order. With no hedged book this is the single pass it always was.
        """
        early = [b for b in trades if b.get("closed_early")]
        if early:
            # P2: books closed before expiry replay in their own pass under the ledger's exit rule (the same quotes
            # the account closed at); the rest run as ever. Hedged books are refused beside close_candidates.
            kept = [b for b in trades if not b.get("closed_early")]
            position = {id(b): i for i, b in enumerate(trades)}
            passes = [(kept, self._ledger_pass(kept, charge)), (early, self._ledger_pass(early, charge, exits=True))]
            merged = {"trades": [], "marks": []}
            for books, done in passes:
                for row in done["trades"]:
                    row["order_index"] = position[id(books[row["order_index"]])]
                    merged["trades"].append(row)
                for row in done["marks"]:
                    row["order_index"] = position[id(books[row["order_index"]])]
                    merged["marks"].append(row)
            merged["trades"].sort(key=lambda r: r["order_index"])
            merged["marks"].sort(key=lambda r: r["order_index"])
            merged["summary"] = {**passes[0][1]["summary"], "early_closed": passes[1][1]["summary"]} if kept \
                else passes[1][1]["summary"]
            return merged
        held = [b for b in trades if b.get("hedge", {}).get("units")]
        if not held:
            return self._ledger_pass(trades, charge)
        if hedge is None:
            raise ValueError("hedged books need their ReplayHedge to supply the forwards")
        plain = [b for b in trades if not b.get("hedge", {}).get("units")]
        position = {id(b): i for i, b in enumerate(trades)}
        passes = [(plain, self._ledger_pass(plain, charge)),
                  (held, self._ledger_pass(held, charge, hedge))]
        merged = {"trades": [], "marks": []}
        for books, done in passes:
            for row in done["trades"]:
                row["order_index"] = position[id(books[row["order_index"]])]
                merged["trades"].append(row)
            for row in done["marks"]:
                row["order_index"] = position[id(books[row["order_index"]])]
                merged["marks"].append(row)
        merged["trades"].sort(key=lambda r: r["order_index"])
        merged["marks"].sort(key=lambda r: r["order_index"])
        merged["summary"] = {**passes[0][1]["summary"], "hedged": passes[1][1]["summary"]} if plain \
            else passes[1][1]["summary"]
        return merged

    def _ledger_pass(self, trades, charge=None, hedge=None, exits=False):
        """One shared-ledger pass over ``trades`` (all unhedged, or all hedged with ``hedge`` supplying the forwards)."""
        from dskit.pipeline.libs.option_ledger import OptionStructureLedger

        if not trades:
            return {"trades": [], "marks": [], "summary": {}}
        rows, orders, structures = {}, [], {}
        for index, b in enumerate(trades):
            symbol, expiry, factor = b["symbol"], b["expiry"], b["factor"]
            structures[b["id"]] = [[leg["right"], leg["sign"]*leg["quantity"]] for leg in b["legs"]]
            orders.append({"date": b["fill_date"], "symbol": symbol, "expiration": expiry,
                           "strikes": [leg["strike"] for leg in b["legs"]], "structure": b["id"],
                           **({"hedge_units": b["hedge"]["units"]} if hedge else {}),
                           **({"exit": b["close_date"]} if exits else {})})
            for day in self.calendar:
                if not b["fill_date"] <= day <= expiry:
                    continue
                converted = (b.get("applied_adjustments")
                             and day >= b["applied_adjustments"][0]["effective"])
                active = b["active_legs"] if converted else b["legs"]
                factor = b["active_factor"] if converted else b["factor"]
                observed = self._factors[symbol].get(day)
                if observed is not None and not math.isclose(observed, factor, rel_tol=1e-9):
                    raise ValueError(f"basis changed while selected book open: {b['id']}")
                underlying = self._bars[symbol][day]/factor
                marker = (symbol, day, expiry, None, None)
                rows[marker] = {"symbol": symbol, "date": day, "expiration": expiry,
                                "strike": None, "right": None, "bid": None, "ask": None,
                                "underlying": underlying}
                for leg in active:
                    raw = self._quotes[symbol].get((day, expiry, leg["right"], leg["strike"]))
                    if raw is None:
                        continue
                    key = (symbol, day, expiry, leg["right"], leg["strike"])
                    rows[key] = {"symbol": symbol, "date": day, "expiration": expiry,
                                 "right": leg["right"], "strike": leg["strike"],
                                 "bid": raw["bid"]/factor if number_ok(raw["bid"]) else raw["bid"],
                                 "ask": raw["ask"]/factor if number_ok(raw["ask"]) else raw["ask"],
                                 "underlying": underlying}
        fields = ("symbol", "date", "expiration", "strike", "right", "bid", "ask", "underlying")
        order_fields = ("date", "symbol", "expiration", "strikes", "structure") + (("exit",) if exits else ())
        ledger_inputs = {"chain": list(rows.values()), "orders": orders}
        if self.adjustments:
            ledger_inputs["adjustments"] = [event.record() for event in self.adjustments.values()]
        ledger_params = {
            "chain_fields": {k: k for k in fields}, "order_fields": {k: k for k in order_fields},
            "structures": structures, "multiplier": self.params["bridge"]["solver"]["multiplier"],
            "fee_per_contract": self.params["bridge"]["solver"]["fee_per_contract_usd"],
            "fill": "nbbo", "close_rule": "exit" if exits else "expiry"}
        if hedge:
            # The units are already truncated (once, by the overlay): the ledger must not round them again.
            first = trades[0]["hedge"]["rates"]
            if any(b["hedge"]["rates"] != first for b in trades):
                raise ValueError("hedged books of one pass must share their cost rates")
            ledger_params["order_fields"] = {k: k for k in (*order_fields, "hedge_units")}
            ledger_params["hedge"] = {"rebalance": "fixed", "instrument": "forward", "round_units": False,
                                      "fee_per_share": first["hedge_fee_per_share"],
                                      "half_spread_bps": first["hedge_half_spread_bps"]}
            if hedge.optional:
                # ADR-0316 Amendment 3: the hedged search's books are marked as of one day (a carried option mark
                # carries its forward); the replay-hedge ids keep the independent mark they were recorded under.
                ledger_params["hedge"]["mark_carry"] = "with_legs"
            forwards = []
            for index, b in enumerate(trades):
                forwards.extend(hedge.forward_rows(b, index))
                if isinstance(getattr(hedge, "forwards", None), ParityForwards):
                    hedge.forwards.release()   # memory only: one book's daily chains at a time (rebuilt alike on a reread)
            ledger_inputs["hedge_forwards"] = forwards
        ledger = OptionStructureLedger("ledger", ledger_params).run(None, ledger_inputs)
        if len(ledger["trades"]) != len(trades):
            raise ValueError("shared ledger refused an admitted book")
        if hedge and hedge.overlay.REBALANCES:
            # ADR-0316: the shared ledger carries the option legs and the FIXED entry leg; what each recorded re-hedge
            # added (its held segments less its trade costs) is the child's, joined here to the trade and to every mark.
            for index, book in enumerate(trades):
                if not book["hedge"].get("rehedges"):
                    continue
                level = self._bars[book["symbol"]][book["expiry"]]/book["factor"]
                ledger["trades"][index]["pnl_usd"] += hedge.rehedge_excess(book, level)
                path = hedge.path(book)
                last = None
                for mark in ledger["marks"]:
                    if mark["order_index"] == index:
                        if hedge.optional and mark["carried"] and last is not None:
                            excess = last                     # the legs carry their mark: so does the re-hedge
                        else:
                            at = path[mark["date"]][0] if mark["date"] in path else level
                            excess = hedge.rehedge_excess(book, at, mark["date"])
                        mark["pnl_usd"] += excess
                        last = excess
        for book, row in zip(trades, ledger["trades"]):
            if row["status"] != "closed" or abs(row["pnl_usd"]-book["pnl"]) > 1e-6:
                raise ValueError("shared ledger/chronological account PnL mismatch")
            if hedge and row["max_loss_unbounded"]:
                # ADR-0313 I7: a hedged book may be unbounded WITHOUT its forward leg (a sold call the hedge covers);
                # the ledger prices the option legs alone, so the reserve check is on the book recording that.
                if not book["hedge"].get("unhedged_unbounded") or not math.isfinite(book["max_loss"]):
                    raise ValueError("shared ledger/chronological reserve mismatch")
                continue
            expected = self._floor(max(0., row["max_loss_usd"], -row["credit_usd"]),
                                   charge or self._charge({}), book["legs"],
                                   self.params["bridge"]["solver"]["multiplier"])
            held = book["hedge"]["option_reserve"] if hedge else book["reserve"]
            if abs(expected-held) > 1e-6:
                raise ValueError("shared ledger/chronological reserve mismatch")
        return ledger

    def _finish(self, method, account, decisions, rejected, snapshots, hedge=None):
        """Join shared-ledger daily marks with contribution-aware account snapshots."""
        ledger = self._ledger(account.closed, self._charge(method), hedge)
        order_keys = [t["id"] for t in account.closed]
        marks = {(order_keys[m["order_index"]], m["date"]): m for m in ledger["marks"]}
        previous, nav, peak, max_dd = account.initial, 1., 1., 0.
        curve = []
        for snap in snapshots:
            open_pnl, carried = 0., 0
            for key in snap["open_ids"]:
                mark = marks[key, snap["date"]]
                open_pnl += mark["pnl_usd"]
                carried += bool(mark["carried"])
            equity = snap["funding"]+open_pnl
            denominator = previous+snap["deposit"]
            if denominator <= 0 or equity <= 0:
                raise ValueError(f"nonpositive marked equity prevents flow-adjusted return: {snap['date']} equity "
                                 f"{equity:.2f} = funding {snap['funding']:.2f} + open marks {open_pnl:.2f} "
                                 f"({len(snap['open_ids'])} open, {carried} carried)")
            nav *= equity/denominator
            peak = max(peak, nav)
            drawdown = nav/peak-1.
            max_dd = min(max_dd, drawdown)
            curve.append({**snap, "equity": equity, "nav": nav, "drawdown": drawdown,
                          "carried_books": carried})
            previous = equity
        trades = account.closed
        if account.open:
            raise ValueError("study ended with unsettled books")
        result = {"method": method, "decisions": decisions, "trades": trades, "rejected": rejected,
                "curve": curve, "deposits": account.deposits, "contributions": account.contributions,
                "pnl": account.realized, "stress_pnl": account.realized-sum(t["stress_extra"] for t in trades),
                "final_equity": account.funding, "twr": nav-1., "max_drawdown": max_dd,
                "peak_open_books": max(len(s["open_ids"]) for s in snapshots),
                "peak_reserve": max(s["reserve"] for s in snapshots),
                "wins": sum(t["pnl"] > 0 for t in trades),
                "losses": sum(t["pnl"] < 0 for t in trades),
                "unfilled": len(rejected), **self._partial(trades),
                "contracts": sum(t["contracts"] for t in trades),
                "unbounded_books": sum(not math.isfinite(t["max_loss"]) for t in trades),
                "fees": sum(t["fees"]+t.get("close_fees", 0.) for t in trades), "ledger_summary": ledger["summary"]}
        if "decision_weeks" in self.params:
            # A check week is timing only: the key makes every read of the result refuse it as evidence.
            result["decision_weeks"] = list(self.params["decision_weeks"])
        return result

    def _verify_quote_indexes(self):
        for quotes in self._quotes.values():
            if isinstance(quotes, _SQLiteQuoteView):
                try:
                    quotes.verify_digest()
                except Exception as exc:
                    raise QuoteIndexIntegrityError(str(exc)) from exc

    def close_quote_indexes(self, *, verify=False):
        for quotes in self._quotes.values():
            if isinstance(quotes, _SQLiteQuoteView):
                quotes.close(verify=verify)

    @staticmethod
    def _release_stage_one():
        """Free what a finished stage one left behind before the climb builds its scorer (memory only).

        :meth:`_local_search_week` drops its last references to the stage-one solver and model first; collecting and
        trimming here returns them, and HiGHS's freed heap, to the OS (:func:`_return_freed_memory`).
        """
        _return_freed_memory()

    def _release_week(self, hedge=None):
        """Release what one recorded decision week built (memory only: no value, order, seed or option changes).

        The latest prepared week (read again only for the same day), the hedge's cached chains (rebuilt alike from the
        immutable quotes when a fill or the end-of-run marks read them), each quote index's page cache, and then
        the freed heap (:func:`_return_freed_memory`). What later weeks read stays: the account and its open books,
        the records, the inputs, the accuracy rows and the beta and component caches.
        """
        self._prepared_cache = {}
        if hedge is not None and isinstance(getattr(hedge, "forwards", None), ParityForwards):
            hedge.forwards.release()
        for quotes in self._quotes.values():
            if isinstance(quotes, _SQLiteQuoteView):
                quotes.release_memory()
        _return_freed_memory()

    def _method(self, method, progress, *, recorded=None, derived=None, events=None):
        self._verify_quote_indexes()
        result = self._method_impl(method, progress, recorded=recorded, derived=derived, events=events)
        self._verify_quote_indexes()
        return result

    def policy_steps(self, method_id):
        """Yield decision-time requests and accept integer policy quantities.

        Parameters
        ----------
        method_id : str
            Identity of an explicitly configured method.

        Returns
        -------
        generator
            Private program/metadata/account requests. Send nested integer
            quantities; completion returns the ordinary settled study result.

        Raises
        ------
        ValueError
            Method unknown or a submitted action is infeasible.
        """
        import copy

        matches = [m for m in self.params["methods"] if m["id"] == method_id]
        if len(matches) != 1:
            raise ValueError("unknown policy method")
        try:
            return (yield from self._method_steps(copy.deepcopy(matches[0]), None, policy=True))
        finally:
            self.close_quote_indexes(verify=True)

    def _method_impl(self, method, progress, *, recorded=None, derived=None, events=None):
        """Consume the same lifecycle with its existing MIO decision provider."""
        steps = self._method_steps(method, progress, recorded=recorded, derived=derived, events=events)
        try:
            next(steps)
        except StopIteration as done:
            return done.value
        finally:
            steps.close()
        raise RuntimeError("MIO lifecycle unexpectedly requested policy input")

    def _method_steps(self, method, progress, *, recorded=None, derived=None, events=None, policy=False):
        """Advance one account, suspending only for an external policy decision.

        ``recorded`` replays a complete result of this host exactly;
        ``derived`` consumes a foreign worker's integer actions (``method``,
        ``weeks`` and ``decisions``: date to ``{"actions", "certificates"}``)
        through ``TransportPortfolioSolve.derived`` so every valuation is this
        host's own. The two are exclusive.
        """
        if hasattr(self, "_warm_books"):
            self._warm_books.pop(method["id"], None)   # a run starts cold whatever ran before on this study
        import copy
        from dskit.pipeline.libs.option_ledger import FundedOptionAccount
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal, TransportPortfolioSolve

        p = self.params
        defects = TransportPortfolioSolve.validate_params(p["solver"])
        if defects:
            raise ValueError("; ".join(defects))
        hedge = calibrated = limited = None
        warm_weeks = Counter()
        local = (self._kelly(method) or {}).get("local_search")
        # The optional regime shrink of the forecast edge (None, and nothing below reads it, when undeclared).
        edge_shrink = (RegimeEdgeShrink(self._kelly(method))
                        if RegimeEdgeShrink.declared(self._kelly(method)) else None)
        present = self._BLOCKS.present(method)
        if present:
            # A local-search method's hedge is derived: the search is rerun on this host over this host's own hedged
            # program (ADR-0315 Amendment 3 for program mode), so the foreign actions are only compared.
            derived_search_hedge = (local is not None and set(present) == {"hedge"}
                                    and method["hedge"]["mode"] in ("replay", "program"))
            if policy or (derived is not None and not derived_search_hedge):
                raise ValueError("block_not_derived: a method with a block is solved locally, never derived or policy-scored")
            # ADR-0313: each feature attaches in its own stage (I5 calibration, I6 limits, I7 the hedge with calibration,
            # ADR-0312 S3 for the hedge). A block combination no stage attaches yet must not be silently ignored.
            if "hedge" in present:
                if self.adjustments:
                    raise ValueError("hedge_split_unsupported: a hedged run takes no split adjustment")
                # ADR-0316 Amendment 1: in the hedged search the hedge is optional, contract by contract.
                hedge = ReplayHedge(self, method["hedge"], p["hedge_parity"], optional=self._hedged_search(method))
            if "calibration" in present:
                calibrated = CalibratedEdge(self, method)
            if "exposure_limits" in present:
                limited = GreeksExposure(self, method["exposure_limits"], p["exposure_greeks"], hedge)
        # ADR-0318: the optional edge weights (None, and nothing below reads them, when no key is declared); ADR-0322's
        # forward centre reads the hedge's own parity forwards.
        edge_weights = (EdgeWeights(self, self._kelly(method), None if hedge is None else hedge.forwards)
                        if any(key in (self._kelly(method) or {}) for key in EdgeWeights.EDGE_KEYS) else None)
        if recorded is not None and derived is not None:
            raise ValueError("recorded replay and derived actions are exclusive")
        if (derived is not None or policy) and self._sizer(method) is not None:
            # A foreign worker's actions are the sized counts, which the stage-1 certificate does not cover, and a
            # policy scores the stage-1 program only: a sizer method solves locally or replays a recorded result.
            raise ValueError("a sizer method is neither derived from foreign actions nor scored by a policy")
        if local is not None and policy:
            # A policy supplies the quantities; the local search IS the policy of its method (ADR-0307).
            raise ValueError("a local-search method is not scored by a policy")
        recorded_decisions = derived_decisions = None
        if recorded is not None:
            import json
            json.dumps(recorded, allow_nan=False)
            if (not isinstance(recorded, dict) or recorded.get("method") != method
                    or not isinstance(recorded.get("decisions"), list)
                    or [d.get("date") for d in recorded["decisions"]] != self.weeks):
                raise ValueError("recorded method or decision calendar differs")
            recorded_decisions = {d["date"]: d for d in recorded["decisions"]}
        if derived is not None:
            import json
            json.dumps(derived, allow_nan=False)
            # ADR-0302: a method declaring a search or a warm start carries the foreign week's records of them beside
            # its actions (``kelly_strategy``); every other method's entries are exactly as before.
            entry_keys = {"actions", "certificates"} | (
                {"kelly_strategy"} if isinstance(method.get("kelly"), dict)
                and any(key in method["kelly"] for key in self._KELLY_STRATEGY_KEYS) else set())
            if local is not None and "start" in local:
                entry_keys.add("stage1")
            if (not isinstance(derived, dict) or set(derived) != {"method", "weeks", "decisions"}
                    or derived["method"] != method["id"] or derived["weeks"] != self.weeks
                    or not isinstance(derived["decisions"], dict)
                    or any(day not in self.weeks or not isinstance(entry, dict)
                           or set(entry) != entry_keys
                           for day, entry in derived["decisions"].items())):
                raise ValueError("derived method or decision calendar differs")
            derived_decisions = dict(derived["decisions"])
        consumed = set()
        account = FundedOptionAccount(
            p["initial"], p["deposit"], p["deposit_every_days"], self.calendar[0],
            deposit_end_before=self.clocks["entry_end_before"] if self.clocks else None)
        charge = self._charge(method)
        hedged_search = hedge is not None and self._hedged_search(method)
        decisions, rejected, snapshots, pending = [], [], [], None
        close_spec = CloseCandidates.spec(self._kelly(method))
        closer = None if close_spec is None else CloseCandidates(self, close_spec)
        above_exercise = bool((self._kelly(method) or {}).get(self._ABOVE_EXERCISE))   # ADR-0320
        not_in_the_money = bool((self._kelly(method) or {}).get(self._NOT_IN_THE_MONEY))   # ADR-0323
        premium_cover = (self._kelly(method) or {}).get(self._PREMIUM_COVER)                 # ADR-0324
        credit_floor = (self._kelly(method) or {}).get(self._CREDIT_FLOOR)                   # ADR-0325
        pending_closes = raw_menu = close_week = close_program = None
        for day in self.calendar:
            self._apply_adjustments(account, day, charge)
            if hedge is not None:
                hedge.rehedge(account.open.values(), day, charge)   # ADR-0316: a no-op unless the hedge rebalances
            deposited = account.advance(day, self._settlements(account, day))
            if pending_closes is not None:
                self._close_fills(closer, account, pending_closes, day)
                pending_closes = None
            if pending is not None:
                survivors, refusals = [], []
                for book in pending["books"]:
                    filled, reason = self._fill(book, day, charge)
                    if filled is not None and above_exercise:
                        reason = self._fill_at_exercise(filled, day)       # ADR-0320: the same test at the fill
                        filled = None if reason else filled
                    if filled is not None and not_in_the_money:
                        reason = self._fill_in_the_money(filled, day)      # ADR-0323: the same test at the fill
                        filled = None if reason else filled
                    if filled is not None and premium_cover is not None:
                        reason = self._fill_premium_uncovered(filled, premium_cover)   # ADR-0324: the row at the fill
                        filled = None if reason else filled
                    if filled is None:
                        rejected.append({**book, "status": "unfilled", "fill_date": day, "reason": reason})
                        refusals.append({"id": book["id"], "reason": reason})
                    else:
                        if hedge is not None:
                            hedge.attach(filled, day, charge)
                            if hedged_search and filled["hedge"]["status"] not in ("ok", ReplayHedge.UNHEDGED):
                                # ADR-0315 Amendment 3: the search chose the hedged book; without its forward leg it
                                # is another position, so the options do not fill either (all or none).
                                reason = f"{self._HEDGE_UNATTACHED}:{filled['hedge']['status']}"
                                rejected.append({**book, "status": "unfilled", "fill_date": day, "reason": reason})
                                refusals.append({"id": book["id"], "reason": reason})
                                continue
                        if credit_floor is not None and self._fill_credit_floor(filled, credit_floor):
                            # ADR-0325: after the hedge attaches, on the book's fill credit and its recorded max_loss.
                            rejected.append({**book, "status": "unfilled", "fill_date": day,
                                             "reason": self._BELOW_FLOOR})
                            refusals.append({"id": book["id"], "reason": self._BELOW_FLOOR})
                            continue
                        survivors.append(filled)
                shock = self._shock(method)
                if self._filled_scope(shock):
                    admission = self._postfill_shock(account, day, shock, survivors, refusals,
                                                     hedge is not None and hedge.is_program)
                    pending["record"]["shock_admission"] = admission
                    if admission["status"] != "admissible":
                        rejected.extend({**b, "status": "unfilled", "reason": admission["status"]}
                                        for b in survivors)
                        survivors = []
                limits = self._limits(account, method, pending["components"])
                over = hedge.reserve_over(account.open.values(), limits) if hedge is not None and survivors else None
                if over is not None:
                    # ADR-0316 Amendment 1: the re-struck open reserve is over the cap, so nothing new is admitted.
                    pending["record"][ReplayHedge.RESERVE_OVER] = {"date": day, **over,
                                                                   "blocked": [b["id"] for b in survivors]}
                    rejected.extend({**b, "status": "unfilled", "reason": ReplayHedge.RESERVE_OVER} for b in survivors)
                    survivors = []
                if survivors and not account.admit(day, survivors, limits):
                    rejected.extend({**b, "status": "unfilled", "reason": "repriced_shared_cap"} for b in survivors)
                pending = None
            if day in self.weeks:
                if not self._week_selected(day):
                    # ADR-0313 M1: a week the document did not list is plain cash: no prepare, no solve.
                    record = {"date": day, "candidate_books": 0, "candidate_contracts": 0, "eligible_by_symbol": {},
                              "refusals": [], "components": {"groups": []}, "funding": account.funding,
                              "open_reserve": sum(b["reserve"] for b in account.open.values()),
                              "status": self._WEEK_NOT_SELECTED}
                else:
                    groups, metadata, refusals = self._prepare(day)
                    raw_menu = None if closer is None else (groups, metadata)   # P2: the held books' forecasts live here
                    # Memory only: this day is prepared once here; the raw menu is freed as soon as the hedge and the
                    # filters below have replaced it, instead of living through stage one and the climb.
                    self._prepared_cache = {}
                    if (self._kelly(method) or {}).get("settleable_only"):
                        # ADR-0315 Amendment 2: per method and outside _prepare, so the shared prepared week is untouched.
                        groups, metadata, excluded = self._settleable_candidates(groups, metadata)
                        refusals = [*refusals, *excluded]
                    week_cal = adjusts = None
                    if calibrated is not None:
                        warm = calibrated.week_warm(day)
                        warm_weeks["warm" if warm else "warmup"] += 1
                        if warm:
                            # ADR-0313 B2 steps 1-2: the item features and the walk-row exclusions (the adjust is step 5).
                            groups, metadata, excluded, week_cal = calibrated.exclude(day, groups, metadata)
                            refusals = [*refusals, *excluded]
                    at_exercise = None
                    if above_exercise:
                        # ADR-0320: per method, after the calibration fixed its side pairing on the full menu and
                        # before the hedge rewrite reads the items.
                        groups, metadata, excluded, at_exercise = self._above_exercise_candidates(groups, metadata)
                        refusals = [*refusals, *excluded]
                    in_the_money = None
                    if not_in_the_money:
                        # ADR-0323: in the same place, after the exercise cut (an item it took is not counted twice).
                        groups, metadata, excluded, in_the_money = self._in_the_money_candidates(groups, metadata)
                        refusals = [*refusals, *excluded]
                    week_hedge = None
                    if hedge is not None and hedge.is_program:
                        # ADR-0313 B2 steps 2-3: the hedged candidate set, then the hedge rewrite (per method, never in _prepare).
                        groups, metadata, excluded, week_hedge = hedge.candidates(
                            groups, metadata, p["bridge"]["solver"]["multiplier"])
                        refusals = [*refusals, *excluded]
                    week_limits = None
                    if limited is not None:
                        # ADR-0313 I6: the candidates whose Greeks can be priced, after the hedge rewrite (its units enter k).
                        groups, metadata, excluded, week_limits, _ = limited.candidates(day, groups, metadata)
                        refusals = [*refusals, *excluded]
                    if premium_cover is not None:
                        # ADR-0324: after every cut and the hedge rewrite (which replaces the group's rows).
                        groups = self._premium_cover_candidates(groups, metadata, premium_cover)
                    if credit_floor is not None:
                        # ADR-0325: in the same place, after the cover row.
                        groups = self._credit_floor_candidates(groups, metadata, credit_floor)
                    if week_cal is not None:
                        # B2 step 5: the adjust against the group AS CONFIGURED (hedged nominal), after every exclusion.
                        adjusts = calibrated.adjust(day, groups, metadata)
                    # ADR-0326: a method's declared groups are its component cap's groups (nothing is estimated).
                    components = (self._declared_components(method) if self._COMPONENT_GROUPS in method
                                  else self._components(day) if method["component_fraction"] is not None
                                  else {"groups": []})
                    limits = self._limits(account, method, components)
                    record = {"date": day, "candidate_books": len(groups),
                              "candidate_contracts": self._candidate_contracts(groups, metadata),
                              "eligible_by_symbol": dict(Counter(m["symbol"] for m in metadata)),
                              "refusals": refusals, "components": components, "funding": account.funding,
                              "open_reserve": sum(b["reserve"] for b in account.open.values())}
                    if at_exercise is not None:
                        record[self._ABOVE_EXERCISE] = at_exercise
                    if in_the_money is not None:
                        record[self._NOT_IN_THE_MONEY] = in_the_money
                    if week_hedge is not None:
                        record["hedge"] = {"mode": "program", "excluded": dict(week_hedge)}
                    if calibrated is not None:
                        record["calibration"] = {"warm": week_cal is not None, "map": calibrated.map_for(day) is not None,
                                                 "excluded": dict(week_cal or {})}
                    exposure_rows = None
                    if limited is not None:
                        record["exposure"] = {"status": "within", "excluded": dict(week_limits)}
                        if groups:
                            try:
                                exposure_rows, detail = limited.rows(day, groups, metadata, account.funding,
                                                                     list(account.open.values()))
                            except ValueError as exc:
                                code = str(exc).split(":", 1)[0]
                                if code not in (ExposureLimits.RISK_INPUT, ExposureLimits.HELD_BREACH):
                                    raise
                                record["exposure"]["status"] = code
                            else:
                                record["exposure"].update(detail)
                    repaired = {m["id"]: m["cdf_noise_raised"] for m in metadata if "cdf_noise_raised" in m}
                    if repaired:
                        # Only a repaired week carries the key, so a monotone forecast's record is unchanged.
                        record["cdf_noise_repaired"] = {"rows": len(repaired), "largest": max(repaired.values()),
                                                        "raised": repaired}
                    if self.pairs is not None:
                        record["eligible_by_pair"] = dict(Counter(m["pair_id"] for m in metadata))
                        record["fitted"] = sum(bool(m["method_fitted"]) for m in metadata)
                        record["fallback"] = len(metadata)-record["fitted"]
                    shock = self._shock(method)
                    held = None
                    if self._filled_scope(shock):
                        estimate, held = self._account_shock(list(account.open.values()), day, shock,
                                                             hedge is not None and hedge.is_program)
                        limit = shock["loss_fraction"]*max(0., account.funding)
                        tolerance = p["solver"]["parity_tolerance"]
                        record["shock"] = {
                            "scope": shock["scope"], "betas": dict(estimate["betas"]),
                            "observations": estimate["observations"], "limit": limit,
                            "held_ids": sorted(account.open), "held": held, "losses": None,
                            "projected": None,
                            "status": "input_unavailable" if held is None
                            else "held_breach" if any(v > limit+tolerance for v in held.values())
                            else "within"}
                    kelly = self._kelly(method)
                    if kelly is not None:
                        estimate = self._kelly_estimate(day, kelly["beta_lookback"])
                        # A name whose window holds a nonfinite bar is dropped, with its candidates, for this week.
                        if estimate["dropped"]:
                            kept = [i for i, m in enumerate(metadata) if m["symbol"] not in estimate["dropped"]]
                            groups, metadata = [groups[i] for i in kept], [metadata[i] for i in kept]
                            # The counts are of the candidates the week can trade, after the drop.
                            record.update(candidate_books=len(groups),
                                          candidate_contracts=self._candidate_contracts(groups, metadata),
                                          eligible_by_symbol=dict(Counter(m["symbol"] for m in metadata)))
                            if self.pairs is not None:
                                record["eligible_by_pair"] = dict(Counter(m["pair_id"] for m in metadata))
                                record["fitted"] = sum(bool(m["method_fitted"]) for m in metadata)
                                record["fallback"] = len(metadata)-record["fitted"]
                        # Wealth to size on is the capital not already committed: funding less every open book's reserve.
                        w0 = account.remaining(self.params["symbols"], 1.)
                        weights = self._move_weights(day, kelly, self._mean_dte(metadata), estimate["names"])
                        record["kelly"] = {
                            "fraction": kelly["fraction"], "gamma": 1./kelly["fraction"], "w0": w0,
                            "funding": account.funding, "open_reserve": record["open_reserve"],
                            "cash_buffer": kelly["cash_buffer"],
                            # ADR-0326: only a method that declares the buffer records it.
                            **({self._CAP_BUFFER: kelly[self._CAP_BUFFER]} if self._CAP_BUFFER in kelly else {}),
                            "gap": dict(kelly["gap"]), "wealth_lo": kelly["wealth_floor"]*w0,
                            "betas": dict(estimate["betas"]), "dropped": list(estimate["dropped"]),
                            "candidates": len(metadata), **weights,
                            "status": (weights["status"] if w0 > 0 else "nonpositive_capital")
                            if metadata or not estimate["dropped"] else "no_candidate_with_history"}
                    joint_history = None
                    if kelly is not None and self._JOINT_SCENARIOS in kelly:
                        # The joint-scenario arm reads its copula history now, so a week without it solves nothing.
                        groups, metadata, joint_history = self._joint_week_history(
                            day, kelly[self._JOINT_SCENARIOS], groups, metadata, record)
                    sizer = self._sizer(method)
                    if sizer is not None:
                        # ADR-0300: the sizer's risk inputs are read before stage 1, as the kelly estimate is, so a week
                        # it cannot size solves nothing.
                        record["sizer"] = self._sizer_inputs(day, method, account)
                    over = hedge.reserve_over(account.open.values(), limits) if hedge is not None else None
                    if over is not None:
                        # ADR-0316 Amendment 1: the re-struck open reserve is over the cap: the week admits nothing.
                        record[ReplayHedge.RESERVE_OVER] = {"date": day, **over, "blocked": []}
                        record["status"] = ReplayHedge.RESERVE_OVER
                    elif any(lim["upper"] < -1e-5 for lim in limits):
                        record["status"] = "existing_cap_breach_cash"
                    elif (self.clocks and (day == self.calendar[-1]
                          or self.calendar[self.calendar.index(day)+1] >= self.clocks["entry_end_before"])):
                        record["status"] = "no_entry_fill_session"
                    elif calibrated is not None and week_cal is None:
                        # ADR-0313 A8: no map, a cold map: nothing is solved and the raw edge is never traded instead.
                        record["status"] = "calibration_warmup"
                    elif "shock" in record and record["shock"]["status"] != "within":
                        record["status"] = ("shock_risk_input" if held is None else "shock_held_breach")
                    elif "exposure" in record and record["exposure"]["status"] != "within":
                        record["status"] = record["exposure"]["status"]
                    elif "kelly" in record and record["kelly"]["status"] != "estimated":
                        record["status"] = self._KELLY_RISK_INPUT
                    elif "sizer" in record and record["sizer"]["status"] != "estimated":
                        record["status"] = self._KELLY_RISK_INPUT
                    elif not groups or day == self.calendar[-1]:
                        record["status"] = "no_eligible_candidates"
                    else:
                        mult = p["bridge"]["solver"]["multiplier"]
                        risk = self._risk_charge(method)
                        configured = [{**g, "radius": method["rho"], "scale": self._group_scale(method, g, meta),
                                       "reserve_rows": g["reserve_rows"]
                                       + self._charge_coefficients(charge, meta["items"], mult),
                                       **({} if risk is None else {"risk_charge": dict(risk)}),
                                       **({} if adjusts is None else {"value_adjust": adjusts[g["id"]]})}
                                      for g, meta in zip(groups, metadata)]
                        edge_multipliers = None
                        if edge_weights is not None:
                            # ADR-0318: the weighted edge enters the groups themselves, so the start program, the
                            # search's scorer and every replay of this week read the same value_adjust.
                            configured, record["kelly"]["edge_weights"], edge_multipliers = edge_weights.apply(
                                day, configured, metadata)
                        cal_regime = None
                        if edge_shrink is not None:
                            # The regime shrink of the edge, from the books this account settled before ``day``.
                            cal_regime = edge_shrink.regime(record["kelly"]["sigma_daily"])
                            configured, record["kelly"]["calibration"], edge_multipliers = edge_shrink.apply(
                                day, configured, metadata, account.closed, record["kelly"]["sigma_daily"],
                                edge_multipliers)
                        solver_params = p["solver"]
                        if kelly is not None and any(key in kelly for key in ("max_groups", *self._KELLY_STRATEGY_KEYS)):
                            solver_params = self._kelly_solver_params(p["solver"], kelly)
                        solver = self._solver(solver_params)
                        program = {"groups": configured,
                                   "caps": self._caps(self._limits(account, method, components, solve=True), metadata)}
                        if shock is not None:
                            estimate = self._betas(day, shock["beta_lookback"])
                            rows = self._shock_rows(shock, estimate["betas"], metadata, configured,
                                                    mult, account.funding, held)
                            program["joint_rows"] = rows
                        if exposure_rows:
                            program["joint_rows"] = [*program.get("joint_rows", []), *exposure_rows]
                        if kelly is not None:
                            # The shock's move terms become joint wealth scenarios: each scenario's profit is the move's
                            # terminal loss against the no-move loss (the credit cancels), beside the expected profit the
                            # solver adds itself; a move the history gives no weight is recorded but not modelled (its
                            # floor would be a cap). Each book's deviation is centred so that its probability-weighted
                            # deviation over the quiet cell and the moves is zero: the expectation stays its forecast's.
                            terms = self._move_terms([*kelly["moves"], 0.], estimate["betas"], metadata, configured, mult)
                            rows = [{"id": f"shock:{move}", "terms": terms[move], "upper": 0.} for move in kelly["moves"]]
                            program["utility"] = {
                                "w0": record["kelly"]["w0"], "gamma": record["kelly"]["gamma"],
                                "n_tangents": kelly["n_tangents"], "core": kelly["core"],
                                "wealth_lo": record["kelly"]["wealth_lo"],
                                # A name's expiries are one risk: the solver charges them on their summed dispersion.
                                "aggregate": {meta["id"]: meta["symbol"] for meta in metadata},
                                "joint": self._centred_scenarios(terms, kelly["moves"], record["kelly"]["weights"],
                                                                 record["kelly"]["quiet"])}
                            if "name_spread" in kelly:
                                # ADR-0318: the declared multiplier on every name's own dispersion charge.
                                program["utility"]["charge_scale"] = kelly["name_spread"]
                            if hedged_search and hedge.overlay.REBALANCES:
                                # ADR-0316 Amendment 1: a daily re-struck hedge is scored on seeded PATHS per move, so
                                # the re-hedge P&L and costs along each path are in the scenarios the objective sizes on.
                                program["utility"]["joint"] = hedge.path_scenarios(
                                    terms, kelly["moves"], record["kelly"]["weights"], record["kelly"]["quiet"],
                                    estimate["betas"], record["kelly"]["sigma_daily"], metadata)
                                record["kelly"]["rehedge_paths"] = {
                                    "paths": hedge.overlay.params["rehedge_paths"],
                                    "seed": hedge.overlay.params["rehedge_seed"],
                                    "scenarios": len(program["utility"]["joint"])}
                            if joint_history is not None:
                                if hedged_search and hedge.overlay.REBALANCES:
                                    raise ValueError("joint_scenarios cannot score a daily re-struck hedge's paths")
                                self._joint_utility(day, kelly[self._JOINT_SCENARIOS], program, configured, metadata,
                                                    joint_history, record)
                        close_week = close_program = None
                        if closer is not None:
                            close_week = closer.week(day, account, raw_menu, mult, estimate["betas"],
                                                     [*kelly["moves"], 0.], record["kelly"]["w0"],
                                                     record["kelly"]["wealth_lo"])
                            record["kelly"][CloseCandidates.KEY] = close_week["record"]
                            if close_week["groups"]:
                                close_program = self._close_program(program, close_week, metadata, terms, kelly,
                                                                    record["kelly"], account, method, components)
                        local_week = None
                        if local is not None:
                            # ADR-0307: the one-stage program above is only SCORED (never built as a model): the week
                            # climbs its exact objective from the start program's selection. Each route re-runs the search.
                            if derived_decisions is not None and day not in derived_decisions:
                                raise ValueError("derived actions lack an eligible week: "+day)
                            if derived_decisions is not None:
                                consumed.add(day)
                            local_week = self._local_search_week(
                                day, method, kelly, program, configured, metadata, account, components, mult,
                                None if derived_decisions is None else derived_decisions[day],
                                None if recorded_decisions is None else recorded_decisions[day],
                                None if close_program is None else {"week": close_week, "program": close_program})
                            selection = local_week["selection"]
                        elif policy:
                            from dskit.pipeline.libs.pyomo import TransportActionScore

                            scorer = TransportActionScore(program, {
                                "parity_tolerance": p["solver"]["parity_tolerance"]})
                            request = {"date": day, "program": program, "metadata": metadata,
                                       "account": {"funding": account.funding, "cash": account.cash,
                                                   "contributions": account.contributions,
                                                   "realized": account.realized,
                                                   "open": account.open}}
                            quantities = yield copy.deepcopy(request)
                            selection = scorer.evaluate(quantities)
                            record["decision_source"] = "policy"
                            strategy = ("policy", None)
                        elif derived_decisions is not None:
                            if day not in derived_decisions:
                                raise ValueError("derived actions lack an eligible week: "+day)
                            claimed = derived_decisions[day]
                            consumed.add(day)
                            strategy = ("derived", claimed.get("kelly_strategy"))
                            try:
                                selection = solver.derived(program, claimed["actions"],
                                                           claimed["certificates"])["selection"]
                            except QuoteIndexIntegrityError:
                                raise
                            except Exception as exc:  # name the week of any refusal, typed or not
                                if not isinstance(exc, RecordedCheckRefusal):
                                    exc = RecordedCheckRefusal(str(exc), "derived_actions", "other")
                                exc.week = day
                                raise exc
                        elif recorded_decisions is None:
                            selection = solver.run(None, program)["selection"]
                            strategy = ("live", {"search": solver.last_search, "warm_start": solver.last_warm_start})
                        else:
                            claimed = recorded_decisions[day]
                            strategy = ("recorded", claimed.get("kelly") if isinstance(claimed, dict) else None)
                            if sizer is not None and "stage1" in claimed:
                                # A sized week records stage 1 apart: its selection and certificate are what the stage-1
                                # program certifies; the sized counts are checked by the sizer's own replay below.
                                claimed = claimed["stage1"]
                            if (not isinstance(claimed, dict) or "selection" not in claimed
                                    or "certificates" not in claimed):
                                raise ValueError("eligible decision lacks recorded solve evidence")
                            selection = solver._recorded(program, claimed["selection"], claimed["certificates"])
                        timed_out = "timeout" in selection
                        uncertified = None
                        if (timed_out and kelly is not None and kelly.get("accept_uncertified")
                                and selection.get("timeout") == "gap" and selection.get("candidate") is not None
                                and (selection.get("certificates") or [{}])[0].get("strategy_outcome") == "declined"):
                            # ADR-0301 amendment: the support incumbent of a declined certification is traded, and the
                            # week says so. The envelope stays the recorded selection, so a replay re-derives the same choice.
                            candidate = selection["candidate"]
                            uncertified = {"outcome": "declined", "value": candidate.get("value"),
                                           "bound": candidate.get("bound"), "gap": candidate.get("gap")}
                            timed_out = False
                        else:
                            candidate = selection
                        books = [] if timed_out else self._books(candidate, metadata, charge)
                        if calibrated is not None and books:
                            self._calibration_fields(books, program, candidate, metadata, adjusts)
                        if edge_multipliers is not None and books:
                            # ADR-0318: ``expected`` is the weighted value the search saw; ``expected_raw`` the forecast's.
                            index = {m["id"]: i for i, m in enumerate(metadata)}
                            for book in books:
                                i = index[book["id"]]
                                adjust = math.fsum(a*q for a, q in zip(configured[i]["value_adjust"],
                                                                       candidate["quantities"][i], strict=True))
                                book.update(edge_multiplier=edge_multipliers[book["id"]],
                                            expected_raw=book["expected"]-adjust)
                            if edge_weights is not None and edge_weights.cuts:
                                # The two-scale and forward-centred edges: their parts of ``expected_raw - expected``.
                                edge_weights.stamp(books, metadata, candidate["quantities"])
                        if edge_shrink is not None and books:
                            edge_shrink.stamp(books, configured, metadata, candidate["quantities"], cal_regime, day)
                        status = "timeout_skipped" if timed_out else "selected" if books else "cash"
                        certificates = [{k: v for k, v in c.items() if k != "binding"}
                                        for c in selection.get("certificates", [])]
                        if local_week is not None:
                            if local_week["stage1"] is not None:
                                record["stage1"] = copy.deepcopy(local_week["stage1"])
                            certificates = copy.deepcopy(local_week["certificates"])
                        if sizer is not None and not timed_out and books:
                            # ADR-0300: stage 1 (above, the locked formulation's program) chose the books; stage 2 sizes
                            # them. The stage-1 selection and certificate stay in the record so a replay checks both.
                            record["stage1"] = {"selection": {k: copy.deepcopy(v) for k, v in selection.items()
                                                              if k != "certificates"},
                                                "certificates": copy.deepcopy(certificates)}
                            claimed = recorded_decisions[day] if recorded_decisions is not None else None
                            sized = self._size_books(day, method, configured, metadata, account, selection, books, mult,
                                                     record["sizer"], claimed)
                            certificates = certificates+[sized["certificate"]]
                            if sized["status"] == "sized":
                                selection, books = sized["selection"], sized["books"]
                                status = "selected" if books else "cash"
                            else:
                                books, timed_out, status = [], True, "timeout_skipped"
                        record.update(status=status,
                                      selection={k: copy.deepcopy(v) for k, v in selection.items()
                                                 if k != "certificates"},
                                      certificates=certificates,
                                      books=copy.deepcopy(books))
                        if uncertified is None:
                            candidate = selection
                        if shock is not None:
                            losses = ({row["id"].split(":", 1)[1]: None for row in rows} if timed_out
                                      else self._shock_losses(rows, metadata, candidate["quantities"]))
                            if held is None:
                                record["shock"] = {
                                    "betas": dict(estimate["betas"]), "observations": estimate["observations"],
                                    "limit": rows[0]["upper"], "losses": losses}
                            else:
                                record["shock"].update(losses=losses, projected=None if timed_out else {
                                    move: held[move]+loss for move, loss in losses.items()})
                        if kelly is not None:
                            record["kelly"]["losses"] = ({row["id"].split(":", 1)[1]: None for row in rows} if timed_out
                                                         else self._shock_losses(rows, metadata, candidate["quantities"]))
                            if kelly.get("accept_uncertified"):
                                # Only a method that declares the key carries the field: earlier kelly records are unchanged.
                                record["kelly"]["uncertified"] = uncertified
                            if any(key in kelly for key in self._KELLY_STRATEGY_KEYS):
                                record["kelly"].update(self._strategy_records(kelly, strategy, selection))
                            # The lp screen is a restriction: it drops candidate groups with no edge that could hedge.
                            # How many it dropped this week is a decision field, not only a log line.
                            record["kelly"]["screen"] = (None if policy else dict(solver.last_screen)
                                                         if local_week is None else local_week["screen"])
                            # How the charge compares with the book it sized (exact sd, its dispersion, their ratio and the
                            # fraction actually applied): the labelled fraction is nominal. A record only; None when no solve.
                            record["kelly"]["book"] = None if timed_out else dict(candidate["utility"]["book"])
                            # How the strategy decided the week and where the bound came from (the termination fields keep
                            # their usual meaning): a failed relaxation is a skipped week that says so here.
                            if local_week is not None:
                                record["kelly"]["local"] = copy.deepcopy(local_week["local"])
                                solve_certificate = local_week["certificates"][-1]
                            else:
                                solve_certificate = (selection.get("certificates") or [{}])[0]
                            record["kelly"]["solve"] = {k: solve_certificate.get(k)
                                                        for k in ("strategy_outcome", "bound_source")}
                        if local_week is not None and local_week.get("close") is not None:
                            outcome = local_week["close"]
                            record["kelly"][CloseCandidates.KEY].update(state=outcome["state"], closing=list(outcome["closing"]))
                            if outcome["closing"]:
                                pending_closes = {"ids": list(outcome["closing"]), "record": record, "date": day}
                        if books:
                            pending = {"books": books, "components": components, "record": record}
                decisions.append(record)
                if events is not None and day in self.weeks:
                    selection = record.get("selection", {})
                    traded = record.get("kelly", {}).get("uncertified")
                    if traded and isinstance(selection.get("candidate"), dict):
                        # An uncertified week trades the envelope's candidate: the event audits what was traded.
                        selection = selection["candidate"]
                    certs = record.get("certificates", [])
                    audited = {k: selection.get(k) for k in ("value", "bound", "gap")
                               if k in selection}
                    events({"type": "weekly_decision", "method": method["id"], "date": day,
                            "status": record["status"], "candidate_books": record["candidate_books"],
                            "candidate_contracts": record["candidate_contracts"],
                            "audited_selection": audited,
                            "timeout": record["status"] == "timeout_skipped",
                            "timeout_reason": None if traded else selection.get("timeout"),
                            **({"uncertified": True} if traded else {}),
                            "selected_books": [{**{k: book.get(k) for k in
                                ("id", "symbol", "expiry", "credit", "reserve", "contracts")},
                                "legs": [{k: leg.get(k) for k in ("right", "strike", "sign", "quantity")}
                                         for leg in book.get("legs", [])]}
                                for book in record.get("books", [])],
                            "solver_certificates": [{k: cert.get(k)
                                for k in ("objective", "bound", "gap", "seconds")} for cert in certs],
                            "provisional": True})
                # Memory only (owner 2026-11-16): the week is recorded, so nothing that built it is read again; drop
                # the menu, the scored program, its scenarios and the search's working state before the next week.
                groups = metadata = configured = program = terms = rows = local_week = solver = None
                raw_menu = close_week = close_program = None
                selection = candidate = edge_multipliers = adjusts = exposure_rows = scorer = request = None
                self._release_week(hedge)
                if progress is not None:
                    progress(method["id"], len(decisions), len(self.weeks), record["status"])
            snapshot = {"date": day, "deposit": deposited, "contributions": account.contributions,
                        "realized": account.realized, "funding": account.funding,
                        "cash": account.cash, "open_ids": sorted(account.open),
                        "reserve": sum(b["reserve"] for b in account.open.values())}
            snapshots.append(snapshot)
            if events is not None:
                events({"type": "daily_account_snapshot", "method": method["id"], "date": day,
                        "realized_pnl_usd": account.realized, "contributions_usd": account.contributions,
                        "funding_usd": account.funding, "cash_usd": account.cash,
                        "open_books": len(account.open), "open_reserve_usd": snapshot["reserve"],
                        "provisional": True})
        if pending is not None:
            raise ValueError("unprocessed order at study end")
        if derived_decisions is not None and set(derived_decisions) != consumed:
            raise ValueError("derived actions for an ineligible week")
        result = self._finish(method, account, decisions, rejected, snapshots, hedge)
        if closer is not None:
            early = [t for t in account.closed if t.get("closed_early")]
            result[CloseCandidates.KEY] = {"spec": dict(close_spec), "closed": len(early),
                                           "pnl": sum(t["pnl"] for t in early),
                                           "close_fees": sum(t["close_fees"] for t in early),
                                           "ids": [t["id"] for t in early]}
        if calibrated is not None:
            result["calibration"] = calibrated.record(warm_weeks)
        if limited is not None:
            result["exposure"] = {"block": dict(limited.limits.params), "greeks": copy.deepcopy(p["exposure_greeks"]),
                                  "counts": dict(limited.counts)}
        if hedge is not None:
            result["hedge"] = hedge.record()
            if hedge.is_program:
                result["hedge"].update(hedge.cost_excess(account.closed))
        if events is not None:
            for point in result["curve"]:
                events({"type": "marked_equity_point", "method": method["id"], "date": point["date"],
                        "equity_usd": point["equity"], "nav": point["nav"],
                        "twr": point["nav"]-1., "drawdown": point["drawdown"],
                        "provisional": True})
            events({"type": "method_metrics", "method": method["id"], "pnl_usd": result["pnl"],
                    "stress_pnl_usd": result["stress_pnl"], "twr": result["twr"],
                    "max_drawdown": result["max_drawdown"], "final_equity_usd": result["final_equity"],
                    "contracts": result["contracts"], "unfilled": result["unfilled"],
                    "provisional": True})
        if recorded is not None:
            self._check_recorded(result, recorded)
        return result

    #: Result keys added after results were first recorded, each derived wholly from recorded keys (``partial``
    #: from ``trades``): a record written before one existed lacks it and still replays (ADR-0337).
    _ADDED_SINCE_RECORDED = ("partial",)

    @classmethod
    def _check_recorded(cls, result, recorded):
        """Refuse a replayed ``result`` that differs from its ``recorded`` one in any key it has."""
        for key, value in result.items():
            if key in cls._ADDED_SINCE_RECORDED and key not in recorded:
                continue
            if key not in recorded or recorded[key] != value:
                raise ValueError("recorded method differs from authoritative replay: "+key)

    def run(self, progress=None):
        """Run every predeclared method sequentially on the same calendar.

        Parameters
        ----------
        progress : callable or None
            Optional callback(method_id, completed_weeks, total_weeks, status).

        Returns
        -------
        dict
            Full decisions, fills, trades, daily funded equity and method results.

        Raises
        ------
        ValueError
            Data, chronology, solver certification or accounting fails.
        """
        import copy

        methods = [self._method(m, progress) for m in self.params["methods"]]
        document = {"params": copy.deepcopy(self.params), "methods": methods,
                    "calendar": self.calendar, "decision_dates": self.weeks,
                    "research_only": True, "pricing": "next_session_eod_nbbo",
                    "american_assignment_unmodeled": True}
        if "decision_weeks" in self.params:
            document["decision_weeks"] = list(self.params["decision_weeks"])
        return document


#: The prepared week's producers as defined here; a study caches its weeks only while every one is still in place.
_PREPARE_FUNCTIONS = {name: WeeklyOptionPortfolioStudy.__dict__[name]
                      for name in ("_prepare", "_prepare_week", "_prepared_key", "_loss_row", "_pair")}
_NODE_PREPARE = _AllQuotedOptionContext._prepare
_QUOTE_ITER_FOR = _SQLiteQuoteView.__dict__["iter_for"]


if __name__ == "__main__":
    sys.exit(main())


class MIOPacketPlan(StudyNode):
    """Validate the child contract against an independently rebuilt generic plan."""

    outputs = ("plan",)

    def run(self, ctx, inputs):
        plan = self.plan()
        if inputs["plan"] != plan:
            raise ValueError("substituted plan")
        return {"plan": JsonArtifact(plan)}


class MIOPacketStudy(StudyNode):
    """Run every fixed method and independently replay its accounting evidence.

    Parameters
    ----------
    params : dict
        ``study`` (the executable study) and optional ``recorded`` (null or
        an absolute directory of worker action files, one
        ``<method_id>.json`` plus its ``.sha256`` sidecar per method, as
        ``index_options.mio_worker.MIOMethodWorker`` writes them). A
        recorded method is re-derived here from its integer actions and then
        replayed exactly like a local solve; any refusal falls back to the
        local solve and is logged as ``recorded_rejected``.

    Examples
    --------
    Run the packet with every method solved locally::

        node = MIOPacketStudy("study", {"study": study})
        out = node.run(ctx, {"permit": permit, "bounded_inputs": bounded, "provenance": provenance})
    """

    _PARAMS = ("study", "recorded")
    #: The action-file format this node accepts (pinned by the worker's writer).
    RECORDED_FORMAT = "mio-method-actions-v1"
    outputs = ("results", "audit")

    @classmethod
    def validate_params(cls, params):
        """Refuse unknown params and a ``recorded`` that is not null or an absolute directory."""
        import os

        errors = super().validate_params(params)
        recorded = params.get("recorded")
        if recorded is not None and (not isinstance(recorded, str) or not os.path.isabs(recorded)):
            errors.append("recorded must be null or an absolute directory")
        return errors

    @staticmethod
    def scrub(text):
        """Replace every number in a refusal message with ``#`` so a logged event carries no value."""
        import re

        return re.sub(r"[-+]?\$?\d[\d,]*(\.\d+)?([eE][-+]?\d+)?", "#", text)

    def _recorded_actions(self, method, plan, bounded):
        """Load one worker action file, or None when the method has none; refuse any drift."""
        import hashlib
        import json
        from pathlib import Path
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal
        from .observations import MIOPacketInputs

        def refuse(message, check):
            return RecordedCheckRefusal(message, check, "file")

        path = Path(self.params["recorded"]) / (method["id"] + ".json")
        if not path.is_file():
            return None
        raw = path.read_bytes()
        sidecar = Path(str(path) + ".sha256")
        parts = sidecar.read_text().split() if sidecar.is_file() else []
        if not parts or parts[0] != hashlib.sha256(raw).hexdigest():
            raise refuse("recorded action file sidecar digest mismatch", "sidecar_digest")
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise refuse("recorded action file is not JSON: "+type(exc).__name__, "action_file_schema") from exc
        study = self.params["study"]
        required = {"format", "method", "attempt", "host", "bundle_manifest_sha256", "plan_sha256",
                    "study_sha256", "portable_inputs_sha256", "dependencies", "actions",
                    "result_sha256", "seconds", "timeouts"}
        if not isinstance(body, dict) or set(body)-{"unit"} != required:
            raise refuse("recorded action file schema differs", "action_file_schema")
        if body["format"] != self.RECORDED_FORMAT or body["method"] != method["id"]:
            raise refuse("recorded action file names another format or method", "action_file_identity")
        if body["plan_sha256"] != plan["sha256"]:
            raise refuse("recorded plan digest differs", "plan_digest")
        if body["study_sha256"] != MIOPacketInputs.portable_study_sha256(study):
            raise refuse("recorded study identity differs", "study_identity")
        if body["dependencies"] != study["dependencies"]:
            raise refuse("recorded dependency pins differ", "dependency_pins")
        if body["portable_inputs_sha256"] != MIOPacketInputs.portable_inputs_sha256(bounded):
            raise refuse("recorded bounded inputs differ", "bounded_inputs")
        origin = {"sha256": hashlib.sha256(raw).hexdigest(), "host": body["host"],
                  "attempt": body["attempt"], "bundle_manifest_sha256": body["bundle_manifest_sha256"]}
        return body["actions"], origin

    @staticmethod
    def validate_indexed_inputs(study, bounded, plan, artifact_root=None):
        """Validate bounded quote-index descriptors against the canonical plan.

        This checks descriptor metadata and path containment only. The quote
        index owner verifies the indexed artifact's content digest when it opens
        the index for actual reads. Invalid descriptors always raise ValueError.
        """
        try:
            return MIOPacketStudy._validate_indexed_inputs(study, bounded, plan, artifact_root)
        except (KeyError, TypeError, AttributeError, IndexError, OSError) as exc:
            raise ValueError("invalid indexed quote descriptor") from exc

    @staticmethod
    def validate_authenticated_intake(study, plan, permit, provenance, bounded_inputs,
                                      artifact_root):
        """Authenticate exact packet inputs before a policy adapter consumes them.

        Rebuild the current study contract (including source, code and dependency
        pins), verify the permit against the active registry claim, bind provenance
        to that claim, then apply the same split/index checks as the MIO runner.
        Blinded cache payloads verify after the active claim; quote-index owners
        also verify bytes when opened for reads.
        """
        from dskit.pipeline.base import value_hash
        from dskit.pipeline.study_protocol import ExposureRegistry, StudyContract

        plan = StudyContract.verify_plan(study, plan)
        registry = ExposureRegistry(study["registry"])
        claim = registry.verify(plan, permit)
        if (claim["inputs"] != value_hash(provenance)
                or provenance["inputs_sha256"] != value_hash(bounded_inputs)
                or provenance["plan_sha256"] != plan["sha256"]
                or provenance["source_pins_sha256"] != value_hash(plan["source_pins"])
                or provenance["read_bounds"] != plan["read_bounds"]):
            raise ValueError("unverified bounded intake")
        from .mio_contract import MIOStudyContract
        MIOStudyContract.verify_blinded_payloads(study, plan, permit)
        domain = study["domain"]
        if "corporate_actions" in domain["sources"] and (
                provenance.get("adjustments_sha256") != value_hash(bounded_inputs.get("adjustments"))
                or not bounded_inputs.get("adjustments")):
            raise ValueError("unverified split event intake")
        if "corporate_actions" not in domain["sources"] and (
                "adjustments" in bounded_inputs or "adjustments_sha256" in provenance):
            raise ValueError("unbound split event intake")
        if "edge_maps" in domain["sources"] and (
                provenance.get("method_inputs_sha256") != value_hash(bounded_inputs.get("method_inputs"))
                or not bounded_inputs.get("method_inputs")):
            raise ValueError("unverified calibration map intake")
        if "edge_maps" not in domain["sources"] and (
                "method_inputs" in bounded_inputs or "method_inputs_sha256" in provenance):
            raise ValueError("unbound calibration map intake")
        if "edge_maps" in domain["sources"]:
            CalibratedEdge.check_pins(bounded_inputs["method_inputs"]["edge_walk_summary"], domain,
                                      MIOStudyContract.packet(study))
        MIOPacketStudy.validate_indexed_inputs(
            study, bounded_inputs, plan, artifact_root)
        params = {**domain["params"], "selected_pairs": domain["pairs"],
                  "clocks": bounded_inputs["clocks"]}
        return registry, params

    @staticmethod
    def _validate_indexed_inputs(study, bounded, plan, artifact_root):
        from dskit.pipeline.base import value_hash
        import os

        d = study["domain"]
        symbols = d["params"]["symbols"]
        indexed = any(bounded["inputs"][symbol].get("chain_index") is not None for symbol in symbols)
        inline = any("chain" in bounded["inputs"][symbol] for symbol in symbols)
        if indexed and inline:
            raise ValueError("mixed inline and indexed quote inputs")
        for symbol in symbols:
            data = bounded["inputs"][symbol]
            entry = data.get("chain_index")
            if not isinstance(entry, dict) or set(entry) != {
                    "index", "symbol", "relative", "source_pin", "bounds",
                    "expiry_inventory_sha256", "forecast_expiries", "selected_rows", "basis_factors"}:
                raise ValueError("invalid indexed quote descriptor")
            if "chain" in data:
                raise ValueError("mixed inline and indexed quote inputs")
            source = d["sources"]["chain"]
            expiries = sorted({r["expiry"] for r in data["forecasts"]})
            descriptor = entry["index"]
            if not isinstance(descriptor, dict):
                raise ValueError("indexed quote descriptor disagrees with canonical plan")
            index_path = os.path.realpath(descriptor.get("path", ""))
            expected_root = (os.path.realpath(artifact_root) if artifact_root is not None
                             else os.path.dirname(index_path))
            try:
                contained = os.path.commonpath([expected_root, index_path]) == expected_root
            except (OSError, ValueError):
                contained = False
            if (entry["symbol"] != symbol or entry["relative"] != source["files"][symbol]
                    or entry["source_pin"] != source["pin"] or entry["bounds"] != {
                        "date": plan["read_bounds"]["chain"],
                        "expiration": {"end_before": plan["read_bounds"]["chain"]["end_before"]}}
                    or entry["forecast_expiries"] != expiries
                    or entry["expiry_inventory_sha256"] != value_hash(expiries)
                    or descriptor.get("rows") != entry["selected_rows"]
                    or not contained):
                raise ValueError("indexed quote descriptor disagrees with canonical plan")
        return None

    def validate_intake(self, ctx, inputs):
        """Authenticate a packet's bounded intake and return canonical run inputs."""
        import os

        plan = self.plan()
        permit, bounded, provenance = inputs["permit"], inputs["bounded_inputs"], inputs["provenance"]
        artifact_root = (os.path.realpath(os.path.join(ctx.run_dir, "artifacts", "mio-quotes"))
                         if ctx is not None and getattr(ctx, "run_dir", None) else None)
        registry, params = self.validate_authenticated_intake(
            self.params["study"], plan, permit, provenance, bounded, artifact_root)
        return plan, registry, permit, bounded, provenance, params

    def run(self, ctx, inputs):
        """Run one authenticated packet and independently replay its results."""
        import json
        from dskit.pipeline.libs.pyomo import RecordedCheckRefusal

        plan, registry, permit, bounded, provenance, params = self.validate_intake(ctx, inputs)
        d = self.params["study"]["domain"]
        # ADR-0307 Amendment 2: a run with a run directory shares the prepared weeks and LP screens, content-keyed,
        # between its live pass, its replay pass and later runs on this host (the quote-index cache's home).
        from .observations import MIOPacketInputs
        cache_root = (MIOPacketInputs.cache_base() if ctx is not None and getattr(ctx, "run_dir", None) else None)
        study = WeeklyOptionPortfolioStudy(params, bounded["inputs"], adjustments=bounded.get("adjustments"),
                                          method_inputs=bounded.get("method_inputs"),
                                          cache_root=cache_root, cache_log=self.log)
        results = []
        packet_id = permit.get("packet_id", permit.get("id"))
        def event(payload):
            self.log.info("MIO_EVENT %s", json.dumps(
                {"packet_id": packet_id, "phase": "provisional", "publication": "pending",
                 "provisional": True, **payload},
                separators=(",", ":"), sort_keys=True))
        recorded_from, rejections = {}, []
        for method in params["methods"]:
            require_remote = ("local_search" in method.get("kelly", {})
                              and method.get("hedge", {}).get("mode") == "replay"
                              and self.params.get("recorded") is not None)
            event({"type": "method_start", "method": method["id"]})
            try:
                progress = lambda mid, done, total, status: self.log.info(
                    "MIO method %s week %d/%d: %s", mid, done, total, status)
                def reject(exc):
                    # The structured fields (method, week, check, category, ratio) carry no value: the ratio is a
                    # miss over its tolerance. They go to the log and to the audit, which the coordinator reads.
                    fields = {"method": method["id"], **RecordedCheckRefusal.describe(exc)}
                    event({"type": "recorded_rejected", **fields,
                           "error": type(exc).__name__+": "+self.scrub(str(exc))})
                    rejections.append(fields)

                def replayed(result):
                    replay_study = WeeklyOptionPortfolioStudy(params, bounded["inputs"],
                                                             adjustments=bounded.get("adjustments"),
                                                             method_inputs=bounded.get("method_inputs"),
                                                             cache_root=cache_root, cache_log=self.log)
                    try:
                        replay = replay_study._method(method, None, recorded=result)
                        replay_study.close_quote_indexes(verify=True)
                        if cache_root is not None:
                            self.log.info("MIO method %s value caches: live %s, replay %s", method["id"],
                                          json.dumps(study.cache_counts(), sort_keys=True),
                                          json.dumps(replay_study.cache_counts(), sort_keys=True))
                    except (QuoteIndexIntegrityError, RecordedCheckRefusal):
                        raise
                    except ValueError as exc:  # the exact replay refused the file's result
                        raise RecordedCheckRefusal(str(exc), "decision_replay", "replay") from exc
                    finally:
                        if any(type(q).__name__ == "_SQLiteQuoteView" for q in replay_study._quotes.values()):
                            try:
                                replay_study.close_quote_indexes()
                            except Exception:
                                pass
                    if replay != result:
                        raise RecordedCheckRefusal("recorded decision replay mismatch", "decision_replay", "replay")

                result, origin = None, None
                if self.params.get("recorded") is not None:
                    try:
                        found = self._recorded_actions(method, plan, bounded)
                    except Exception as exc:  # any malformed worker file: this method is solved locally
                        found = None
                        reject(exc)
                    else:
                        if found is None:
                            event({"type": "recorded_absent", "method": method["id"]})
                    if found is not None:
                        try:
                            result = study._method(method, progress, derived=found[0], events=event)
                            replayed(result)
                            origin = found[1]
                        except QuoteIndexIntegrityError:
                            raise
                        except Exception as exc:  # a worker file never fails the packet: fall back to a local solve
                            reject(exc)
                            result = None
                if result is None:
                    if require_remote:
                        raise ValueError("paired local-search worker evidence was absent or rejected")
                    result = study._method(method, progress, events=event)
                    replayed(result)
                if origin is not None:
                    recorded_from[method["id"]] = origin
                event({"type": "replay_verified", "method": method["id"]})
                results.append({"id": method["id"], "status": "completed",
                                "result": result, "replay_parity": True})
            except Exception as exc:
                if isinstance(exc, QuoteIndexIntegrityError):
                    study.close_quote_indexes()
                    raise
                event({"type": "method_failed", "method": method["id"],
                       "error": type(exc).__name__+": "+self.scrub(str(exc))})
                results.append({"id": method["id"], "status": "failed",
                                "error": type(exc).__name__+": "+str(exc), "replay_parity": False})
        study._verify_quote_indexes()
        study.close_quote_indexes(verify=True)
        registry.verify(plan, permit)
        audit = {"method_ids": [m["id"] for m in params["methods"]],
                 "inputs_sha256": provenance["inputs_sha256"],
                 "calendar": study.calendar, "decision_dates": study.weeks,
                 "research_only": True, "american_assignment_unmodeled": True}
        if "corporate_actions" in d["sources"]:
            audit["adjustments_sha256"] = provenance["adjustments_sha256"]
        if "edge_maps" in d["sources"]:
            audit["method_inputs_sha256"] = provenance["method_inputs_sha256"]
        from .mio_contract import MIOStudyContract
        tail, capped = MIOStudyContract.settlement_tail(self.params["study"])
        if capped:
            audit["tail_capped_at"] = tail
        if self.params.get("recorded") is not None:
            audit["recorded_from"] = {k: recorded_from[k] for k in sorted(recorded_from)}
            if rejections:  # only a rejecting packet carries the key; the coordinator reads it (no economics)
                audit["recorded_rejections"] = rejections
        registry.bind(plan, permit, "execution",
                      {"results": results, "audit": audit, "provenance": provenance})
        return {"results": results, "audit": audit}


class MIOPacketDimensions(StudyNode):
    """Measure every saved MIO request with zero quantities and no optimizer."""

    outputs = ("results", "audit")

    def run(self, ctx, inputs):
        """Run authenticated cash-only request sizing for each configured method."""
        import time
        from index_options.mio_contract import (
            MIOStudyContract, dimensions_memory_cap_bytes, dimensions_peak_rss_bytes,
            OptionPolicyStudyContract)
        from index_options.rl_env import OptionStructuredEntryEnv

        plan, registry, permit, bounded, provenance, params = MIOPacketStudy(
            "intake", {"study": self.params["study"]}).validate_intake(ctx, inputs)
        if self.params["study"]["domain"].get("policy") is not None:
            raise ValueError("saved MIO dimensions require an ordinary MIO packet")
        memory_cap = dimensions_memory_cap_bytes()
        started, peak_before = time.monotonic(), dimensions_peak_rss_bytes()
        row_counts = OptionPolicyStudyContract.option_packet_input_counts(self.params["study"], bounded)
        rows, expected_dates = [], None
        cash_advances = measurement_calls = 0
        for method in params["methods"]:
            measured = OptionStructuredEntryEnv._measure_policy_method(
                params, bounded["inputs"], bounded.get("adjustments", []), method["id"])
            if expected_dates is None:
                expected_dates = measured["expected_dates"]
            elif measured["expected_dates"] != expected_dates:
                raise ValueError("MIO methods produced different decision calendars")
            rows.extend(measured["rows"])
            cash_advances += measured["cash_advances"]
            measurement_calls += measured["measurement_calls"]
            if measured["model_calls"] or measured["integer_optimizer_calls"]:
                raise ValueError("dimensions path invoked a model or integer optimizer")
        expected_dates = expected_dates or []
        expected_keys = [[None, method["id"], day]
                         for method in params["methods"] for day in expected_dates]
        actual_keys = [[row["cohort_id"], row["method_id"], row["decision_date"]]
                       for row in rows]
        if actual_keys != expected_keys:
            raise ValueError("dimensions traversal omitted or reordered an expected MIO week")
        for index, row in enumerate(rows):
            row["sequence_index"] = index
        counters = {"cash_advances": cash_advances, "measurement_calls": measurement_calls,
                    "model_calls": 0, "integer_optimizer_calls": 0}
        manifest, audit = MIOStudyContract.dimensions_manifest(
            "saved_mio_quarter", plan, provenance, rows, expected_keys, row_counts,
            time.monotonic()-started, max(peak_before, dimensions_peak_rss_bytes()),
            memory_cap, counters)
        results = [{"id": "option-request-dimensions", "status": "completed",
                    "dimensions": manifest}]
        MIOStudyContract().validate_dimensions_result(
            self.params["study"], results, audit, provenance)
        registry.verify(plan, permit)
        registry.bind(plan, permit, "execution", {
            "results": results, "audit": audit, "provenance": provenance})
        return {"results": results, "audit": audit}


class MIOPacketCompare(StudyNode):
    """Publish descriptive complete-cohort metrics; never select an unset winner."""

    outputs = ("report",)
    #: What a comparison row keeps of each kelly decision's ``kelly`` record (``book``: the exact sd, the charge, their
    #: ratio and the fraction the charge applies, ADR-0299).
    _KELLY_ROW_KEYS = ("status", "dropped", "candidates", "screen", "book", "solve", "uncertified")
    #: What a row keeps of the ADR-0302 records, only when the decision carries them (a method that declares
    #: ``kelly.search`` or ``kelly.warm_start``): every other row is exactly as before.
    _KELLY_DECLARED_ROW_KEYS = ("search", "warm_start")

    @classmethod
    def _kelly_row(cls, kelly):
        """What a comparison row keeps of one decision's ``kelly`` record (the ADR-0302 records only when present)."""
        return ({k: kelly.get(k) for k in cls._KELLY_ROW_KEYS}
                | {k: kelly[k] for k in cls._KELLY_DECLARED_ROW_KEYS if k in kelly})
    #: What a comparison row keeps of each sizer decision's ``sizer`` record (ADR-0300): how the week was sized and how
    #: far the counts moved from the stage-1 selection.
    _SIZER_ROW_KEYS = ("status", "reserve_ratio", "stake_ratio", "value", "exact", "wealth_min", "reserve",
                       "stage1_reserve", "cash_limit_applied", "exposure", "tilt", "alternates")

    @staticmethod
    def _kelly_dropped(decisions):
        """Return the names a kelly method dropped for a bad bar and the weeks of each (ADR-0299).

        A dollar method keeps such a name; a kelly method drops it for every
        week its window holds the bar, so the comparison must show it.
        """
        dropped = {}
        for decision in decisions:
            for name in decision.get("kelly", {}).get("dropped", []):
                dropped.setdefault(name, []).append(decision["date"])
        return {"names": dropped, "name_count": len(dropped),
                "name_weeks": sum(len(weeks) for weeks in dropped.values())}

    def run(self, ctx, inputs):
        from dskit.pipeline.base import value_hash
        from .mio_contract import MIOStudyContract

        plan, registry = self.plan(), self.registry()
        entries = inputs["results"]
        if (not entries or inputs["identities"] != [r["permit"] for r in entries]
                or len({r["permit"]["id"] for r in entries}) != len(entries)):
            raise ValueError("missing or duplicate comparison identities")
        reports = []
        metrics = ("pnl", "stress_pnl", "twr", "max_drawdown", "contributions",
                   "final_equity", "fees", "contracts", "unfilled")
        for entry in entries:
            claim = registry.verify(plan, entry["permit"], active=False)
            if entry["plan"] != plan or claim["result"] != value_hash(entry):
                raise ValueError("unbound comparison result")
            complete = MIOStudyContract().validate_result(
                self.params["study"], entry["results"], entry["audit"], entry["provenance"])
            rows = []
            for method in entry["results"]:
                row = {k: method[k] for k in ("id", "status", "replay_parity")}
                if method["status"] == "failed":
                    row["error"] = method["error"]
                else:
                    result = method["result"]
                    row.update({k: result[k] for k in metrics})
                    row["filled_books"] = len(result["trades"])
                    row["timeouts"] = sum(d["status"] == "timeout_skipped" for d in result["decisions"])
                    row["decisions"] = [{k: v for k, v in decision.items() if k in {
                        "date", "status", "candidate_books", "candidate_contracts", "eligible_by_pair",
                        "eligible_by_symbol", "fitted", "fallback", "refusals", "cdf_noise_repaired"}}
                        | ({"kelly": self._kelly_row(decision["kelly"])} if "kelly" in decision else {})
                        | ({"sizer": {k: decision["sizer"].get(k) for k in self._SIZER_ROW_KEYS}}
                           if "sizer" in decision else {}) for decision in result["decisions"]]
                    if any("kelly" in d for d in result["decisions"]):
                        row["kelly_dropped"] = self._kelly_dropped(result["decisions"])
                    row["net_pnl"] = result["pnl"]
                    row["skips"] = dict(Counter(d["status"] for d in result["decisions"]
                                               if d["status"] not in {"selected", "cash"}))
                    row["pair_coverage"] = {
                        p["id"]: {"candidate_books": sum(d.get("eligible_by_pair", {}).get(p["id"], 0)
                                                         for d in result["decisions"]),
                                  "filled_books": sum(t["pair_id"] == p["id"] for t in result["trades"])}
                        for p in self.params["study"]["domain"]["pairs"]}
                rows.append(row)
            deltas = [{"id": row["id"], "reference": rows[0]["id"],
                       **{k: row[k]-rows[0][k] for k in metrics}} for row in rows[1:]] if complete else []
            reports.append({"permit": entry["permit"], "complete": complete,
                            "methods": rows, "deltas_vs_first": deltas})
        return {"report": JsonArtifact({"plan_sha256": plan["sha256"], "packets": reports,
                "winner": None, "primary_metric": None, "account_pooling": "independent_resets",
                "pair_pnl": "unallocated; no joint-cost attribution or duplicated portfolio returns",
                "classification": "development" if any(r["permit"]["classification"] != "fresh" for r in entries)
                                  else "fresh_packet_descriptive"})}
