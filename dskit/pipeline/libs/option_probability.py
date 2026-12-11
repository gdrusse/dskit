"""The tier-2 option-probability pack (ADR-0342 amendment 1, item 1). RED skeleton: behaviour not built yet."""

from dskit.pipeline.libs.parquet import ParquetStreamRows

__all__ = ["Black76Columns", "NODE_KINDS", "OptionProbabilityColumns", "SmileSlope"]

#: Wiring is by import path; this pack registers no kind.
NODE_KINDS = ()


class Black76Columns:
    """RED skeleton."""

    @staticmethod
    def problems(year_days, vol_bounds, steps, price_margin):
        """RED skeleton."""
        return []

    def __init__(self, year_days, vol_bounds, steps, price_margin):
        self.year_days = year_days

    def years(self, days):
        """RED skeleton."""
        return days * 0

    def log_moneyness(self, spot, growth, strike):
        """RED skeleton."""
        return spot * 0

    def d2(self, vol, spot, growth, strike, days):
        """RED skeleton."""
        return vol * 0

    def implied_vol(self, call, price, spot, growth, strike, days):
        """RED skeleton."""
        return price * 0

    def itm_probability(self, call, vol, spot, growth, strike, days):
        """RED skeleton."""
        return vol * 0


class SmileSlope:
    """RED skeleton."""

    @staticmethod
    def problems(min_chain, min_spread, clip):
        """RED skeleton."""
        return []

    def __init__(self, min_chain, min_spread, clip):
        self.clip = clip

    def slopes(self, groups, log_moneyness, vol):
        """RED skeleton."""
        return vol * 0

    def probability(self, call, d2, years, slope, flat):
        """RED skeleton."""
        return flat * 0, call

    def logit(self, probability):
        """RED skeleton."""
        return probability * 0


class OptionProbabilityColumns(ParquetStreamRows):
    """RED skeleton."""

    role = "data"
    outputs = ("directory", "manifest")
    _PARAMS = ParquetStreamRows._PARAMS

    def _output_identity(self, snapshots):
        return ""

    def run(self, ctx, inputs):
        """RED skeleton."""
        return {"directory": "", "manifest": {}}
