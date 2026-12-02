"""The option-structure ledger: open at NBBO sides, mark at the mid, close by a declared rule (ADR-0265).

:class:`OptionStructureLedger` (role ``transform``, by import path, ``NODE_KINDS`` empty) turns a
stream of chain rows and a stream of structure orders into a per-trade record and a daily mark
series, deterministically and with every refusal counted. A structure is a *leg set*
(``(right, signed quantity)`` pairs, declared by the document's ``structures`` map) with one strike
per leg and one expiration; the leg algebra is :mod:`dskit.pipeline.option_structures`.

The rules, fixed by the node and not by the data:

* **Open** at the NBBO of the open date: a bought leg fills at the ask, a sold leg at the bid
  (``fill: "mid"`` is a sensitivity switch, never the default). The order is REFUSED, and counted
  under one reason, when the symbol has no rows that day, a leg has no row, a quote is not finite,
  negative, crossed or locked, a sold leg has no bid or a bought leg no ask.
* **Mark** each later date of the chain's calendar at the NBBO mid (``close`` is never a mark). A
  trade that cannot be marked on a day (no rows, a leg missing, an unusable quote) carries the last
  mark forward and the row says so (``carried`` and ``carry_reason``).
* **Close** by the ledger's ``close_rule``. ``expiry``: settle intrinsic on the expiration date
  from the chain's underlying column. ``exit``: the order names a later date and the legs are
  closed at the NBBO that day (sell what was bought at the bid, buy back what was sold at the ask),
  under the open's side rules for the closing side: a short with no ask is never a free buy-back, and
  a long with no bid refuses the exit (``exit_zero_bid_long``) unless ``exit_zero_bid: "allow"``
  closes it for nothing and counts it. An exit that cannot be
  quoted is counted and the trade runs on to its expiration. A trade whose expiry has no underlying
  is ``unsettled``; one the data ends before is ``open_at_end``. Neither has a realized P&L.
* **Delta hedge** (optional ``hedge``): Black-76 deltas from each leg's own mid-implied vol
  (:func:`~dskit.pipeline.option_pricing.black76_implied_vol`, forward ``S exp(rate T)``), the
  hedge held in the underlying column's price and rebalanced by a declared rule (``band_delta``, ADR-0339:
  trade to target only when the hedge is off by more than ``band`` delta per contract). Its P&L is ``shares
  held * (raw price change + ex-date cash dividend)``; its costs are ``StaticDeltaHedge.carry_costs``: each
  trade pays the fee and the half-spread (``half_spread_bps``, default 0) at that day's underlying, and a
  short hedge pays borrow (``borrow_rate``, default 0) per calendar day held at the prior close. The zero
  defaults leave the per-share fee alone, as before ADR-0339.
* **Fixed forward hedge** (``hedge: {"rebalance": "fixed", "instrument": "forward", ...}``, ADR-0312
  Amendment 1): ONE cash-settled forward of ``hedge_units`` HELD shares (the order's own column, signed:
  negative is sold; the study sizes it from the forward delta, so study and ledger cannot disagree;
  ``round_units`` truncates toward zero) struck at the parity forward ``F_fill`` of the open date, held to
  the close with no rebalance. The ledger computes no forward and no delta: the child supplies ``F_t`` per
  (order, day) through the ``hedge_forwards`` input; a missing row refuses the order at open (``hedge_forward_missing``),
  refuses an exit (``exit_refused:hedge_forward_missing``) and, on a mark day, carries the last forward (flagged, counted).
  P&L is ``U * (F_t - F_fill)`` marked at the day's forward (the open day marks zero), ``U * (S_settle -
  F_fill)`` at the expiry and ``U * (F_exit - F_fill)`` when an ``exit`` close unwinds it; no cash at
  entry and no dividend (the carry is inside the forward). Costs are ``StaticDeltaHedge.carry_costs``
  (fee at entry and unwind, half-spread on both prices, forward borrow 0): the entry half is on the open
  row, the rest at the close. Marks that used a carried (fallback) forward are counted.

:class:`HedgePolicyComparison` (ADR-0339) runs one book through this ledger once per declared hedge block on the
same chain and orders, and compares the arms trade by trade.

The calendar is the union of dates the chain shows for the ordered symbols. When rows of one symbol and day
disagree on the underlying, the first in input order is used and the disagreement is counted. The chain is read once
and only the contracts and dates the orders need are kept. Settlement is European and cash-like: no
early exercise or delivery model (the child's American charge is not applied here).
Optional ``dividends`` inputs are observed ex-date cash amounts per raw share;
they affect held stock hedges only, never option quotes or opening eligibility.
The chain's ``underlying`` must be an unadjusted raw price when dividends are supplied.

Import cost: stdlib and dskit only.
"""

import bisect
import math
import statistics
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from dskit.pipeline.dividends import EVENT_FIELDS, DividendEvent, DividendSchedule, canonical_date
from dskit.pipeline.document import is_node_ref
from dskit.pipeline.node import ConfigError, Node, check_int_param, reject_unknown_params
from dskit.pipeline.option_exposure import DAYS_PER_YEAR, StaticDeltaHedge
from dskit.pipeline.option_pricing import RIGHTS, black76_delta, black76_implied_vol
from dskit.pipeline.option_structures import (
    classify_option_strategy,
    leg_intrinsic,
    quote_defect,
    quote_defects,
    structure_credit,
    structure_max_loss,
    structure_payoff,
)
from dskit.pipeline.records import number_ok, price_ok
from dskit.pipeline.stats import lower_tail_mean

__all__ = ["CHAIN_FIELDS", "EXIT_ZERO_BID", "FILLS", "HEDGE_FORWARD_FIELDS", "HEDGE_UNITS_FIELD",
           "DailyStockHedge", "INSTRUMENTS", "NODE_KINDS", "ORDER_FIELDS", "REBALANCES", "OptionStructureLedger", "FundedOptionAccount", "StandardSplitAdjustment",
           "HedgePolicyComparison"]

NODE_KINDS = ()

#: The chain columns a document names, in the order the intake reads them.
CHAIN_FIELDS = ("symbol", "date", "expiration", "strike", "right", "bid", "ask", "underlying")
#: The order columns: the exit date is required exactly when ``close_rule`` is ``exit``.
ORDER_FIELDS = ("date", "symbol", "expiration", "strikes", "structure", "exit")
#: The fill models: the NBBO sides (default) or the mid.
FILLS = ("nbbo", "mid")
#: The hedge rebalance rules.
REBALANCES = ("daily", "every_n", "threshold", "fixed", "band_delta")
#: ADR-0316 Amendment 3: how a forward hedge is marked on a day its option legs carry their last mark (no usable
#: quote). ``independent`` (the default, every ledger before the amendment) marks the forward at the day's supplied
#: level, so one row mixes yesterday's options with today's forward; ``with_legs`` carries the forward too (its
#: last level, the row flagged ``mark_forward_carried``, counted ``hedge_held_with_legs``), so the book is marked
#: as of one day. Settlement and exits are unchanged.
MARK_CARRIES = ("independent", "with_legs")
#: The hedge instruments: the underlying stock (default) or a cash-settled forward (``fixed`` only).
INSTRUMENTS = ("stock", "forward")
#: The order column a forward hedge adds: the book's HELD shares (negative = sold).
HEDGE_UNITS_FIELD = "hedge_units"
#: The columns of the ``hedge_forwards`` input: the order's index, the day, the parity forward, and
#: whether the child fell back to the carry-ratio forward that day.
HEDGE_FORWARD_FIELDS = ("order", "date", "forward", "carried")
#: What an exit does with a long leg that has no bid: refuse (default) or close it at nothing.
EXIT_ZERO_BID = ("refuse", "allow")
_CLOSE_RULES = ("expiry", "exit")
#: ADR-0336: DailyStockHedge books a dividend on its ex-date session and no decision of the
#: hedge reads it earlier, so its rows (which carry no declaration date; a pay date of None is
#: one not announced) are placed known on the ex-date itself and flagged ``declaration_assumed``
#: by the one schedule owner (owner answers of 2026-12-01).
_HEDGE_DIVIDEND_POLICY = {"assume_known_sessions_before_ex": 0}
_RIGHT_NAMES = {"put": "put", "p": "put", "call": "call", "c": "call"}


@dataclass(frozen=True)
class StandardSplitAdjustment:
    """One same-root integer split of standard option contracts."""

    symbol: str
    root_before: str
    root_after: str
    deliverable_shares: int
    published: date
    effective: date
    ratio: int
    strike_divisor: int
    multiplier: int
    basis_before: float
    basis_after: float

    _FIELDS = frozenset({"symbol", "root_before", "root_after", "deliverable_shares",
                         "published", "effective", "ratio", "strike_divisor", "multiplier",
                         "basis_before", "basis_after"})

    @classmethod
    def parse(cls, rows, multiplier):
        """Validate exact event rows and return one event per symbol."""
        if rows is None:
            return {}
        if not isinstance(rows, (list, tuple)):
            raise ValueError("adjustments must be event rows")
        events = {}
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != cls._FIELDS:
                raise ValueError("invalid standard split event schema")
            published, effective = _day(row["published"]), _day(row["effective"])
            ratio, divisor = row["ratio"], row["strike_divisor"]
            before, after = row["basis_before"], row["basis_after"]
            if (not isinstance(row["symbol"], str) or not row["symbol"]
                    or row["root_before"] != row["symbol"]
                    or row["root_after"] != row["symbol"]
                    or type(row["deliverable_shares"]) is not int
                    or row["deliverable_shares"] != 100
                    or type(row["published"]) is not str or type(row["effective"]) is not str
                    or published is None or effective is None
                    or published.isoformat() != row["published"]
                    or effective.isoformat() != row["effective"]
                    or published > effective
                    or type(ratio) is not int or ratio <= 1
                    or type(divisor) is not int or divisor != ratio
                    or type(row["multiplier"]) is not int or row["multiplier"] != multiplier
                    or not number_ok(before) or before <= 0
                    or not number_ok(after) or after <= 0
                    or not math.isclose(float(after), float(before)*ratio, rel_tol=1e-9)
                    or row["symbol"] in events):
                raise ValueError("unsupported or duplicate standard split event")
            events[row["symbol"]] = cls(row["symbol"], row["root_before"],
                                         row["root_after"], row["deliverable_shares"],
                                         published, effective, ratio, divisor, multiplier,
                                         float(before), float(after))
        return events

    def applies(self, opened, expiration):
        """Whether an already open position crosses the event's effective date."""
        return opened < self.effective <= expiration

    def convert(self, legs, strikes):
        """Return post-split signed legs and strikes without changing dollar value."""
        converted = tuple((right, sign*self.ratio) for right, sign in legs)
        levels = tuple(float(strike)/self.strike_divisor for strike in strikes)
        if not all(price_ok(level) for level in levels):
            raise ValueError("invalid converted strike")
        original = {(right, float(strike)) for (right, _sign), strike in zip(legs, strikes, strict=True)}
        mapped = {(right, level) for (right, _sign), level in zip(converted, levels, strict=True)}
        if len(original) != len(mapped):
            raise ValueError("split maps distinct contracts to one quote")
        return converted, levels

    def record(self):
        """Return the JSON-safe event identity carried in an adjusted trade."""
        return {"symbol": self.symbol, "root_before": self.root_before,
                "root_after": self.root_after, "deliverable_shares": self.deliverable_shares,
                "published": self.published.isoformat(),
                "effective": self.effective.isoformat(), "ratio": self.ratio,
                "strike_divisor": self.strike_divisor, "multiplier": self.multiplier,
                "basis_before": self.basis_before, "basis_after": self.basis_after}


def _iso_date(value, where):
    """Return a canonical ISO date string as a date, or refuse in ``where``'s words."""
    result = canonical_date(value)
    if result is None:
        raise ValueError(f"{where}: invalid date")
    return result


def _settlement_calendar(settlement, sessions, excluded, where):
    """Validate a strictly increasing settlement calendar extending ``sessions`` and its excluded dates."""
    if not isinstance(settlement, list) or settlement[:len(sessions)] != sessions:
        raise ValueError(f"{where}: invalid settlement calendar prefix")
    settlement_dates = [_iso_date(day, where) for day in settlement]
    if any(a >= b for a, b in zip(settlement_dates, settlement_dates[1:])):
        raise ValueError(f"{where}: invalid settlement calendar order")
    if not isinstance(excluded, list):
        raise ValueError(f"{where}: invalid non-settlement dates")
    for day in excluded:
        _iso_date(day, where)
    if len(set(excluded)) != len(excluded) or not set(excluded) <= set(settlement):
        raise ValueError(f"{where}: invalid non-settlement dates")
    return settlement, set(excluded)


def _settlement_due(calendar, index, lag, excluded, where):
    """Return the ``lag``-th calendar date after ``calendar[index]`` not in ``excluded``, or refuse."""
    if type(lag) is int and lag >= 1:   # walk only as far as the due date; a short tail refuses below
        left = lag
        for later in range(index+1, len(calendar)):
            if calendar[later] not in excluded:
                left -= 1
                if not left:
                    return calendar[later]
    eligible = [day for day in calendar[index+1:] if day not in excluded]
    if len(eligible) < lag:
        raise ValueError(f"{where}: incomplete settlement tail")
    return eligible[lag-1]


def _day(value):
    """Return a ``datetime.date`` for a date or an ISO ``YYYY-MM-DD`` string, else ``None``."""
    if type(value) is date:
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _day_memo(memo, value):
    """:func:`_day` through ``memo``, a ``[cell, answer]`` pair holding only the latest exact-``str`` cell.

    A ``str`` is immutable, so a repeat of the held cell has the answer it had
    (``None`` included); any other type takes :func:`_day` every time. One cell
    at most: O(1) memory however many distinct cells the pass reads, and a run
    of one date (a sorted chain's day or expiration) parses once.
    """
    if type(value) is not str:
        return _day(value)
    if value != memo[0]:
        memo[0], memo[1] = value, _day(value)
    return memo[1]


def _number(value):
    """Return ``float(value)`` for a finite non-bool number, else ``None``."""
    if type(value) is float:
        return value if math.isfinite(value) else None
    return float(value) if number_ok(value) else None


@dataclass(frozen=True)
class _Order:
    """One validated order: what to open, where it ends."""

    index: int
    symbol: str
    opened: date
    expiration: date
    exit: object
    structure: str
    legs: tuple
    strikes: tuple
    hedge_units: object = None


def _is_forward(hedge):
    """Whether a hedge block (or ``None``) is the fixed forward hedge."""
    return isinstance(hedge, dict) and hedge.get("instrument") == "forward"


