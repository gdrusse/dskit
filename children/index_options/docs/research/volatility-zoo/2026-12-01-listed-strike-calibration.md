## Question

Where, if anywhere, is the market's option-implied distribution miscalibrated at actual listed strikes for the 32 names, 2017-2023, and does any miscalibration survive the bid-ask spread?

## Finding

At mid prices the only miscalibration that is stable across years is in the upside tail: large up moves (z >= +1.25) happen 1.3-2.7 probability points more often than adjacent-strike prices imply (t 4-5.6, same sign in 6-7 of 7 years, every DTE, IV, skew and cost tercile, 28 of 32 names), strongest in the period's biggest winners (ISRG, AVGO, CMG, TSLA, BA, NVDA) and absent in laggards (NEM, FDX, CHTR, UAL), which points partly to survivorship in the name list. The centre (3-5 points finished higher than priced) flips in 2018 and 2022; the downside tail is calibrated (t about 1).

After the spread, on single options in percent of spot: selling out-of-the-money puts at the bid earns about zero overall (z -2.75 to -1.25: 0.00 to +0.05%, t about 0); buying calls at the ask is positive near the money but not significant (+0.4 to +0.6%, t about 2, 5 of 7 years) and zero or negative in the upside wing (costs eat the tail underpricing); 0.5-z-wide verticals lose at both bid and ask in every bin. Two kinds of cells pass the pre-registered rule (edge > 0, t >= 3, >= 6 of 7 years): (1) selling near-the-money puts in the widest-spread tercile (+0.5% at z -0.75, t 3.4; +1.1% at z -0.25, t 4.1), possibly a liquidity premium or an artifact of stale end-of-day quotes against the underlying close; (2) name-specific put selling in NOW, TSLA, AAPL, GILD, MU, AMZN, AVGO (t up to 10.9, 7 of 7 years), mostly names that rose strongly over the window (survivorship suspect), GILD the exception.

Not yet confirmed: whether end-of-day option quotes and the underlying price are synchronous (stale quotes would create the wide-spread effect); survivorship (a broader, validated universe); out of sample (the sealed 2024-2025 holdout, opened only by the owner); American exercise ignored.

## Evidence

Rows: 327,488 market-eligible rows (zoo/scores/s1-i0-la rows: fold 1 fit 2017-2018, fold 1 val 2019, folds 2-5 val 2020-2023); terminal return = y x reference_scale, checked equal to log(close at expiry / spot) on the archive's split-adjusted prices. Chains: theta-exact-expiry archive (manifest 9d0df128...), valid quotes by quotes_valid. Study 1 (listed_strike_calibration.py): 25.3 million adjacent-strike verticals, probabilities = payoff / strike gap. Study 2 (single_option_costs.py): single options and 0.5-z-wide verticals, edges in percent of spot. Prices carried to expiry at approximate annual 3-month T-bill rates. Per row and z bin averaged; SE clustered by quote month. Pre-registered rule and cuts in each script's docstring. Scripts, tables and outputs: /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/ (table-*.csv, cost-table-*.csv, candidates.csv, cost-candidates.csv, run.out, cost.out). Adjacent-strike verticals cannot test costs (two spreads on a narrow gap cost 30-100 probability points), hence study 2.

## Sources

Internal data only. Context: A1648, A1649 and the 2026-12-01 knot-level calibration audit.
