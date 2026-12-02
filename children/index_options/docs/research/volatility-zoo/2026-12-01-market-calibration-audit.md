## Question

Where is the market's own option-implied distribution miscalibrated, by strike level (put and call side), year, DTE, implied-vol level, skew, bid-ask spread and stock, 2017-2023, and is any pattern stable enough to be an edge?

## Finding

The market's probabilities have one consistent miscalibration, and it is direction: outcomes finish higher than priced (realised share below z minus market probability: about -4 to -6 percentage points near the money, -1 to -2 in the upper wing), with the same sign in 5 of 7 years; 2018 and 2022 reverse. Raw and centre-neutral curves look the same. This is the equity and downside-risk premium plus the bull run of these names, and it is what the zoo models learned (A1656, A1657).

- Lower tail (z <= -1.5): the market overstates large drops by 1-2 points on average, but the sign flips in 2018, 2020 and 2022; consistent (6-7 of 7 years, |t| >= 3) only for a few names (NOW t about -9 at z = -2.5, GILD, AAPL, GOOGL).
- Bid-ask spread: the top tercile (thresholds from 2017-2019) is miscalibrated about twice as much (t about -6 at z = +0.5 to +2, same sign in 6-7 of 7 years); the bottom tercile is nearly calibrated (t about -1 to -2). Either a liquidity premium (tradeable only near mid) or an artifact of building the curve from wide quotes; to be checked before use.
- High put skew: upside underpriced (t about -4, 6-7 of 7 years), the same premium.
- DTE and implied-vol level: the same bullish pattern in every bucket; no direction-free volatility pattern.
- 86 bucket-strike cells met the pre-registered rule (same sign in >= 6 of 7 years and |t| >= 3); almost all are the bullish direction near or above the money, many on single strong performers (NOW, AAPL, AVGO, ISRG).
- Caveat: if the locked 32 names were chosen with hindsight, part of the upward drift is survivorship.

## Evidence

Rows: zoo/scores/s1-i0-la/rows.parquet (market curves are identical in every cell), fold 1 fit (2017-2018, unsampled) and val (2019), folds 2-5 val (2020-2023): 327,488 market-eligible rows. Bucket columns joined from the v20261128 panel (chain_log_atm_iv, chain_log_skew25, chain_log_rel_spread) through DateBoundedParquet with quote and settlement dates bounded before 2024-01-01; join rate 1.0. Error = realised share of y <= z minus mean market F(z), in percentage points, at z = -2.5 to 2.5; SE clustered by quote month; centre-neutral via GridCDFMethod.centre_neutral. Rule and buckets fixed before results were read. Script and full output: session scratchpad calib_audit.py and calib_audit.out (19 s, 1.3 GB peak).

Overall (raw market, pp, t): z -2.5 -0.75 (-1.3); -1.5 -1.70 (-1.7); -0.5 -3.87 (-2.3); 0 -5.80 (-3.2); +0.5 -5.72 (-3.9); +1 -4.29 (-4.3); +1.5 -2.45 (-3.9); +2 -1.24 (-3.3); +2.5 -0.46 (-2.0). At z = 0 by year 2017-2023: -14.9, +3.4, -9.2, -12.6, -6.8, +5.6, -5.8.

Not done: listed-strike (rather than knot) calibration; whether the spread effect survives building the curve from tighter quotes; how the locked name list was chosen.

## Sources

Internal data only (rows and panel above). Context: A1656 (zoo edge is a skew bet), A1657 (avenue confirmation and test drafts).