class _Chain:
    """The slice of the chain the orders need: quotes, underlying prices and the calendar."""

    def __init__(self):
        self.quotes = {}
        self.under = {}
        self.dividends = {}
        self.seen = set()
        self.days = set()
        self.sorted_days = []
        self.dropped = Counter()
        self.conflicts = 0
        self.rows_in = 0
        self.rows_used = 0

    def finish(self):
        """Freeze the calendar once the stream is read."""
        self.sorted_days = sorted(self.days)

    def window(self, after, until):
        """Return the calendar dates ``d`` with ``after < d <= until``, ascending."""
        lo = bisect.bisect_right(self.sorted_days, after)
        hi = bisect.bisect_right(self.sorted_days, until)
        return self.sorted_days[lo:hi]

    def covers(self, day):
        """Whether the calendar reaches ``day`` (some date on or after it was seen)."""
        return bool(self.sorted_days) and self.sorted_days[-1] >= day

    def underlying(self, symbol, day):
        """Return the underlying price of ``symbol`` on ``day``, or ``None``."""
        return self.under.get((symbol, day))

    def has_rows(self, symbol, day):
        """Whether the chain has any row for ``symbol`` on ``day``."""
        return (symbol, day) in self.seen

    def quote(self, symbol, day, key):
        """Return the raw ``(bid, ask)`` of a contract on ``day``, or ``None`` when it has no row."""
        return self.quotes.get((symbol, day, key))


class _Hedge:
    """The delta hedge of one trade: shares held, their P&L and fees, and the rebalance rule."""

    #: Whether its trades are rebalances (counted, and skipped when the legs cannot be quoted).
    rebalances = True

    def __init__(self, spec, year_days, multiplier, contracts, dividends=()):
        self.spec = spec
        self.rate = float(spec.get("rate", 0.0))
        self.fee = float(spec.get("fee_per_share", 0.0))
        self.cost = StaticDeltaHedge({"hedge_fee_per_share": self.fee,
                                      "hedge_half_spread_bps": float(spec.get("half_spread_bps", 0.0)),
                                      "hedge_borrow_rate": float(spec.get("borrow_rate", 0.0))})
        self.year_days = year_days
        self.scale = multiplier * contracts
        self.shares = 0.0
        self.last_under = None
        self.pnl = 0.0
        self.dividend_pnl = 0.0
        self.fees = 0.0
        self.closeout = 0.0
        self.steps = 0
        self.dividend_days = tuple(day for day, _amount in dividends)
        self.dividend_amounts = tuple(amount for _day, amount in dividends)
        self.last_day = None

    def accrue(self, day, under):
        """Book raw stock movement and ex-date cash on shares held before ``day``.

        Opening-day events are excluded: the hedge opens after that day's close.
        The dividend interval is advanced even if today's underlying is missing.
        """
        if self.last_day is not None:
            if self.last_under is not None:
                self.fees += self.cost.carry_costs(self.shares, self.last_under, self.last_under,
                                                   (day - self.last_day).days)["borrow"]
            lo = bisect.bisect_right(self.dividend_days, self.last_day)
            hi = bisect.bisect_right(self.dividend_days, day)
            cash = self.shares * math.fsum(self.dividend_amounts[lo:hi])
            self.dividend_pnl += cash
            self.pnl += cash
        self.last_day = day
        if under is not None:
            if self.last_under is not None:
                self.pnl += self.shares * (under - self.last_under)
            self.last_under = under

    def due(self, target):
        """Whether the rule rebalances today toward ``target`` shares."""
        rule = self.spec["rebalance"]
        if rule == "daily":
            return True
        if rule == "every_n":
            return self.steps % int(self.spec["every_n"]) == 0
        if rule == "band_delta":
            return abs(target - self.shares) / self.scale > self.spec["band"]
        return abs(target - self.shares) > self.spec["threshold"]

    def _trade(self, change):
        """Return one trade's cost at the last underlying: half of ``carry_costs``' round trip."""
        if change == 0:
            return 0.0
        return self.cost.one_way_trade_cost(change, self.last_under)

    def rebalance(self, target):
        """Trade to ``target`` shares, paying the fee and half-spread on the change."""
        self.fees += self._trade(target - self.shares)
        self.shares = target

    def flatten(self):
        """Close the hedge at the last underlying, paying the fee and half-spread (kept as ``closeout``)."""
        self.closeout = self._trade(self.shares)
        self.fees += self.closeout
        self.shares = 0.0

    def priced(self, day):
        """Whether the hedge can open on ``day`` (the stock hedge needs nothing supplied)."""
        return True

    def row_fields(self):
        """Extra fields of a mark row (none for the stock hedge)."""
        return {}

    def record_fields(self):
        """Extra fields of the trade record (none for the stock hedge)."""
        return {}

    def delta(self, legs, strikes, expiration, day, under, mids):
        """``(target shares, None)`` from the legs' mid-implied deltas, else ``(None, reason)``."""
        years = (expiration - day).days / self.year_days
        if years <= 0:
            return None, "no_time_to_expiry"
        if not price_ok(under):
            return None, "no_underlying"
        forward = under * math.exp(self.rate * years)
        total = 0.0
        for (right, sign), strike, mid in zip(legs, strikes, mids, strict=True):
            vol = black76_implied_vol(right, mid, forward, strike, years, self.rate)
            if vol is None:
                return None, "no_implied_vol"
            spot_delta = black76_delta(right, forward, strike, vol, years, self.rate) * math.exp(
                self.rate * years)
            total += sign * spot_delta
        return -total * self.scale, None


class _FixedForwardHedge(_Hedge):
    """ADR-0312 Amendment 1: one cash-settled forward of supplied held shares, never rebalanced.

    Hooks over :class:`_Hedge`: the units are the order's (truncated toward zero on ``round_units``), the
    reference is the open date's supplied forward, every mark is ``units * (F_t - reference)`` at the
    day's supplied forward (the settle row at the underlying), the costs are the imported
    ``StaticDeltaHedge.carry_costs`` (borrow rate 0), and no dividend cash is booked.
    """

    rebalances = False

    def __init__(self, spec, year_days, multiplier, contracts, order, forwards):
        super().__init__(spec, year_days, multiplier, contracts)
        units = order.hedge_units
        self.units = float(math.trunc(units)) if spec.get("round_units", False) else float(units)
        self.order, self.forwards = order, forwards
        self.days = (order.expiration - order.opened).days
        self.reference = self.forwards[order.opened][0] if order.opened in forwards else None
        self.level = self.reference
        self.entered = False
        self.missing = 0
        self.carried = 0
        self.row_carried = False
        self.with_legs = spec.get("mark_carry", "independent") == "with_legs"
        self.held_with_legs = 0

    def hold(self, day):
        """ADR-0316 Amendment 3 (``mark_carry: with_legs``): the option legs carry their mark, so the forward does too."""
        self.last_day = day
        self.row_carried = True
        self.carried += 1
        self.held_with_legs += 1

    def priced(self, day):
        """Whether the child supplied a forward for ``day``."""
        return day in self.forwards

    def _level(self, day, under):
        """``(level, carried)`` the forward is worth on ``day``: the underlying at expiry, else the supplied forward."""
        if day == self.order.expiration:
            return under, False
        if day not in self.forwards:
            # A later day without a supplied row carries the last forward, flagged and counted under the stable
            # code (the open day and the exit day are refused instead); never the spot.
            self.missing += 1
            return self.level, True
        return self.forwards[day]

    def accrue(self, day, under):
        """Mark the forward at the day's forward against its reference; no stock path, no dividend cash."""
        self.last_day = day
        level, carried = self._level(day, under)
        self.row_carried = carried
        self.carried += carried
        if level is not None:
            self.level = level
            self.pnl = self.shares * (level - self.reference)

    def delta(self, legs, strikes, expiration, day, under, mids):
        """Return the one entry target (the order's units), else the units already held."""
        return (self.shares if self.entered else self.units), None

    def due(self, target):
        """Trade only at the entry."""
        return not self.entered

    def rebalance(self, target):
        """Enter: hold the units; the entry half of the costs is paid here."""
        self.entered = True
        self.shares = target
        self.fees = self._costs(self.reference) / 2.0

    def _costs(self, p_settle):
        """Return the life's trade costs if closed at ``p_settle``, by the imported ``carry_costs`` rule."""
        return self.cost.carry_costs(self.units, self.reference, p_settle, self.days)["trade_costs"]

    def flatten(self):
        """Cash-settle at the last level: the closing half of the costs, no units left."""
        self.fees = self._costs(self.level)
        self.shares = 0.0

    def row_fields(self):
        """Return the reference and whether this row's forward was a fallback."""
        return {"hedge_reference": self.reference, "mark_forward_carried": self.row_carried}

    def record_fields(self):
        """Return the reference and the count of marks that used a fallback forward."""
        out = {"hedge_reference": self.reference, "mark_forward_carried": self.carried,
               "hedge_forward_missing": self.missing}
        if self.with_legs:
            out["hedge_held_with_legs"] = self.held_with_legs
        return out


class _Trade:
    """One order's life: open, mark, hedge, close. ``run`` returns its record and its mark rows."""

    def __init__(self, ledger, chain, order, tally, adjustment=None, forwards=None):
        self.p = ledger.params
        self.chain = chain
        self.order = order
        self.tally = tally
        self.mult = self.p["multiplier"]
        self.n = int(self.p.get("contracts", 1))
        self.legs = order.legs
        self.strikes = order.strikes
        self.units = sum(abs(sign) for _right, sign in order.legs)
        self.keys = tuple((order.expiration, k, right)
                          for (right, _sign), k in zip(self.legs, self.strikes, strict=True))
        self.adjustment = adjustment if adjustment and adjustment.applies(order.opened, order.expiration) else None
        self.applied_adjustments = []
        self.hedge = self._hedge(chain, forwards)
        self.marks = []
        self.premium = 0.0
        self.open_mid = 0.0
        self.close_mid = None
        self.open_fees = 0.0
        self.last_value = 0.0
        self.carried_days = 0

    def _hedge(self, chain, forwards):
        """Build this trade's hedge from the declared block, or ``None``."""
        spec = self.p.get("hedge")
        if not spec:
            return None
        year_days = int(self.p.get("year_days", 365))
        if _is_forward(spec):
            return _FixedForwardHedge(spec, year_days, self.mult, self.n, self.order, forwards or {})
        return _Hedge(spec, year_days, self.mult, self.n, chain.dividends.get(self.order.symbol, ()))

    def _apply_adjustment(self, day):
        """Convert a held position on its effective session, requiring live new quotes."""
        event = self.adjustment
        if event is None or self.applied_adjustments or day < event.effective:
            return
        if day != event.effective:
            raise ValueError("missing effective split session")
        legs, strikes = event.convert(self.legs, self.strikes)
        keys = tuple((self.order.expiration, k, right)
                     for (right, _sign), k in zip(legs, strikes, strict=True))
        if not self.chain.has_rows(self.order.symbol, day):
            raise ValueError("missing effective split quotes")
        for key in keys:
            quote = self.chain.quote(self.order.symbol, day, key)
            if quote is None or quote_defect(*quote, None, locked_ok=True):
                raise ValueError("missing or unusable converted split quote")
        self.legs, self.strikes, self.keys = legs, strikes, keys
        self.applied_adjustments.append(event.record())

    # -- quotes ------------------------------------------------------------------------

    def _quotes(self, day):
        """``(quotes, None)`` for every leg on ``day``, else ``(None, reason)``."""
        symbol = self.order.symbol
        if not self.chain.has_rows(symbol, day):
            return None, "no_rows"
        quotes = [self.chain.quote(symbol, day, key) for key in self.keys]
        if any(q is None for q in quotes):
            return None, "leg_not_quoted"
        return quotes, None

    def _usable(self, day):
        """``(quotes, None)`` when every leg quotes usably (locked allowed), else ``(None, reason)``."""
        quotes, reason = self._quotes(day)
        if quotes is None:
            return None, reason
        for bid, ask in quotes:
            defect = quote_defect(bid, ask, None, locked_ok=True)
            if defect:
                return None, f"quote_{defect}"
        return quotes, None

    def _exit_quotes(self, day):
        """Return ``(quotes, None)`` when every leg can be CLOSED on ``day``, else ``(None, reason)``.

        A closing trade has the sides of the opposite trade: a short is bought back at the ask and
        a long is sold at the bid, so a short with no ask is no market (never a free buy-back). A long
        with no bid closes for nothing only under ``exit_zero_bid: "allow"``, and is counted.
        """
        quotes, reason = self._quotes(day)
        if quotes is None:
            return None, reason
        zero_bids = 0
        for (_right, sign), (bid, ask) in zip(self.legs, quotes, strict=True):
            for defect in quote_defects(bid, ask, "sell" if sign > 0 else "buy", locked_ok=True):
                if defect == "sold_leg_no_bid" and self.p.get("exit_zero_bid", "refuse") == "allow":
                    zero_bids += 1
                else:
                    return None, ("exit_zero_bid_long" if defect == "sold_leg_no_bid"
                                  else f"quote_{defect}")
        self.tally["exit_zero_bid_long"] += zero_bids
        return quotes, None

    def _fill_quotes(self, quotes):
        """Return the (bid, ask) pairs the fill model prices from: the NBBO as is, or the mid twice."""
        if self.p.get("fill", "nbbo") == "mid":
            return self._mid_quotes(quotes)
        return quotes

    @staticmethod
    def _mid_quotes(quotes):
        """Return each leg's mid as a (bid, ask) pair, the prices a fill at the mid would take."""
        return [((bid + ask) / 2.0,) * 2 for bid, ask in quotes]

    def _mid_value(self, quotes):
        """Cash per share if the legs were closed at the mid: ``sum(sign * mid)``."""
        return sum(sign * (bid + ask) / 2.0
                   for (_right, sign), (bid, ask) in zip(self.legs, quotes, strict=True))

    # -- the lifecycle -------------------------------------------------------------------

    def _open(self):
        """Fill the order at the open date, or return the one reason it is refused."""
        o = self.order
        quotes, reason = self._quotes(o.opened)
        if quotes is None:
            return "no_rows_on_open_date" if reason == "no_rows" else reason
        for (_right, sign), (bid, ask) in zip(self.legs, quotes, strict=True):
            defect = quote_defect(bid, ask, "sell" if sign < 0 else "buy")
            if defect:
                return defect
        if self.hedge and not self.hedge.priced(o.opened):
            return "hedge_forward_missing"
        credit, _widths = structure_credit(self.legs, o.strikes, self._fill_quotes(quotes))
        self.premium = self.mult * self.n * credit
        self.open_mid = self.mult * self.n * structure_credit(self.legs, o.strikes, self._mid_quotes(quotes))[0]
        self.open_fees = self._fees(self.p.get("fee_per_contract", 0.0), self.units)
        self.last_value = self.mult * self.n * self._mid_value(quotes)
        if self.hedge:
            under = self.chain.underlying(o.symbol, o.opened)
            self.hedge.accrue(o.opened, under)
            self._rebalance(o.opened, under, quotes)
        self._row(o.opened, "open", self.last_value, 0.0, False, None)
        return None

    def _fees(self, per_contract, units):
        """Return the fees for ``units`` option units (summed absolute leg quantities) of ``n`` contracts."""
        return float(per_contract) * self.n * units

    def _rebalance(self, day, under, quotes):
        """Rebalance the hedge toward its mid-implied target; count why it could not."""
        hedge = self.hedge
        mids = None if quotes is None else [(bid + ask) / 2.0 for bid, ask in quotes]
        target, reason = (None, "no_leg_quote") if mids is None else hedge.delta(
            self.legs, self.strikes, self.order.expiration, day, under, mids)
        if target is not None and hedge.due(target):
            hedge.rebalance(target)
            self.tally["hedge_rebalances"] += hedge.rebalances
        elif target is None and hedge.rebalances:
            self.tally[f"hedge_skipped:{reason}"] += 1
        hedge.steps += 1

    def _row(self, day, phase, value, fees_to_date, carried, reason):
        """Append one mark row; ``value`` is the signed cash of closing the legs now."""
        symbol, hedge = self.order.symbol, self.hedge
        hedge_pnl = hedge.pnl if hedge else 0.0
        hedge_fees = hedge.fees if hedge else 0.0
        option_pnl = self.premium + value - self.open_fees - fees_to_date
        self.marks.append({
            "order_index": self.order.index, "symbol": symbol, "date": day.isoformat(),
            "phase": phase, "mark_value_usd": value, "option_pnl_usd": option_pnl,
            "hedge_shares": hedge.shares if hedge else 0.0, "hedge_pnl_usd": hedge_pnl,
            "hedge_dividend_usd": hedge.dividend_pnl if hedge else 0.0,
            "pnl_usd": option_pnl + hedge_pnl - hedge_fees,
            "underlying": self.chain.underlying(symbol, day),
            "carried": carried, "carry_reason": reason})
        if hedge:
            self.marks[-1].update(hedge.row_fields())
        if self.adjustment is not None:
            self.marks[-1]["position_strikes"] = list(self.strikes)
            self.marks[-1]["position_legs"] = [[right, sign*self.n] for right, sign in self.legs]

    def _mark_day(self, day):
        """Mark a non-closing day at the mid, carrying the last mark when it cannot."""
        quotes, reason = self._usable(day)
        under = self.chain.underlying(self.order.symbol, day)
        if self.hedge and quotes is None and getattr(self.hedge, "with_legs", False):
            self.hedge.hold(day)
        elif self.hedge:
            self.hedge.accrue(day, under)
        if quotes is None:
            self.carried_days += 1
            self.tally[f"marks_carried:{reason}"] += 1
            if self.hedge and self.hedge.rebalances:
                self.tally["hedge_skipped:no_leg_quote"] += 1
                self.hedge.steps += 1
            self._row(day, "mark", self.last_value, 0.0, True, reason)
            return
        self.last_value = self.mult * self.n * self._mid_value(quotes)
        if self.hedge:
            self._rebalance(day, under, quotes)
        self._row(day, "mark", self.last_value, 0.0, False, None)

    def _try_exit(self, day):
        """Close at the NBBO on ``day``: ``(cash, fees)`` or ``None`` after counting why not.

        A forward hedge unwinds at the exit day's supplied forward: a day without a ``hedge_forwards`` row
        refuses the exit (``exit_refused:hedge_forward_missing``) and the trade runs on to its expiration.
        """
        if self.hedge and not self.hedge.priced(day):
            self.tally["exit_refused:hedge_forward_missing"] += 1
            return None
        quotes, reason = self._exit_quotes(day)
        if quotes is None:
            self.tally[f"exit_refused:{reason}"] += 1
            return None
        reversed_legs = tuple((right, -sign) for right, sign in self.legs)
        credit, _widths = structure_credit(reversed_legs, self.order.strikes, self._fill_quotes(quotes))
        self.close_mid = self.mult * self.n * structure_credit(
            reversed_legs, self.order.strikes, self._mid_quotes(quotes))[0]
        return (self.mult * self.n * credit,
                self._fees(self.p.get("fee_per_contract", 0.0), self.units))

    def _exit_date_missing(self):
        """Count an exit date the chain never shows; the trade runs on to its expiration."""
        self.tally["exit_refused:exit_date_not_in_chain"] += 1

    def _settle(self, level):
        """Settlement cash and fees at the expiration level."""
        cash = self.mult * self.n * structure_payoff(self.legs, level, self.strikes)
        self.close_mid = cash
        itm = sum(abs(sign) for (right, sign), k in zip(self.legs, self.strikes, strict=True)
                  if leg_intrinsic(right, k, level) > 0)
        return cash, self._fees(self.p.get("settle_fee_per_contract", 0.0), itm)

    def _close(self, day, phase, cash, fees):
        """Book the closing row, flatten the hedge and return the realized record parts."""
        under = self.chain.underlying(self.order.symbol, day)
        if self.hedge:
            self.hedge.accrue(day, under)
            self.hedge.flatten()
        self._row(day, phase, cash, fees, False, None)
        return cash, fees

    def run(self):
        """Simulate the order; return ``(trade record, mark rows)`` or ``None`` when refused."""
        o = self.order
        reason = self._open()
        if reason:
            self.tally[f"refused_at_open:{reason}"] += 1
            return None
        self.tally["orders_opened"] += 1
        closed, exit_refused = None, False
        wants_exit = self.p.get("close_rule", "expiry") == "exit"
        for day in self.chain.window(o.opened, o.expiration):
            self._apply_adjustment(day)
            if wants_exit and not exit_refused and day >= o.exit:
                done = self._try_exit(day) if day == o.exit else self._exit_date_missing()
                if done is not None:
                    closed = ("exit", day, *self._close(day, "exit", *done))
                    break
                exit_refused = True
            if day == o.expiration:
                under = self.chain.underlying(o.symbol, day)
                if under is not None:
                    closed = ("expiry", day, *self._close(day, "settle", *self._settle(under)))
                break
            self._mark_day(day)
        return self._record(closed, exit_refused), self.marks

    def _status(self, closed):
        """``(status, unsettled reason)`` for a trade that ran out of calendar."""
        if closed:
            return "closed", None
        if self.chain.covers(self.order.expiration):
            seen = self.chain.has_rows(self.order.symbol, self.order.expiration)
            return "unsettled", "no_underlying_on_expiry" if seen else "no_rows_on_expiry"
        return "open_at_end", None

    def _record(self, closed, exit_refused):
        """Return the per-trade record."""
        o = self.order
        status, why = self._status(closed)
        self.tally[f"closed:{closed[0]}" if closed else (
            f"unsettled:{why}" if why else "open_at_end")] += 1
        credit_usd = self.premium - self.open_fees
        loss = structure_max_loss(o.legs, o.strikes, credit_usd / self.n, self.mult)
        record = {
            "order_index": o.index, "symbol": o.symbol, "structure": o.structure,
            "strikes": list(o.strikes), "expiration": o.expiration.isoformat(),
            "option_strategy": classify_option_strategy(
                [(right, qty*self.n) for right, qty in o.legs], o.strikes),
            "contracts": self.n, "open_date": o.opened.isoformat(), "close_date": None,
            "reason_closed": None, "status": status, "unsettled_reason": why,
            "premium_usd": self.premium, "credit_usd": credit_usd,
            "open_mid_usd": self.open_mid, "close_mid_usd": None,
            "execution_cost_usd": self.open_mid - self.premium,
            "open_fees_usd": self.open_fees, "close_cash_usd": None, "close_fees_usd": None,
            "option_pnl_usd": None, "hedge_pnl_usd": self.hedge.pnl if self.hedge else 0.0,
            "hedge_dividend_usd": self.hedge.dividend_pnl if self.hedge else 0.0,
            "hedge_fees_usd": self.hedge.fees if self.hedge else 0.0, "fees_usd": None,
            "pnl_usd": None, "pnl_over_premium": None,
            "max_loss_usd": None if math.isinf(loss) else loss * self.n,
            "max_loss_unbounded": math.isinf(loss),
            "marked_pnl_usd": self.marks[-1]["pnl_usd"], "mark_days": len(self.marks) - 1,
            "carried_days": self.carried_days, "exit_refused": exit_refused}
        if self.hedge:
            record.update(self.hedge.record_fields())
        if self.applied_adjustments:
            record["applied_adjustments"] = list(self.applied_adjustments)
        if closed:
            reason, day, cash, fees = closed
            option_pnl = self.premium + cash - self.open_fees - fees
            total = option_pnl + record["hedge_pnl_usd"] - record["hedge_fees_usd"]
            record.update(
                close_date=day.isoformat(), reason_closed=reason, close_cash_usd=cash,
                close_fees_usd=fees, option_pnl_usd=option_pnl, pnl_usd=total,
                close_mid_usd=self.close_mid,
                execution_cost_usd=record["execution_cost_usd"] + self.close_mid - cash,
                fees_usd=self.open_fees + fees + record["hedge_fees_usd"],
                pnl_over_premium=None if self.premium == 0 else total / abs(self.premium))
        return record


class OptionStructureLedger(Node):
    """Open option structures at NBBO sides, mark at the mid, close by a declared rule (role ``transform``).

    Wired by import path (``dskit.pipeline.libs.option_ledger:OptionStructureLedger``). Inputs
    ``chain`` (rows with a symbol, date, expiration, strike, right, bid, ask and an underlying
    price) and ``orders`` (one row per structure to open: open date, symbol, expiration, one strike
    per leg and a structure name). Optional ``dividends`` rows carry ``symbol``, ISO ex-date
    ``date`` and nonnegative cash-per-share ``dividend_amount``. The module docstring states
    the open, mark, close and hedge rules. Under the fixed forward hedge the orders carry the
    ``hedge_units`` column and the optional input ``hedge_forwards`` (rows ``order``, ``date``,
    ``forward``, ``carried``: the child's parity forward per order and day) is required in effect.
    Fully deterministic: orders are processed in input order and a trade's index is its order's
    position; every refusal is counted in ``summary``. A chain row for an ordered symbol that cannot
    be read (a bad date, strike, right or expiration) is dropped and counted; a second row for one
    needed contract and day refuses, as does an order missing a field. Empty input refuses.

    Outputs
    -------
    ``trades``
        One record per OPENED order: ``order_index``, ``symbol``, ``structure``, ``strikes``,
        ``expiration``, ``contracts``, ``open_date``, ``close_date``, ``reason_closed`` (``expiry``,
        ``exit`` or null), ``status`` (``closed``, ``open_at_end``, ``unsettled``),
        ``premium_usd`` (signed cash at the fills, a debit negative), ``credit_usd`` (premium less
        open fees), ``open_fees_usd``, ``close_cash_usd``, ``close_fees_usd``,
        ``open_mid_usd`` and ``close_mid_usd`` (the same signed cash had each side filled at the
        mid; a settlement has no spread, so its mid cash is its intrinsic cash; null while not
        closed), ``execution_cost_usd`` (ADR-0337: mid cash less fill cash, summed over the sides
        taken, so a worse fill is a positive cost and ``fill: "mid"`` costs exactly zero),
        ``option_pnl_usd``,
        ``hedge_pnl_usd`` (price plus dividend), ``hedge_dividend_usd`` (included in hedge P&L),
        ``hedge_fees_usd``, ``fees_usd`` (all fees), ``pnl_usd`` (net of
        everything), ``pnl_over_premium`` (``pnl_usd`` over the absolute premium),
        ``max_loss_usd`` (:func:`~dskit.pipeline.option_structures.structure_max_loss` on the
        credit net of open fees, times contracts; null with ``max_loss_unbounded`` when
        unbounded), ``marked_pnl_usd``, ``mark_days``, ``carried_days`` and ``exit_refused``. The
        realized fields are null for a trade that is not closed. Additive ``option_strategy``
        describes the option sleeve from actual quantities, including ``contracts``; it
        does not rename ``structure`` or include a stock hedge. A forward hedge adds
        ``hedge_reference`` (``F_fill``) and ``mark_forward_carried`` (marks on a fallback forward);
        both are ABSENT otherwise, while ``hedge_pnl_usd`` and the other hedge columns stay ``0.0``
        on unhedged trades.
    ``marks``
        One row per trade and calendar date from the open to the close: ``phase`` (``open``,
        ``mark``, ``exit``, ``settle``), ``mark_value_usd`` (cash of closing at the mid; the
        realized cash on a closing row), ``option_pnl_usd``, ``hedge_shares``, ``hedge_pnl_usd``,
        ``hedge_dividend_usd`` (cumulative ex-date cash), ``pnl_usd`` (running total),
        ``underlying``, ``carried`` and ``carry_reason``; a forward hedge adds ``hedge_reference``
        and ``mark_forward_carried`` (this row's forward was a fallback).
    ``summary``
        Counts: orders in and opened, ``refused_at_open`` and ``exit_refused`` and ``unsettled``
        and ``marks_carried`` by reason, ``closed`` by rule, ``open_at_end``, the hedge's
        rebalances and skips, ``totals`` over closed trades, and the chain intake census.
        ``strategy_groups`` groups by name/variant: lifecycle counts, gross opened contracts,
        unbounded-loss counts, and closed-only total/option P&L, fees, option wins/losses/flats,
        mean option P&L and option win rate (null without closed trades). These are
        descriptive dollar sums and trade counts, not risk-normalized returns.

    Parameters
    ----------
    params : dict
        REQUIRED: ``chain_fields`` (a dict naming the chain columns, exactly :data:`CHAIN_FIELDS`),
        ``order_fields`` (a dict naming the order columns :data:`ORDER_FIELDS`; ``exit`` only
        under ``close_rule: "exit"``), ``structures`` (``{name: [[right, signed quantity], ...]}``,
        the document's leg-set vocabulary) and ``multiplier`` (int >= 1). Optional: ``contracts``
        (int >= 1, default 1), ``fee_per_contract`` (>= 0, per contract of each leg quantity on open and exit),
        ``settle_fee_per_contract`` (>= 0, per contract of each in-the-money leg quantity at settlement), ``fill`` (one of
        :data:`FILLS`, default ``nbbo``), ``close_rule`` (``expiry`` default, or ``exit``),
        ``year_days`` (int >= 1, default 365; the option's years to expiry only, the stock hedge's borrow uses ``StaticDeltaHedge.carry_costs``' own 365-day year), ``exit_zero_bid`` (one of :data:`EXIT_ZERO_BID`, default
        ``refuse``) and ``hedge``: ``{"rebalance": one of
        :data:`REBALANCES`, "every_n": int (with ``every_n``), "threshold": shares (with
        ``threshold``), "band": delta per contract >= 0 (with ``band_delta``), "rate": float,
        "fee_per_share": >= 0, "half_spread_bps": >= 0, "borrow_rate": in [0, 1) (stock only),
        "instrument": one of :data:`INSTRUMENTS`}``. ``instrument: "forward"`` goes with ``rebalance:
        "fixed"`` and takes ``fee_per_share`` and ``half_spread_bps`` (both REQUIRED, >= 0) and
        ``round_units`` (bool, default false: truncate the order's ``hedge_units`` toward zero); it takes
        no ``rate`` and no ``borrow_rate``, and its ``order_fields`` name the extra column ``hedge_units``.
        ``hedge_fees_usd`` is every hedge cost: fee, half-spread and (stock) short borrow.

    Examples
    --------
    A put credit spread opened at the NBBO and held to expiry::

        node = OptionStructureLedger("ledger", {
            "chain_fields": {"symbol": "symbol", "date": "date", "expiration": "expiration",
                             "strike": "strike", "right": "right", "bid": "bid", "ask": "ask",
                             "underlying": "underlying_price"},
            "order_fields": {"date": "open_date", "symbol": "symbol", "expiration": "expiration",
                             "strikes": "strikes", "structure": "structure"},
            "structures": {"put_spread": [["put", 1], ["put", -1]]},
            "multiplier": 100, "fee_per_contract": 0.65})
        out = node.run(ctx, {"chain": chain_rows,
                             "orders": [{"open_date": "2020-03-02", "symbol": "ABC",
                                         "expiration": "2020-03-27", "strikes": [95, 100],
                                         "structure": "put_spread"}]})
        out["trades"][0]["pnl_usd"]
    """

    role = "transform"
    outputs = ("trades", "marks", "summary")
    _PARAMS = ("chain_fields", "order_fields", "structures", "multiplier", "contracts",
               "fee_per_contract", "settle_fee_per_contract", "fill", "close_rule", "year_days",
               "hedge", "exit_zero_bid")
    _REQUIRED = ("chain_fields", "order_fields", "structures", "multiplier")
    _HEDGE_KEYS = ("rebalance", "every_n", "threshold", "band", "rate", "fee_per_share", "instrument",
                   "half_spread_bps", "borrow_rate", "round_units", "mark_carry")

    @staticmethod
    def _fields_problems(name, value, allowed, required):
        """Problems with a dict that names columns: exactly ``required`` plus any allowed extras."""
        if not isinstance(value, dict):
            return [f"{name} must be a dict naming columns, got {value!r}"]
        problems = []
        unknown = sorted(set(value) - set(allowed))
        if unknown:
            problems.append(f"{name}: unknown key(s) {unknown} — allowed: {list(allowed)}")
        for key in required:
            if key not in value:
                problems.append(f"{name}.{key} is required")
        for key, field in value.items():
            if not isinstance(field, str) or not field:
                problems.append(f"{name}.{key} must be a non-empty column name, got {field!r}")
        return problems

    @staticmethod
    def _structures_problems(structures):
        """Problems with the leg-set vocabulary."""
        if not isinstance(structures, dict) or not structures:
            return [f"structures must be a non-empty dict of name -> legs, got {structures!r}"]
        problems = []
        for name, legs in structures.items():
            where = f"structures[{name!r}]"
            if not isinstance(name, str) or not name:
                problems.append(f"{where}: a structure name is a non-empty string")
            elif not isinstance(legs, list) or not legs:
                problems.append(f"{where} must be a non-empty list of [right, quantity] pairs")
            else:
                for leg in legs:
                    ok = (isinstance(leg, list) and len(leg) == 2 and leg[0] in RIGHTS
                          and isinstance(leg[1], int) and not isinstance(leg[1], bool) and leg[1] != 0)
                    if not ok:
                        problems.append(f"{where}: a leg is [\"put\" or \"call\", a nonzero int], got {leg!r}")
        return problems

    @classmethod
    def _hedge_problems(cls, hedge):
        """Problems with the hedge block."""
        if not isinstance(hedge, dict):
            return [f"hedge must be a dict, got {hedge!r}"]
        problems = []
        unknown = sorted(set(hedge) - set(cls._HEDGE_KEYS))
        if unknown:
            problems.append(f"hedge: unknown key(s) {unknown} — allowed: {list(cls._HEDGE_KEYS)}")
        rule = hedge.get("rebalance")
        if rule not in REBALANCES:
            problems.append(f"hedge.rebalance must be one of {list(REBALANCES)}, got {rule!r}")
        if rule == "every_n":
            check_int_param(problems, "hedge.every_n", hedge.get("every_n"), ge=1)
        elif "every_n" in hedge:
            problems.append("hedge.every_n is only for rebalance 'every_n'")
        if rule == "threshold":
            if not (number_ok(hedge.get("threshold")) and hedge["threshold"] >= 0):
                problems.append(f"hedge.threshold must be a number >= 0, got {hedge.get('threshold')!r}")
        elif "threshold" in hedge:
            problems.append("hedge.threshold is only for rebalance 'threshold'")
        if rule == "band_delta":
            band = hedge.get("band")
            if not (number_ok(band) and not isinstance(band, bool) and band >= 0):
                problems.append(f"hedge.band must be a number >= 0 (delta per contract), got {band!r}")
        elif "band" in hedge:
            problems.append("hedge.band is only for rebalance 'band_delta'")
        if "rate" in hedge and not number_ok(hedge["rate"]):
            problems.append(f"hedge.rate must be a finite number, got {hedge['rate']!r}")
        fee = hedge.get("fee_per_share", 0.0)
        if not (number_ok(fee) and fee >= 0):
            problems.append(f"hedge.fee_per_share must be a number >= 0, got {fee!r}")
        problems += cls._instrument_problems(hedge, rule)
        return problems

    @staticmethod
    def _instrument_problems(hedge, rule):
        """Problems with ``instrument`` and the forward's own keys (``fixed`` is the forward's rule)."""
        instrument = hedge.get("instrument", "stock")
        if instrument not in INSTRUMENTS:
            return [f"hedge.instrument must be one of {list(INSTRUMENTS)}, got {instrument!r}"]
        forward = instrument == "forward"
        problems = []
        if (rule == "fixed") != forward:
            problems.append("hedge: rebalance 'fixed' and instrument 'forward' go together")
        if "round_units" in hedge and not forward:
            problems.append("hedge.round_units is only for instrument 'forward'")
        if forward:
            for key in ("rate", "borrow_rate"):
                if key in hedge:
                    problems.append(f"hedge.{key} is only for instrument 'stock' (the forward is supplied)")
            for key in ("fee_per_share", "half_spread_bps"):
                if key not in hedge:
                    problems.append(f"hedge.{key} is required for instrument 'forward' (a default would hide a cost)")
        bps = hedge.get("half_spread_bps", 0.0)
        if not (number_ok(bps) and not isinstance(bps, bool) and bps >= 0):
            problems.append(f"hedge.half_spread_bps must be a number >= 0, got {bps!r}")
        borrow = hedge.get("borrow_rate", 0.0)
        if not (number_ok(borrow) and not isinstance(borrow, bool) and 0 <= borrow < 1):
            problems.append(f"hedge.borrow_rate must be a number in [0, 1), got {borrow!r}")
        if not isinstance(hedge.get("round_units", False), bool):
            problems.append(f"hedge.round_units must be a bool, got {hedge['round_units']!r}")
        if "mark_carry" in hedge and (not forward or hedge["mark_carry"] not in MARK_CARRIES):
            problems.append(f"hedge.mark_carry must be one of {list(MARK_CARRIES)} and is only for instrument "
                            f"'forward', got {hedge['mark_carry']!r}")
        return problems

    @classmethod
    def validate_params(cls, params):
        """Problems with the declared knobs, empty when none.

        Parameters
        ----------
        params : dict
            The node's ``params`` block.

        Returns
        -------
        list of str
            One message per problem.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        for name in cls._REQUIRED:
            if name not in params:
                problems.append(f"{name} is required")
        close_rule = params.get("close_rule", "expiry")
        if close_rule not in _CLOSE_RULES:
            problems.append(f"close_rule must be one of {list(_CLOSE_RULES)}, got {close_rule!r}")
        if "chain_fields" in params:
            problems += cls._fields_problems("chain_fields", params["chain_fields"],
                                             CHAIN_FIELDS, CHAIN_FIELDS)
        if "order_fields" in params:
            needed = ORDER_FIELDS if close_rule == "exit" else ORDER_FIELDS[:-1]
            if _is_forward(params.get("hedge")):
                needed = (*needed, HEDGE_UNITS_FIELD)
            problems += cls._fields_problems("order_fields", params["order_fields"],
                                             needed, needed)
        if "structures" in params:
            problems += cls._structures_problems(params["structures"])
        if "multiplier" in params:
            check_int_param(problems, "multiplier", params["multiplier"], ge=1)
        for name, floor in (("contracts", 1), ("year_days", 1)):
            if name in params:
                check_int_param(problems, name, params[name], ge=floor)
        for name in ("fee_per_contract", "settle_fee_per_contract"):
            if name in params and not (number_ok(params[name]) and params[name] >= 0):
                problems.append(f"{name} must be a number >= 0, got {params[name]!r}")
        if "exit_zero_bid" in params and params["exit_zero_bid"] not in EXIT_ZERO_BID:
            problems.append(f"exit_zero_bid must be one of {list(EXIT_ZERO_BID)}, "
                            f"got {params['exit_zero_bid']!r}")
        if "fill" in params and params["fill"] not in FILLS:
            problems.append(f"fill must be one of {list(FILLS)}, got {params['fill']!r}")
        if "hedge" in params and not is_node_ref(params["hedge"]):
            problems += cls._hedge_problems(params["hedge"])
        return problems

    # -- intake ----------------------------------------------------------------------------

    def _orders(self, rows):
        """Parse the orders; schema faults refuse by row, data faults are counted."""
        p = self.params
        fields = p["order_fields"]
        use_exit = p.get("close_rule", "expiry") == "exit"
        orders, refused = [], Counter()
        if not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError(f"{self.key}: no orders to open")
        for index, row in enumerate(rows):
            where = f"{self.key}: order {index}"
            if not isinstance(row, Mapping):
                raise ValueError(f"{where} must be a mapping, got {type(row).__name__}")
            symbol = self._need(where, row, fields["symbol"])
            if not isinstance(symbol, str) or not symbol:
                raise ValueError(f"{where}: {fields['symbol']!r} must be a non-empty string")
            opened = self._need_day(where, row, fields["date"])
            expiration = self._need_day(where, row, fields["expiration"])
            exit_day = self._need_day(where, row, fields["exit"]) if use_exit else None
            name = self._need(where, row, fields["structure"])
            if name not in p["structures"]:
                raise ValueError(f"{where}: unknown structure {name!r} — declared: "
                                 f"{sorted(p['structures'])}")
            legs = tuple((right, sign) for right, sign in p["structures"][name])
            units = (self._need_units(where, row, fields[HEDGE_UNITS_FIELD])
                     if _is_forward(p.get("hedge")) else None)
            strikes = self._need(where, row, fields["strikes"])
            if (not isinstance(strikes, (list, tuple)) or len(strikes) != len(legs)
                    or not all(price_ok(k) for k in strikes)):
                raise ValueError(f"{where}: {fields['strikes']!r} must give one positive strike per "
                                 f"leg of {name!r} ({len(legs)}), got {strikes!r}")
            if expiration <= opened:
                refused["expiry_not_after_open"] += 1
            elif use_exit and exit_day <= opened:
                refused["exit_not_after_open"] += 1
            elif use_exit and exit_day > expiration:
                refused["exit_after_expiry"] += 1
            else:
                orders.append(_Order(index, symbol, opened, expiration, exit_day, name, legs,
                                     tuple(float(k) for k in strikes), units))
        return orders, refused

    @classmethod
    def _need_units(cls, where, row, field):
        """Return the order's held-share hedge quantity, a finite number (negative = sold)."""
        value = cls._need(where, row, field)
        if isinstance(value, bool) or not number_ok(value):
            raise ValueError(f"{where}: {field!r} (hedge_units) must be a finite number, got {value!r}")
        return value

    def _forwards(self, rows, orders):
        """Read the child's ``hedge_forwards`` into ``{order index: {date: (forward, carried)}}``.

        Rows are ``order`` (an order's input position), ISO ``date``, a positive finite ``forward``
        and a bool ``carried`` (the child fell back to the carry-ratio forward). Anything else, a
        repeated (order, date) or a row for no order refuses. Absent rows are not an error here: the
        trade refuses the day it needs and does not have (``hedge_forward_missing``).
        """
        if not _is_forward(self.params.get("hedge")):
            return {}
        if rows is None:
            return {}
        if not isinstance(rows, (list, tuple)):
            raise ValueError(f"{self.key}: hedge_forwards must be a list of rows {list(HEDGE_FORWARD_FIELDS)}")
        known, out = {o.index for o in orders}, {}
        for index, row in enumerate(rows):
            where = f"{self.key}: hedge_forwards row {index}"
            if not isinstance(row, Mapping) or set(row) != set(HEDGE_FORWARD_FIELDS):
                raise ValueError(f"{where} must be a mapping with exactly {list(HEDGE_FORWARD_FIELDS)}")
            order, when, forward, carried = (row[k] for k in HEDGE_FORWARD_FIELDS)
            when = _day(when)
            if type(order) is not int or order not in known:
                raise ValueError(f"{where}: order {row['order']!r} is not the input position of an order")
            if when is None or not price_ok(forward) or type(carried) is not bool:
                raise ValueError(f"{where}: needs an ISO date, a positive finite forward and a bool carried")
            if when in out.setdefault(order, {}):
                raise ValueError(f"{where}: repeats order {order} on {when.isoformat()}")
            out[order][when] = (float(forward), carried)
        return out

    @staticmethod
    def _need(where, row, field):
        """Return the row's value of a field it must carry, refusing otherwise."""
        if field not in row or row[field] is None:
            raise ValueError(f"{where} lacks the field {field!r}")
        return row[field]

    @classmethod
    def _need_day(cls, where, row, field):
        """Return the row's ISO-date field as a date, refusing otherwise."""
        value = _day(cls._need(where, row, field))
        if value is None:
            raise ValueError(f"{where}: {field!r} must be an ISO date, got {row[field]!r}")
        return value

    def _plan(self, orders, adjustments=None):
        """Per symbol: the contracts the orders touch and the date window they span."""
        adjustments = adjustments or {}
        plan = {}
        for o in orders:
            entry = plan.setdefault(o.symbol, {"keys": set(), "lo": o.opened, "hi": o.expiration})
            entry["keys"].update((o.expiration, k, right)
                                 for (right, _s), k in zip(o.legs, o.strikes, strict=True))
            event = adjustments.get(o.symbol)
            if event is not None and event.applies(o.opened, o.expiration):
                legs, strikes = event.convert(o.legs, o.strikes)
                entry["keys"].update((o.expiration, k, right)
                                     for (right, _s), k in zip(legs, strikes, strict=True))
            entry["lo"], entry["hi"] = min(entry["lo"], o.opened), max(entry["hi"], o.expiration)
        return plan

    def _chain(self, rows, plan):
        """Read the chain once, keeping only the needed contracts, dates and underlying prices."""
        f = self.params["chain_fields"]
        chain = _Chain()
        if not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError(f"{self.key}: no chain rows")
        days, expirations = [None, None], [None, None]
        for index, row in enumerate(rows):
            if type(row) is not dict and not isinstance(row, Mapping):
                raise ValueError(f"{self.key}: chain row {index} must be a mapping, "
                                 f"got {type(row).__name__}")
            chain.rows_in += 1
            symbol = row.get(f["symbol"])
            entry = plan.get(symbol) if isinstance(symbol, str) else None
            if entry is None:
                chain.dropped["other_symbol"] += 1
                continue
            day = _day_memo(days, row.get(f["date"]))
            if day is None:
                chain.dropped["bad_date"] += 1
            elif not entry["lo"] <= day <= entry["hi"]:
                chain.dropped["outside_window"] += 1
            else:
                self._take(chain, entry, symbol, day, row, f, expirations)
        chain.finish()
        return chain

    @staticmethod
    def _dividends(rows, plan):
        """Validate point-in-time ex-date cash and retain ordered events for held symbols.

        Each observation has ``symbol``, ISO ``date`` and nonnegative
        ``dividend_amount``. A duplicate symbol/date is ambiguous, including
        when its amount is zero, and is refused rather than double booked.
        """
        if rows is None:
            return {}
        if not isinstance(rows, (list, tuple)):
            raise ValueError("dividends must be a list or tuple of event rows")
        seen = set()
        retained = {}
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ValueError(f"dividend row {index} must be a mapping")
            symbol = row.get("symbol")
            day = _day(row.get("date"))
            amount = _number(row.get("dividend_amount"))
            if not isinstance(symbol, str) or not symbol or day is None or (
                    amount is None or amount < 0):
                raise ValueError(f"invalid dividend row {index}")
            key = symbol, day
            if key in seen:
                raise ValueError(f"duplicate dividend for {symbol} on {day}")
            seen.add(key)
            entry = plan.get(symbol)
            if entry is not None and entry["lo"] < day <= entry["hi"] and amount:
                retained.setdefault(symbol, []).append((day, amount))
        return {symbol: tuple(sorted(events)) for symbol, events in retained.items()}

    @staticmethod
    def _take(chain, entry, symbol, day, row, f, expirations):
        """Keep one in-window row: its day, its underlying and, if needed, its quote."""
        chain.seen.add((symbol, day))
        chain.days.add(day)
        under = _number(row.get(f["underlying"]))
        if under is not None and under > 0:
            held = chain.under.setdefault((symbol, day), under)
            if abs(held - under) > 1e-9 * max(abs(held), 1.0):
                chain.conflicts += 1
        else:
            chain.dropped["bad_underlying"] += 1
        expiration, strike = _day_memo(expirations, row.get(f["expiration"])), _number(row.get(f["strike"]))
        right = row.get(f["right"])
        right = _RIGHT_NAMES.get(right.strip().lower()) if isinstance(right, str) else None
        if expiration is None or strike is None or right is None:
            chain.dropped["bad_contract"] += 1
            return
        key = (expiration, strike, right)
        if key not in entry["keys"]:
            chain.dropped["not_needed"] += 1
            return
        slot = (symbol, day, key)
        if slot in chain.quotes:
            raise ValueError(f"the chain repeats {symbol} {expiration} {strike} {right} on {day}")
        chain.quotes[slot] = (_number(row.get(f["bid"])), _number(row.get(f["ask"])))
        chain.rows_used += 1

    # -- run -------------------------------------------------------------------------------

    def run(self, ctx, inputs):
        """Open every order that fills, then walk each through the calendar to its close.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; unused.
        inputs : dict
            ``chain`` and ``orders`` (both REQUIRED, non-empty lists of mapping rows),
            optional ``dividends`` (a list of point-in-time ex-date rows).

        Returns
        -------
        dict
            ``trades``, ``marks`` and ``summary`` as the class docstring states.

        Raises
        ------
        ValueError
            No orders or no chain rows; every order refused (the counts by reason are in the message); an order that is not a mapping, lacks a field, names an
            undeclared structure or has a bad date or strikes; a chain row that is not a mapping;
            a needed contract quoted twice on one day.
        """
        _books, trades, marks, summary = self._simulate(inputs)
        self.log.info("%s: %d order(s), %d opened, %d mark row(s)", self.key,
                      summary["orders_in"], summary["orders_opened"], len(marks))
        return {"trades": trades, "marks": marks, "summary": summary}

    def _simulate(self, inputs, intake=None):
        """Run every order: ``(books, trades, marks, summary)``, ``books`` the opened ``_Trade`` objects.

        ``intake`` is a :meth:`_read` of these same inputs by a ledger whose params differ at most in a
        stock ``hedge`` block, which the read does not consult; it is reused, never written, so one
        read serves several hedge policies. ``None`` reads the inputs here.
        """
        adjustments = self._adjustments(inputs)
        orders, refused, chain = self._read(inputs, adjustments) if intake is None else intake
        forwards = self._forwards(inputs.get("hedge_forwards"), orders)
        tally = Counter()
        books, trades, marks = [], [], []
        for order in orders:
            book = _Trade(self, chain, order, tally, adjustments.get(order.symbol), forwards.get(order.index))
            done = book.run()
            if done is not None:
                books.append(book)
                trades.append(done[0])
                marks.extend(done[1])
        for reason, count in refused.items():
            tally[f"refused_at_open:{reason}"] += count
        summary = self._summary(len(inputs["orders"]), trades, marks, tally, chain)
        if not trades:
            raise ValueError(f"{self.key}: every order was refused ({summary['orders_refused']} of "
                             f"{summary['orders_in']}): {summary['refused_at_open']}")
        return books, trades, marks, summary

    def _adjustments(self, inputs):
        """Parse the split events and refuse them unless this ledger is unhedged and closes at expiry."""
        adjustments = StandardSplitAdjustment.parse(inputs.get("adjustments"), self.params["multiplier"])
        if adjustments and (self.params.get("hedge") or self.params.get("close_rule", "expiry") != "expiry"):
            raise ValueError("split adjustment supports unhedged expiry close only")
        return adjustments

    def _read(self, inputs, adjustments):
        """Read the orders, then the dividends and chain they need: ``(orders, refused, chain)``."""
        orders, refused = self._orders(inputs["orders"])
        plan = self._plan(orders, adjustments)
        dividends = self._dividends(inputs.get("dividends"), plan)
        chain = self._chain(inputs["chain"], plan)
        chain.dividends = dividends
        return orders, refused, chain

    @staticmethod
    def _by(tally, prefix):
        """Return the counts under ``prefix:`` as ``{reason: n}``, sorted."""
        cut = len(prefix) + 1
        return {k[cut:]: v for k, v in sorted(tally.items()) if k.startswith(prefix + ":")}

    @staticmethod
    def _strategy_groups(trades):
        """Group opened books by anatomy; realized aggregates use closed trades only."""
        buckets = {}
        for trade in trades:
            label = trade["option_strategy"]
            buckets.setdefault((label["name"], label["variant"] or ""), []).append(trade)
        groups = []
        for key in sorted(buckets):
            rows = buckets[key]
            label = rows[0]["option_strategy"]
            closed = [row for row in rows if row["status"] == "closed"]
            option_pnl = math.fsum(row["option_pnl_usd"] for row in closed)
            wins = sum(row["option_pnl_usd"] > 0 for row in closed)
            groups.append({
                "name": label["name"], "family": label["family"], "variant": label["variant"],
                "opened": len(rows), "closed": len(closed),
                "open_at_end": sum(row["status"] == "open_at_end" for row in rows),
                "unsettled": sum(row["status"] == "unsettled" for row in rows),
                "gross_contracts_opened": sum(row["option_strategy"]["input_contract_count"] for row in rows),
                "unbounded_loss_opened": sum(row["max_loss_unbounded"] for row in rows),
                "closed_pnl_usd": math.fsum(row["pnl_usd"] for row in closed),
                "closed_option_pnl_usd": option_pnl,
                "closed_fees_usd": math.fsum(row["fees_usd"] for row in closed),
                "option_wins": wins, "option_losses": sum(row["option_pnl_usd"] < 0 for row in closed),
                "option_flats": sum(row["option_pnl_usd"] == 0 for row in closed),
                "mean_closed_option_pnl_usd": option_pnl/len(closed) if closed else None,
                "closed_option_win_rate": wins/len(closed) if closed else None})
        return groups

    def _summary(self, n_orders, trades, marks, tally, chain):
        """Return the counted report."""
        p = self.params
        refused = self._by(tally, "refused_at_open")
        closed = [t for t in trades if t["status"] == "closed"]
        out = {
            "stage": f"option structure ledger: open at {p.get('fill', 'nbbo')}, mark at the mid, "
                     f"close by {p.get('close_rule', 'expiry')}"
                     + (f", delta hedge {p['hedge']['rebalance']}" if p.get("hedge") else ""),
            "orders_in": n_orders, "orders_opened": tally["orders_opened"],
            "orders_refused": sum(refused.values()), "refused_at_open": refused,
            "closed": self._by(tally, "closed"), "open_at_end": tally["open_at_end"],
            "unsettled": self._by(tally, "unsettled"),
            "exit_refused": self._by(tally, "exit_refused"),
            "exit_zero_bid_long": tally["exit_zero_bid_long"],
            "marks": len(marks), "marks_carried": self._by(tally, "marks_carried"),
            "totals": {"closed_trades": len(closed),
                       "pnl_usd": math.fsum(t["pnl_usd"] for t in closed),
                       "fees_usd": math.fsum(t["fees_usd"] for t in closed)},
            "strategy_groups": self._strategy_groups(trades),
            "chain": {"rows_in": chain.rows_in, "rows_used": chain.rows_used,
                      "dropped": dict(sorted(chain.dropped.items())),
                      "underlying_conflicts": chain.conflicts, "dates": len(chain.sorted_days)},
        }
        if p.get("hedge"):
            out["hedge"] = {"rebalances": tally["hedge_rebalances"],
                            "skipped": self._by(tally, "hedge_skipped")}
            if _is_forward(p["hedge"]):
                out["hedge"]["mark_forward_carried"] = sum(t["mark_forward_carried"] for t in trades)
        return out


class HedgePolicyComparison(Node):
    """One fixed book under several hedge policies on identical paths, compared (role ``transform``, ADR-0339).

    Wired by import path (``dskit.pipeline.libs.option_ledger:HedgePolicyComparison``). Each policy is
    one :class:`OptionStructureLedger` run on the SAME ``chain`` and ``orders`` (and optional
    ``dividends``), differing only in its ``hedge`` block, so every arm trades the same structures on
    the same paths at the same quotes. A policy sees only past rows because the ledger does: a day's
    hedge target is that day's quotes and underlying, never a later row. Only closed trades enter
    the moments; a trade is paired with itself in another arm by ``order_index``.

    Outputs
    -------
    ``policies``
        One row per policy, in declared order: ``policy``, ``rebalance`` (null when unhedged),
        ``trades_opened``, ``trades_closed``, ``mean_pnl_usd``, ``pnl_variance`` (sample, null
        under two trades), ``cvar_usd`` (:func:`~dskit.pipeline.stats.lower_tail_mean` at
        ``alpha``), ``hedge_cost_usd`` (summed ``hedge_fees_usd``: fee, half-spread, borrow),
        ``closeout_cost_usd`` (the part paid flattening the hedge at the close),
        ``peak_capital_usd`` (the largest ``|hedge_shares x underlying|`` on any mark row: the
        gross stock the hedge ties up) and ``rebalances``.
    ``pairs``
        One row per policy against each baseline (``unhedged``, then ``fixed_cadence``), itself
        excluded: ``n_paired``, ``mean_pnl_diff_usd`` and its standard error ``se_pnl_diff_usd``
        (policy minus baseline, trade by trade), ``hedge_cost_diff_usd``, ``pnl_variance_diff``
        and ``cvar_diff_usd`` over the paired trades.
    ``trades``
        Per policy and opened trade: ``policy``, ``order_index``, ``symbol``, ``status``,
        ``pnl_usd``, ``hedge_fees_usd``, ``closeout_cost_usd``, ``peak_capital_usd``.
    ``marks``
        Every arm's ledger mark rows, each with its ``policy``.
    ``summary``
        The declaration and each arm's ledger summary under ``ledgers``.

    Parameters
    ----------
    params : dict
        Every :class:`OptionStructureLedger` param but ``hedge``, under its rules (the shared book),
        and, all REQUIRED: ``policies`` (``{name: hedge block or null}``, at least two; a block
        is the ledger's stock ``hedge``, the forward hedge is not an arm), ``unhedged`` (the name
        of the null policy), ``fixed_cadence`` (the name of a ``daily`` or ``every_n`` policy)
        and ``alpha`` (the CVaR tail level, in ``(0, 1)``).

    Examples
    --------
    An unhedged arm, a daily arm and a 0.1-delta band on one short straddle book::

        node = HedgePolicyComparison("compare", {
            "chain_fields": {f: f for f in CHAIN_FIELDS},
            "order_fields": {"date": "date", "symbol": "symbol", "expiration": "expiration",
                             "strikes": "strikes", "structure": "structure"},
            "structures": {"short_straddle": [["call", -1], ["put", -1]]}, "multiplier": 100,
            "policies": {"none": None,
                         "daily": {"rebalance": "daily", "fee_per_share": 0.005},
                         "band": {"rebalance": "band_delta", "band": 0.1, "fee_per_share": 0.005}},
            "unhedged": "none", "fixed_cadence": "daily", "alpha": 0.95})
        out = node.run(ctx, {"chain": chain_rows, "orders": order_rows})
        out["pairs"][0]["mean_pnl_diff_usd"]
    """

    role = "transform"
    outputs = ("policies", "pairs", "trades", "marks", "summary")
    _OWN = ("policies", "unhedged", "fixed_cadence", "alpha")
    _BOOK = tuple(k for k in OptionStructureLedger._PARAMS if k != "hedge")
    _PARAMS = (*_BOOK, *_OWN)
    #: The rules a fixed-cadence baseline may have: it trades on the calendar, not on the book.
    _CADENCES = ("daily", "every_n")

    @classmethod
    def _policy_problems(cls, policies):
        """Problems with the policy map: each block under the ledger's own hedge rules."""
        if not isinstance(policies, dict) or len(policies) < 2:
            return [f"policies must be a dict of at least two name -> hedge block or null, got {policies!r}"]
        problems = []
        for name, block in policies.items():
            if block is None:
                continue
            if not isinstance(block, dict):
                problems.append(f"policies[{name!r}] must be a hedge block or null, got {block!r}")
            elif _is_forward(block):
                problems.append(f"policies[{name!r}]: the forward hedge is not an arm (its orders carry "
                                f"{HEDGE_UNITS_FIELD})")
            else:
                problems += [f"policies[{name!r}]: {p}" for p in OptionStructureLedger._hedge_problems(block)]
        return problems

    @classmethod
    def validate_params(cls, params):
        """Problems with the declared knobs, empty when none.

        Parameters
        ----------
        params : dict
            The node's ``params`` block.

        Returns
        -------
        list of str
            One message per problem.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        missing = [k for k in cls._OWN if k not in params]
        if missing:
            problems.append(f"missing required param(s) {missing}")
        problems += OptionStructureLedger.validate_params({k: v for k, v in params.items() if k in cls._BOOK})
        policies = params.get("policies")
        if "policies" in params:
            problems += cls._policy_problems(policies)
        policies = policies if isinstance(policies, dict) else {}
        if "unhedged" in params and (params["unhedged"] not in policies
                                     or policies[params["unhedged"]] is not None):
            problems.append(f"unhedged must name a null policy, got {params['unhedged']!r}")
        fixed = params.get("fixed_cadence")
        if "fixed_cadence" in params and not (
                fixed in policies and isinstance(policies[fixed], dict)
                and policies[fixed].get("rebalance") in cls._CADENCES):
            problems.append(f"fixed_cadence must name a policy rebalancing {list(cls._CADENCES)}, got {fixed!r}")
        alpha = params.get("alpha")
        if "alpha" in params and not (number_ok(alpha) and not isinstance(alpha, bool) and 0 < alpha < 1):
            problems.append(f"alpha must be a number in (0, 1), got {alpha!r}")
        return problems

    @staticmethod
    def _moments(pnls, alpha):
        """``(mean, sample variance, lower-tail mean)`` of a P&L list; ``None`` where too short."""
        if not pnls:
            return None, None, None
        return (math.fsum(pnls) / len(pnls), statistics.variance(pnls) if len(pnls) > 1 else None,
                lower_tail_mean(pnls, alpha))

    @staticmethod
    def _arm_trades(name, books, trades, marks):
        """Per-trade rows of one arm: P&L, hedge costs, closeout and peak gross hedge stock."""
        peaks = {}
        for m in marks:
            if m["underlying"] is not None:
                held = abs(m["hedge_shares"] * m["underlying"])
                peaks[m["order_index"]] = max(peaks.get(m["order_index"], 0.0), held)
        return [{"policy": name, "order_index": t["order_index"], "symbol": t["symbol"], "status": t["status"],
                 "pnl_usd": t["pnl_usd"], "hedge_fees_usd": t["hedge_fees_usd"],
                 "closeout_cost_usd": book.hedge.closeout if book.hedge else 0.0,
                 "peak_capital_usd": peaks.get(t["order_index"], 0.0)}
                for book, t in zip(books, trades, strict=True)]

    def _policy_row(self, name, block, rows, summary):
        """One policy's row from its per-trade rows (closed trades only)."""
        closed = [r for r in rows if r["status"] == "closed"]
        mean, variance, cvar = self._moments([r["pnl_usd"] for r in closed], self.params["alpha"])
        return {"policy": name, "rebalance": block["rebalance"] if block else None,
                "trades_opened": len(rows), "trades_closed": len(closed), "mean_pnl_usd": mean,
                "pnl_variance": variance, "cvar_usd": cvar,
                "hedge_cost_usd": math.fsum(r["hedge_fees_usd"] for r in closed),
                "closeout_cost_usd": math.fsum(r["closeout_cost_usd"] for r in closed),
                "peak_capital_usd": max((r["peak_capital_usd"] for r in closed), default=None),
                "rebalances": summary.get("hedge", {}).get("rebalances", 0)}

    def _pair(self, name, baseline, closed):
        """Policy minus baseline over the trades both closed."""
        mine, theirs = closed[name], closed[baseline]
        index = sorted(set(mine) & set(theirs))
        diffs = [mine[i]["pnl_usd"] - theirs[i]["pnl_usd"] for i in index]
        alpha = self.params["alpha"]
        a = self._moments([mine[i]["pnl_usd"] for i in index], alpha)
        b = self._moments([theirs[i]["pnl_usd"] for i in index], alpha)
        return {"policy": name, "baseline": baseline, "n_paired": len(index),
                "mean_pnl_diff_usd": math.fsum(diffs) / len(diffs) if diffs else None,
                "se_pnl_diff_usd": statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) > 1 else None,
                "hedge_cost_diff_usd": math.fsum(mine[i]["hedge_fees_usd"] - theirs[i]["hedge_fees_usd"]
                                                 for i in index),
                "pnl_variance_diff": None if a[1] is None else a[1] - b[1],
                "cvar_diff_usd": None if a[2] is None else a[2] - b[2]}

    def run(self, ctx, inputs):
        """Run the book once per policy on the same inputs and compare the arms.

        Parameters
        ----------
        ctx : NodeContext
            The run frame; unused.
        inputs : dict
            ``chain`` and ``orders`` (REQUIRED) and optional ``dividends``, as
            :meth:`OptionStructureLedger.run` reads them; every arm reads the same ones.

        Returns
        -------
        dict
            ``policies``, ``pairs``, ``trades``, ``marks`` and ``summary`` as the class docstring states.

        Raises
        ------
        ValueError
            Whatever :meth:`OptionStructureLedger.run` refuses, in the first arm that meets it.
        """
        book = {k: v for k, v in self.params.items() if k in self._BOOK}
        policies, trades, marks, ledgers, closed = [], [], [], {}, {}
        intake = None
        for name, block in self.params["policies"].items():
            ledger = OptionStructureLedger(self.key, {**book, **({} if block is None else {"hedge": block})})
            if intake is None:      # the arms differ only in a stock hedge block, which the read ignores
                intake = ledger._read(inputs, ledger._adjustments(inputs))
            books, records, rows, summary = ledger._simulate(inputs, intake)
            arm = self._arm_trades(name, books, records, rows)
            policies.append(self._policy_row(name, block, arm, summary))
            closed[name] = {r["order_index"]: r for r in arm if r["status"] == "closed"}
            trades += arm
            marks += [{"policy": name, **m} for m in rows]
            ledgers[name] = summary
        pairs = [self._pair(name, baseline, closed)
                 for baseline in (self.params["unhedged"], self.params["fixed_cadence"])
                 for name in self.params["policies"] if name != baseline]
        self.log.info("%s: %d policies, %d trade(s) each", self.key, len(policies), policies[0]["trades_opened"])
        return {"policies": policies, "pairs": pairs, "trades": trades, "marks": marks,
                "summary": {"stage": "hedge policy comparison: one book, identical paths",
                            "policies": list(self.params["policies"]), "unhedged": self.params["unhedged"],
                            "fixed_cadence": self.params["fixed_cadence"], "alpha": self.params["alpha"],
                            "ledgers": ledgers}}


class FundedOptionAccount:
    """Track deposited funds, settled profit and reserved open option books.

    Every cash movement is posted as a dated line (ADR-0336): ``premium`` (a book's entry credit at
    admission), ``payout`` (its closing cash before any closing fee), ``fee``, ``interest`` and
    ``dividend``. A line settles on its ``settles`` date; until then it is pending, earns nothing and
    funds nothing. After every change, settled plus unsettled cash must equal contributions plus all
    posted lines, or the account refuses; the day's row of :attr:`reconciliation` reports both beside
    the open reserves.

    Parameters
    ----------
    initial, deposit : float
        Positive initial funds and nonnegative recurring cash contribution.
    every_days : int
        Positive calendar-day contribution interval.
    start : str
        ISO first account date. The first recurring deposit is one interval later.
    **policy
        Optional, the names in ``_PARAMS``. ``deposit_end_before`` (ISO exclusive session cutoff; due
        deposits on or after it are skipped). ``cash_rate`` (finite annual rate, default None: no
        interest; act/365 simple accrual on signed settled cash for the calendar days since the last
        advance, posted on the advance date before its deposits). ``premium_settlement_lag_sessions``
        and ``exercise_settlement_lag_sessions`` (int >= 0, default 0): an entry credit, or a payout at
        expiry or early close, settles on the Nth ``settlement_sessions`` date strictly after its event
        that is not in ``non_settlement_dates`` (the rule of :class:`DailyStockHedge`). A nonzero lag
        requires ``settlement_sessions`` (strictly increasing ISO dates) and every lagged event date must
        be one of them. With every default, cash, funding and records are exactly those before ADR-0336.

    Examples
    --------
    Initialize a research account; no broker or margin model is implied::

        account = FundedOptionAccount(10000., 1000., 14, "2019-01-02")

    The same with 5% interest on settled cash and T+1 premium settlement::

        account = FundedOptionAccount(10000., 1000., 14, "2019-01-02", cash_rate=.05,
                                      premium_settlement_lag_sessions=1,
                                      settlement_sessions=["2019-01-02", "2019-01-03"])
    """

    _PARAMS = ("deposit_end_before", "cash_rate", "premium_settlement_lag_sessions",
               "exercise_settlement_lag_sessions", "settlement_sessions", "non_settlement_dates")
    #: The line kinds an account posts; :meth:`post` accepts only the last two from a caller.
    LINE_KINDS = ("premium", "payout", "interest", "fee", "dividend")
    _POSTED_KINDS = ("fee", "dividend")
    _LAGS = ("premium_settlement_lag_sessions", "exercise_settlement_lag_sessions")

    def __init__(self, initial, deposit, every_days, start, **policy):
        from datetime import timedelta

        if (not price_ok(initial) or not number_ok(deposit) or deposit < 0
                or type(every_days) is not int or every_days < 1):
            raise ValueError("invalid account funding policy")
        self._day(start)
        deposit_end_before = policy.get("deposit_end_before")
        if deposit_end_before is not None:
            self._day(deposit_end_before)
            if deposit_end_before <= start:
                raise ValueError("deposit cutoff must follow account start")
        self._settlement_policy(policy)
        self.deposit_end_before = deposit_end_before
        self.initial, self.deposit, self.every_days = float(initial), float(deposit), every_days
        self.contributions, self.realized, self.cash = float(initial), 0., float(initial)
        self.open, self.closed, self.deposits = {}, [], []
        self.lines, self.pending, self.reconciliation = [], [], []
        self._posted, self._carried = 0., 0.
        self.day = start
        self.next_deposit = date.fromisoformat(start)+timedelta(days=every_days)

    def _settlement_policy(self, policy):
        """Validate and keep the interest and settlement-lag policy, refusing with ConfigError."""
        problems = []
        reject_unknown_params(problems, policy, self._PARAMS)
        rate = policy.get("cash_rate")
        if rate is not None and (type(rate) is bool or not number_ok(rate)):
            problems.append("cash_rate must be a finite number or null")
        for name in self._LAGS:
            lag = policy.get(name, 0)
            if type(lag) is not int or lag < 0:
                problems.append(f"{name} must be an integer >= 0")
        if problems:
            raise ConfigError(problems)
        self.cash_rate = rate
        self.premium_lag, self.exercise_lag = (policy.get(name, 0) for name in self._LAGS)
        self._sessions, self._index, self._excluded = None, {}, set()
        if "settlement_sessions" in policy or self.premium_lag or self.exercise_lag:
            try:
                self._sessions, self._excluded = _settlement_calendar(
                    policy.get("settlement_sessions"), [], policy.get("non_settlement_dates", []), "account")
            except ValueError as exc:
                raise ConfigError([f"{exc} (a nonzero settlement lag needs settlement_sessions)"]) from exc
            self._index = {day: index for index, day in enumerate(self._sessions)}

    def _due(self, day, lag):
        """Return the date a movement on ``day`` settles after ``lag`` eligible sessions."""
        if not lag:
            return day
        if day not in self._index:
            raise ValueError(f"account: {day} is not a settlement session")
        return _settlement_due(self._sessions, self._index[day], lag, self._excluded, "account")

    def _payout_after_premium(self, key, payout_due):
        """Refuse a payout that would settle before the book's own pending premium (it would spend it)."""
        if any(p["book"] == key and p["due"] > payout_due for p in self.pending):
            raise ValueError(f"account: book {key} payout settles {payout_due}, before its premium "
                             f"has settled")

    def _post(self, day, due, book, lines):
        """Append the ``(kind, amount)`` lines of one movement on ``day`` settling on ``due``."""
        for kind, amount in lines:
            self.lines.append({"date": day, "kind": kind, "amount": amount, "settles": due, "book": book})
            self._posted += amount

    def _move(self, day, amount, due, book, lines):
        """Settle ``amount`` now or hold it pending to ``due``, posting its lines."""
        if due == day:
            self.cash += amount
        else:
            self.pending.append({"due": due, "amount": amount, "book": book})
        self._post(day, due, book, lines)

    def _reconcile(self, record=True):
        """Refuse unless settled plus unsettled cash equals contributions plus posted lines; record the day."""
        unsettled = math.fsum(p["amount"] for p in self.pending)
        equity = self.contributions+self._posted
        if not math.isclose(self.cash+unsettled, equity, rel_tol=1e-9, abs_tol=1e-6):
            raise ValueError(f"account does not reconcile on {self.day}: cash {self.cash} + unsettled "
                             f"{unsettled} != equity {equity}")
        if not record:
            return
        row = {"date": self.day, "cash": self.cash, "unsettled": unsettled,
               "reserved": math.fsum(b["reserve"] for b in self.open.values()), "equity": equity}
        if self.reconciliation and self.reconciliation[-1]["date"] == self.day:
            self.reconciliation[-1] = row
        else:
            self.reconciliation.append(row)

    @staticmethod
    def _day(day):
        """Validate a canonical ISO date."""
        if canonical_date(day) is None:
            raise ValueError("date must be canonical ISO")

    @property
    def funding(self):
        """Return deposited funds plus settled profit, excluding open premiums and unsettled gains."""
        value = self.contributions+self.realized
        if self._carried:
            value += self._carried
        unsettled = sum(p["amount"] for p in self.pending if p["amount"] > 0 and p["book"] not in self.open)
        if unsettled:
            value -= unsettled
        return value

    def advance(self, day, settlements):
        """Credit due deposits and settle exactly the books expiring today.

        Parameters
        ----------
        day : str
            Monotone session date.
        settlements : dict
            Book ID to total realized profit, including its original credit.

        Returns
        -------
        float
            New contributions credited on this session.

        Raises
        ------
        ValueError
            Chronology, maturity set or settlement amounts are invalid, a pending settlement date
            would be skipped, or the account does not reconcile (:meth:`admit` already refused a
            book whose payout settles before its premium).
        """
        from datetime import timedelta

        self._day(day)
        if day < self.day or any(b["expiry"] < day for b in self.open.values()):
            raise ValueError("account clock regressed or skipped an open maturity")
        if any(p["due"] < day for p in self.pending):
            raise ValueError("account clock skipped a pending settlement")
        due = {key for key, b in self.open.items() if b["expiry"] == day}
        if (not isinstance(settlements, dict) or set(settlements) != due
                or any(not number_ok(pnl) for pnl in settlements.values())
                or any(pnl < -self.open[key]["reserve"]-1e-5
                       for key, pnl in settlements.items())):
            raise ValueError("settlements must cover maturities within reserved losses")
        payout_due = self._due(day, self.exercise_lag) if settlements else day
        self._reconcile(record=False)
        elapsed = (date.fromisoformat(day)-date.fromisoformat(self.day)).days
        if self.cash_rate is not None and elapsed:
            interest = self.cash*self.cash_rate*elapsed/DAYS_PER_YEAR
            self._move(day, interest, day, None, [("interest", interest)])
            self._carried += interest
        contributed = 0.
        while self.next_deposit <= date.fromisoformat(day):
            if self.deposit_end_before is None or day < self.deposit_end_before:
                contributed += self.deposit
            self.next_deposit += timedelta(days=self.every_days)
        self.contributions += contributed
        self.cash += contributed
        if contributed:
            self.deposits.append({"date": day, "amount": contributed})
        settled = [p for p in self.pending if p["due"] == day]
        if settled:
            self.pending = [p for p in self.pending if p["due"] != day]
            for p in settled:
                self.cash += p["amount"]
        for key, pnl in settlements.items():
            book = self.open.pop(key)
            amount = float(pnl)-book["credit"]
            self._move(day, amount, payout_due, key, [("payout", amount)])
            self.realized += float(pnl)
            self.closed.append({**book, "pnl": float(pnl), "close_date": day})
        self.day = day
        self._reconcile()
        return contributed

    def close_early(self, day, key, pnl, **fields):
        """Close one open book BEFORE its expiry at a realized profit (opt-in; :meth:`advance` is unchanged).

        The book's reserve is released with it and the cash moves by the closing trade alone: the entry credit
        was banked at :meth:`admit`, so cash changes by ``pnl - credit`` (the closing cash less its fees),
        exactly as a settlement does. ``fields`` (the closing fill's audit) ride on the closed record.

        Parameters
        ----------
        day : str
            The account's current date (call after :meth:`advance` of the same session).
        key : str
            ID of an open book whose expiry is after ``day``.
        pnl : float
            Total realized profit of the book, including its original credit and every fee.
        **fields
            Extra audit fields stored on the closed record (``closed_early`` is always set).

        Raises
        ------
        ValueError
            The date is not the account date, the book is not open or already due, or the loss exceeds the
            book's reserve by more than its closing fees (``fields["close_fees"]``, default 0).
        """
        self._day(day)
        book = self.open.get(key)
        if day != self.day or book is None or book["expiry"] <= day or not number_ok(pnl):
            raise ValueError("early close needs the account date and an open, unexpired book with a finite P&L")
        fees = fields.get("close_fees", 0.)
        if type(fees) is bool or not number_ok(fees):
            raise ValueError("early close fees must be a finite number")
        fees = float(fees)
        if pnl < -book["reserve"]-fees-1e-5:
            raise ValueError("early close loss exceeds the book's reserve")
        due = self._due(day, self.exercise_lag)
        self._payout_after_premium(key, due)
        self.open.pop(key)
        amount = float(pnl)-book["credit"]
        self._move(day, amount, due, key, [("payout", amount+fees), ("fee", -fees)] if fees else [("payout", amount)])
        self.realized += float(pnl)
        self.closed.append({**book, **fields, "pnl": float(pnl), "close_date": day, "closed_early": True})
        self._reconcile()

    def post(self, day, kind, amount, settles=None):
        """Post a fee or dividend line on the account date, settling then or on a later date.

        The amount counts in :attr:`funding` once settled; a positive amount funds nothing before.
        :meth:`advance` refuses to pass its settlement date without visiting it.

        Parameters
        ----------
        day : str
            The account's current date.
        kind : str
            ``fee`` (amount <= 0) or ``dividend`` (signed: a short stock position pays one).
        amount : float
            Finite cash amount.
        settles : str or None
            ISO date on or after ``day`` when the cash moves; None settles on ``day``.

        Raises
        ------
        ValueError
            Not the account date, another kind, a nonfinite or positive fee amount, or an earlier or
            noncanonical settlement date. Nothing is posted.
        """
        self._day(day)
        settles = day if settles is None else settles
        self._day(settles)
        if (day != self.day or kind not in self._POSTED_KINDS or type(amount) is bool or not number_ok(amount)
                or (kind == "fee" and amount > 0) or settles < day):
            raise ValueError("a posted line needs the account date, kind fee (<= 0) or dividend, a finite "
                             "amount and a settlement date no earlier")
        self._move(day, float(amount), settles, None, [(kind, float(amount))])
        self._carried += float(amount)
        self._reconcile()

    def remaining(self, members, fraction):
        """Return headroom after all open reserves for the supplied names.

        Parameters
        ----------
        members : sequence of str
            Names included in this limit.
        fraction : float
            Nonnegative fraction of current funding.

        Returns
        -------
        float
            Signed remaining capacity; negative denotes an existing breach.

        Raises
        ------
        ValueError
            Fraction is invalid.
        """
        if not number_ok(fraction) or fraction < 0:
            raise ValueError("fraction must be nonnegative")
        return max(0., self.funding)*fraction-sum(
            b["reserve"] for b in self.open.values() if b["symbol"] in members)

    def admit(self, day, books, limits):
        """Admit a repriced batch atomically after shared reserve checks.

        Parameters
        ----------
        day : str
            Current account date.
        books : list of dict
            Unique id, symbol, future expiry, nonnegative reserve and entry credit.
            Extra application metadata is retained privately.
        limits : list of dict
            Each has members (names) and upper (remaining capacity for new books).

        Returns
        -------
        bool
            False for a capacity refusal, with no mutation.

        Raises
        ------
        ValueError
            Book identity, funding reserve or limit data is invalid.
        """
        import copy

        self._day(day)
        if day != self.day or not isinstance(books, list) or not isinstance(limits, list):
            raise ValueError("admission requires the current account date and lists")
        ids = set(self.open) | {b["id"] for b in self.closed}
        for b in books:
            if (not isinstance(b, dict) or not {"id", "symbol", "expiry", "reserve", "credit"} <= set(b)
                    or not isinstance(b["id"], str) or not b["id"] or b["id"] in ids
                    or not isinstance(b["symbol"], str) or not b["symbol"]
                    or not number_ok(b["reserve"]) or b["reserve"] < 0
                    or not number_ok(b["credit"]) or b["reserve"] < -b["credit"]-1e-6):
                raise ValueError("invalid book or insufficient debit reserve")
            self._day(b["expiry"])
            if b["expiry"] <= day:
                raise ValueError("book expiry must be after admission")
            ids.add(b["id"])
        for limit in limits:
            if (not isinstance(limit, dict) or set(limit) != {"members", "upper"}
                    or not isinstance(limit["members"], list) or not limit["members"]
                    or any(not isinstance(s, str) or not s for s in limit["members"])
                    or not number_ok(limit["upper"])):
                raise ValueError("invalid admission limit")
        covered = {s for limit in limits for s in limit["members"]}
        if any(b["symbol"] not in covered for b in books):
            raise ValueError("every book must be covered by limits")
        # Always enforce total funding even if a caller omits the aggregate cap.
        reserved = sum(b["reserve"] for b in self.open.values())
        if (reserved+sum(b["reserve"] for b in books) > max(0., self.funding)+1e-5
                or any(sum(b["reserve"] for b in books if b["symbol"] in lim["members"])
                       > lim["upper"]+1e-5 for lim in limits)):
            return False
        due = self._due(day, self.premium_lag)
        for b in books:
            payout = self._due(b["expiry"], self.exercise_lag) if self.exercise_lag else b["expiry"]
            if payout < due:
                raise ValueError(f"account: book {b['id']} payout settles {payout}, before its premium "
                                 f"settles {due}")
        incoming = (sum(b["credit"] for b in books) if due == day
                    else sum(min(0., b["credit"]) for b in books))
        if self.cash+incoming < -1e-5:
            raise ValueError("funded reserve cash invariant failed")
        self.open.update({b["id"]: copy.deepcopy(b) for b in books})
        if due == day:
            self.cash += sum(b["credit"] for b in books)
        else:
            self.pending.extend({"due": due, "amount": b["credit"], "book": b["id"]} for b in books)
        for b in books:
            self._post(day, due, b["id"], [("premium", b["credit"])])
        self._reconcile()
        return True


class DailyStockHedge(Node):
    """Replay a cash-funded long-stock sleeve from prior-close option exposures.

    Stock offsets negative option delta only, not general crash risk. This node
    changes no option orders or legacy ledger. Caller-supplied aggregate Greeks,
    raw prices and complete event provenance are trusted upstream observations.

    Parameters
    ----------
    params : dict
        All required: ratio in [0,1], nonnegative fee_per_share,
        half_spread_bps and annual capital_charge_rate, positive dollar
        name_cap_usd and gross_cap_usd, positive integer settlement_lag_sessions.
        Optional defer_unpaid_dividends permits unknown pay dates as None;
        those entitlements remain nonspendable receivables through report close.
        Every dividend is known on its ex-date by assumption: when any exists the summary lists them
        as ``dividend_declarations_assumed`` (symbol, ex_date, known_at).
        Optional explicit_availability requires boolean signal_available and
        price_available on every market row. An unavailable close signal has a
        null delta and withholds the symbol's next-open order. Prices may be
        null only on declared unsupported_action_no_anchor rows with no exposure.

    Examples
    --------
    Construct a research replay with historical T+2 stock settlement::

        node = DailyStockHedge("stock", {
            "ratio": 1., "fee_per_share": .005, "half_spread_bps": 5.,
            "capital_charge_rate": .05, "name_cap_usd": 1000.,
            "gross_cap_usd": 5000., "settlement_lag_sessions": 2})

    Notes
    -----
    Inputs: sessions and symbols define a complete Cartesian grid; market rows
    have date, symbol, delta_sh, active, known_at, execution_price and close.
    known_at is a date no later than date; same-day signals are after-close.
    Inactive rows require zero delta. Cash rows have date and free_cash, before
    execution after option reserves, EXCLUDING all sleeve transactions.
    decision_dates suppress trades only. Dividends have symbol, ex_date,
    pay_date and amount per raw share; every row, a deferred one (pay_date
    None) included, is validated and ordered by the one DividendSchedule
    (ADR-0336), whose refusals read as an invalid dividend event. Coverage must attest raw_prices=True,
    dividends_complete=True and corporate_actions="none", or a list of
    symbol/date/kind events. Events with prior stock or active exposure on
    the prior or current session refuse. Optional settlement_sessions begins with the
    complete sessions list and adds settlement dates only, without market rows.
    Optional non_settlement_dates excludes declared dates from settlement counting
    only. Trades settle on the Nth eligible declared date strictly after execution;
    excluded dates still permit trading, marks, charges and dividend processing.

    Targets use yesterday's exposure, never today's close or exposure.
    Sells precede alphabetical buys. Caps constrain buys at execution prices;
    price drift may breach caps and is reported. Sleeve cash persists separately
    from baseline cash. Principal and fees are prefunded; gross sale proceeds
    settle after the declared lag. Prior-close holdings establish dividend
    entitlement; pay date releases cash. End inventory remains marked.
    P&L is incremental sleeve NAV, not combined-account or realized-only profit.
    """

    role = "transform"
    outputs = ("trades", "daily", "summary")
    _PARAMS = ("ratio", "fee_per_share", "half_spread_bps", "capital_charge_rate",
               "name_cap_usd", "gross_cap_usd", "settlement_lag_sessions", "defer_unpaid_dividends",
               "explicit_availability")
    _INPUTS = ("sessions", "symbols", "decision_dates", "coverage", "cash", "market", "dividends")
    _MARKET_FIELDS = ("date", "symbol", "delta_sh", "active", "known_at",
                      "execution_price", "close")
    #: The one trade-cost model, built by the first :meth:`_cost` call.
    _costs = None

    @classmethod
    def validate_params(cls, params):
        """Return all configuration problems.

        Parameters
        ----------
        params : dict
            Explicit cost, funding, risk and settlement policy.

        Returns
        -------
        list of str
            Invalid or unknown parameter descriptions.
        """
        problems = []
        reject_unknown_params(problems, params, cls._PARAMS)
        for name in cls._PARAMS:
            value = params.get(name)
            if name in ("defer_unpaid_dividends", "explicit_availability"):
                if type(params.get(name, False)) is not bool:
                    problems.append(f"{name} must be boolean")
                continue
            if name == "settlement_lag_sessions":
                check_int_param(problems, name, value, ge=1)
            elif not number_ok(value) or value < 0:
                problems.append(f"{name} must be a finite nonnegative number")
            elif name in ("name_cap_usd", "gross_cap_usd") and value == 0:
                problems.append(f"{name} must be positive")
            elif name == "ratio" and value > 1:
                problems.append("ratio must be at most one")
        return problems

    @staticmethod
    def _date(value):
        """Refuse noncanonical dates without coercing their type."""
        return _iso_date(value, "daily_stock")

    @staticmethod
    def _schema(row, fields):
        """Require exactly the named row fields."""
        if not isinstance(row, dict) or set(row) != set(fields):
            raise ValueError("daily_stock: invalid row schema")

    @classmethod
    def settlement_calendar(cls, inputs, sessions):
        """Validate the date-only calendar against validated market sessions."""
        return _settlement_calendar(inputs.get("settlement_sessions", sessions), sessions,
                                    inputs.get("non_settlement_dates", []), "daily_stock")

    def _intake(self, inputs):
        """Validate the full replay before producing any state or output."""
        optional = ("settlement_sessions", "non_settlement_dates")
        self._schema(inputs, (*self._INPUTS, *(k for k in optional
                     if isinstance(inputs, dict) and k in inputs)))
        for field in ("sessions", "symbols", "decision_dates", "cash", "market", "dividends"):
            if not isinstance(inputs[field], list):
                raise ValueError("daily_stock: inputs must be lists")
        sessions = inputs["sessions"]
        dates = [self._date(day) for day in sessions]
        if not dates or any(a >= b for a, b in zip(dates, dates[1:])):
            raise ValueError("daily_stock: sessions must be strictly increasing")
        settlement, excluded = self.settlement_calendar(inputs, sessions)
        known_sessions = set(sessions)      # every session is a canonical ISO string by now
        symbols = inputs["symbols"]
        if (not symbols or any(not isinstance(s, str) or not s for s in symbols)
                or len(set(symbols)) != len(symbols)):
            raise ValueError("daily_stock: invalid symbols")
        symbols = sorted(symbols)
        known_symbols = set(symbols)        # membership below is tested only for str values
        decisions = inputs["decision_dates"]
        if (any(not isinstance(d, str) or d not in known_sessions for d in decisions)
                or len(set(decisions)) != len(decisions)):
            raise ValueError("daily_stock: invalid decision dates")
        coverage = inputs["coverage"]
        self._schema(coverage, ("raw_prices", "dividends_complete", "corporate_actions"))
        if (coverage["raw_prices"] is not True or coverage["dividends_complete"] is not True
                or not (coverage["corporate_actions"] == "none"
                        or isinstance(coverage["corporate_actions"], list))):
            raise ValueError("daily_stock: unsupported or incomplete corporate actions")
        actions = {}
        unpriced_events = set()
        for event in ([] if coverage["corporate_actions"] == "none" else coverage["corporate_actions"]):
            self._schema(event, ("symbol", "date", "kind"))
            self._date(event["date"])
            if (not isinstance(event["symbol"], str) or event["symbol"] not in known_symbols
                    or event["date"] not in known_sessions
                    or not isinstance(event["kind"], str) or not event["kind"]
                    or event["symbol"] in actions.get(event["date"], [])):
                raise ValueError("daily_stock: invalid corporate action")
            actions.setdefault(event["date"], []).append(event["symbol"])
            if event["kind"] == "unsupported_action_no_anchor":
                unpriced_events.add((event["date"], event["symbol"]))
        cash = {}
        for row in inputs["cash"]:
            self._schema(row, ("date", "free_cash"))
            day = row["date"]
            self._date(day)
            if (day not in known_sessions or day in cash or not number_ok(row["free_cash"])
                    or row["free_cash"] < 0):
                raise ValueError("daily_stock: invalid cash grid")
            cash[day] = float(row["free_cash"])
        if set(cash) != set(sessions):
            raise ValueError("daily_stock: incomplete cash grid")
        market = {}
        explicit = self.params.get("explicit_availability", False)
        fields = (*self._MARKET_FIELDS, "signal_available", "price_available") if explicit else self._MARKET_FIELDS
        for row in inputs["market"]:
            reason_field = explicit and isinstance(row, dict) and "unavailable_signal_reasons" in row
            self._schema(row, (*fields, "unavailable_signal_reasons") if reason_field else fields)
            signal = row.get("signal_available", True)
            priced = row.get("price_available", True)
            delta = row["delta_sh"]
            if reason_field:
                reasons = row["unavailable_signal_reasons"]
                if (signal is not False or not isinstance(reasons, list) or not reasons
                        or any(r not in ("absent_held_quote", "zero_vendor_iv") for r in reasons)
                        or len(set(reasons)) != len(reasons)):
                    raise ValueError("daily_stock: invalid market signal reasons")
            day, symbol = row["date"], row["symbol"]
            self._date(day)
            known = self._date(row["known_at"])
            if (not isinstance(symbol, str) or day not in known_sessions or symbol not in known_symbols
                    or (day, symbol) in market or known > self._date(day)
                    or type(row["active"]) is not bool
                    or type(signal) is not bool or type(priced) is not bool
                    or (signal and (not number_ok(delta) or (not row["active"] and delta != 0)))
                    or (not signal and (delta is not None or not row["active"]))
                    or (priced and (not price_ok(row["execution_price"]) or not price_ok(row["close"])))
                    or (not priced and (row["execution_price"] is not None or row["close"] is not None))
                    or (explicit and priced == ((day, symbol) in unpriced_events))):
                raise ValueError("daily_stock: invalid market grid or late exposure")
            market[day, symbol] = dict(row)
        if len(market) != len(sessions)*len(symbols):
            raise ValueError("daily_stock: incomplete market grid")
        dividends, events, seen = {}, [], set()
        for row in inputs["dividends"]:
            self._schema(row, EVENT_FIELDS)
            symbol, ex_day, pay_day = row["symbol"], row["ex_date"], row["pay_date"]
            self._date(ex_day)
            deferred = pay_day is None and self.params.get("defer_unpaid_dividends", False)
            if not deferred:
                self._date(pay_day)
            if (not isinstance(symbol, str) or symbol not in known_symbols
                    or ex_day not in known_sessions
                    or (not deferred and pay_day not in known_sessions)
                    or (symbol, ex_day) in seen):
                raise ValueError("daily_stock: invalid dividend event")
            events.append(self._dividend_event(row))
            if explicit and (ex_day, symbol) in unpriced_events and row["amount"] != 0:
                raise ValueError("daily_stock: unavailable price conversion for dividend")
            seen.add((symbol, ex_day))
        for event in self._dividend_schedule(events, sessions).events:
            dividends.setdefault(event.ex_date, []).append(
                {field: getattr(event, field) for field in EVENT_FIELDS + ("known_at", "declaration_assumed")})
        for events in dividends.values():
            events.sort(key=lambda row: row["symbol"])
        return sessions, symbols, set(decisions), cash, market, dividends, settlement, actions, excluded

    @staticmethod
    def _dividend_event(row):
        """Validate one dividend row as a :class:`DividendEvent`, refusing in the hedge's words."""
        try:
            return DividendEvent.from_row(row)
        except ValueError as exc:
            raise ValueError("daily_stock: invalid dividend event") from exc

    @staticmethod
    def _dividend_schedule(events, sessions):
        """Order the events through the one :class:`DividendSchedule` validator."""
        try:
            return DividendSchedule(events, _HEDGE_DIVIDEND_POLICY, sessions=sessions)
        except ValueError as exc:
            raise ValueError("daily_stock: invalid dividend event") from exc

    def _cost(self, shares, price):
        """Use half the same-price round trip for one fill, with zero borrow."""
        if self._costs is None:     # built (and validated) by the first call, then reused: params never change
            self._costs = StaticDeltaHedge({
                "hedge_fee_per_share": self.params["fee_per_share"],
                "hedge_half_spread_bps": self.params["half_spread_bps"],
                "hedge_borrow_rate": 0.})
        result = self._costs.one_way_trade_cost(shares, price)
        if not math.isfinite(result):
            raise ValueError("daily_stock: nonfinite cost")
        return result

    def _fill(self, state, symbol, change, price, index, sessions, baseline, signal):
        """Apply one funded integer trade and schedule its principal settlement."""
        if not change:
            return
        due = _settlement_due(sessions, index, self.params["settlement_lag_sessions"],
                              state["non_settlement_dates"], "daily_stock")
        cost = self._cost(change, price)
        debit = cost+max(change, 0)*price
        if not math.isfinite(debit) or baseline+state["cash"] < debit:
            raise ValueError("daily_stock: insufficient settled cash")
        state["cash"] -= debit
        state["costs"] += cost
        state["shares"][symbol] += change
        if change < 0:
            state["pending"].append({"kind": "sale", "due": due,
                                     "amount": -change*price})
        state["trades"].append({"date": sessions[index], "signal_date": signal,
                                "symbol": symbol, "shares": change,
                                "execution_price": price, "cost_usd": cost,
                                "settlement_date": due})

    def _target(self, row):
        """Return the integer target, or None when the close signal is absent."""
        delta = row["delta_sh"]
        return None if delta is None else math.floor(max(0., -self.params["ratio"]*delta))

    def _rebalance(self, state, index, sessions, symbols, market, baseline):
        """Sell toward prior-close targets, then buy within cash and risk caps."""
        day, prior = sessions[index], sessions[index-1]
        targets = {s: self._target(market[prior, s]) for s in symbols}
        prices = {s: market[day, s]["execution_price"] for s in symbols}
        candidates = [s for s in symbols if targets[s] is not None and prices[s] is not None]
        for symbol in candidates:
            change = min(0, targets[symbol]-state["shares"][symbol])
            self._fill(state, symbol, change, prices[symbol], index, sessions, baseline, prior)
        gross = None                # re-summed only after a fill: the same fsum of the same terms
        for symbol in candidates:
            held = state["shares"][symbol]
            price = prices[symbol]
            if gross is None:
                gross = math.fsum(state["shares"][s]*prices[s] for s in symbols if state["shares"][s])
            available = baseline+state["cash"]
            per_share = price+self._cost(1, price)
            name_room = max(0, math.floor(self.params["name_cap_usd"]/price)-held)
            gross_room = math.floor(max(0., self.params["gross_cap_usd"]-gross)/price)
            cash_room = math.floor(available/per_share)
            change = max(0, min(targets[symbol]-held, name_room, gross_room, cash_room))
            if change:
                self._fill(state, symbol, change, price, index, sessions, baseline, prior)
                gross = None

    def run(self, ctx, inputs):
        """Return deterministic stock trades, daily accounts and final inventory.

        Parameters
        ----------
        ctx : NodeContext
            Unused execution context; this node performs no file I/O.
        inputs : dict
            Complete session, market, funding and dividend records described above.

        Returns
        -------
        dict
            Trades, daily accounts and summary; all NAV is incremental sleeve NAV.

        Raises
        ------
        ValueError
            Incomplete or unsupported inputs, cash debt or incomplete settlement.
        """
        sessions, symbols, decisions, cash, market, dividends, settlement, actions, excluded = self._intake(inputs)
        state = {"cash": 0., "shares": dict.fromkeys(symbols, 0), "pending": [],
                 "costs": 0., "capital": 0., "dividends": 0., "trades": [],
                 "non_settlement_dates": excluded}
        daily = []
        explicit = self.params.get("explicit_availability", False)
        unavailable_signals, suppressed_opens, unavailable_prices = [], [], []
        for index, day in enumerate(sessions):
            prior = sessions[index-1] if index else None
            for symbol in actions.get(day, []):
                prior_active = index > 0 and market[sessions[index-1], symbol]["active"]
                if state["shares"][symbol] or prior_active or market[day, symbol]["active"]:
                    raise ValueError("daily_stock: unsupported corporate action exposure")
                if not market[day, symbol].get("price_available", True):
                    if prior and day not in decisions and self._target(market[prior, symbol]):
                        raise ValueError("daily_stock: unavailable execution price for candidate trade")
                    unavailable_prices.append({"date": day, "symbol": symbol,
                                               "reason": "unsupported_action_no_anchor"})
            if explicit:
                for symbol in symbols:
                    if not market[day, symbol]["signal_available"]:
                        for reason in market[day, symbol].get("unavailable_signal_reasons", ("absent_held_quote",)):
                            unavailable_signals.append({"date": day, "symbol": symbol, "reason": reason})
                    if prior and not market[prior, symbol]["signal_available"]:
                        suppressed_opens.append({"date": day, "symbol": symbol, "signal_date": prior,
                                                 "reason": "scheduled_no_trade" if day in decisions
                                                 else "absent_prior_close_signal",
                                                 **({"signal_reasons": market[prior, symbol]["unavailable_signal_reasons"]}
                                                    if "unavailable_signal_reasons" in market[prior, symbol]
                                                    else {})})
            for event in dividends.get(day, []):
                amount = state["shares"][event["symbol"]]*event["amount"]
                state["pending"].append({"kind": "dividend", "due": event["pay_date"],
                                         "amount": amount})
                state["dividends"] += amount
            state["cash"] += math.fsum(p["amount"] for p in state["pending"] if p["due"] == day)
            state["pending"] = [p for p in state["pending"] if p["due"] != day]
            if index:
                prior = sessions[index-1]
                elapsed = (self._date(day)-self._date(prior)).days
                prior_value = math.fsum(state["shares"][s]*market[prior, s]["close"]
                                        for s in symbols if state["shares"][s])
                charge = prior_value*self.params["capital_charge_rate"]*elapsed/DAYS_PER_YEAR
                state["cash"] -= charge
                state["capital"] += charge
            if not math.isfinite(state["cash"]) or cash[day]+state["cash"] < 0:
                raise ValueError("daily_stock: insufficient settled cash")
            if index and day not in decisions:
                self._rebalance(state, index, settlement, symbols, market, cash[day])
            values = {s: state["shares"][s]*market[day, s]["close"]
                      if state["shares"][s] else 0. for s in symbols}
            gross = math.fsum(values.values())
            sales = math.fsum(p["amount"] for p in state["pending"] if p["kind"] == "sale")
            dividend_due = math.fsum(p["amount"] for p in state["pending"] if p["kind"] == "dividend")
            nav = state["cash"]+gross+sales+dividend_due
            if not all(math.isfinite(v) for v in (gross, sales, dividend_due, nav)):
                raise ValueError("daily_stock: nonfinite account")
            daily.append({"date": day, "stock_cash": state["cash"],
                          "available_cash": cash[day]+state["cash"], "sale_receivables": sales,
                          "dividend_receivables": dividend_due, "inventory_usd": gross,
                          "stock_pnl_usd": nav, "shares": dict(state["shares"]),
                          "residual_delta_sh": {s: (None if market[day, s]["delta_sh"] is None
                                                   else market[day, s]["delta_sh"]+state["shares"][s])
                                                for s in symbols},
                          "name_cap_breaches": [s for s in symbols if values[s] > self.params["name_cap_usd"]],
                          "gross_cap_breach": gross > self.params["gross_cap_usd"]})
        return {"trades": state["trades"], "daily": daily,
                "summary": {"stock_pnl_usd": daily[-1]["stock_pnl_usd"],
                            "trade_costs_usd": state["costs"], "capital_charge_usd": state["capital"],
                            "dividend_income_usd": state["dividends"], "borrow_cost_usd": 0.,
                            "open_shares": dict(state["shares"]),
                            "sale_receivables": daily[-1]["sale_receivables"],
                            "dividend_receivables": daily[-1]["dividend_receivables"],
                            **({"dividend_declarations_assumed": sorted(
                                [{"symbol": e["symbol"], "ex_date": e["ex_date"],
                                  "known_at": e["known_at"]}
                                 for events in dividends.values() for e in events
                                 if e["declaration_assumed"]],
                                key=lambda r: (r["ex_date"], r["symbol"]))}
                               if any(dividends.values()) else {}),
                            "params": dict(self.params),
                            **({"availability": {
                                "unavailable_close_signals": unavailable_signals,
                                "suppressed_opens": suppressed_opens,
                                "unavailable_prices": unavailable_prices,
                                "cash_allocation": ("Other names use alphabetical cash and caps. "
                                                    "Skipped orders reserve no cash, so other fills can change."),
                            }} if explicit else {}),
                            "meaning": "incremental marked stock sleeve; economic benefit unproven"}}
