# End-of-day index momentum when dealer gamma is negative: results

## Question

Rules: `2026-12-14-gamma-momentum-prestatement.md` (approved before the pull). Does the
15:30-to-close SPX momentum rule, traded only when dealer gamma G < 0, earn more than
nothing net of 1 bp on 2016Q1-2017Q4 and 2023Q1-Q4?

## Finding

**No lead: mean -0.00097 a quarter, sign-flip p 0.51, 2 of 12 quarters positive, 120
trades. The lane closes; the recommendation is to hold the index (rule).**

| Quarter | 2016Q1-Q4 | 2017Q1 | 2017Q2 | 2017Q3 | 2017Q4 | 2023Q1 | 2023Q2 | 2023Q3 | 2023Q4 |
|---|---|---|---|---|---|---|---|---|---|
| Net value | 0 (no G) | -0.004803 | -0.004402 | -0.003012 | -0.000931 | -0.001559 | +0.002517 | +0.010228 | -0.009688 |
| Trades | 0 | 5 | 12 | 13 | 1 | 30 | 8 | 31 | 20 |

Lane A (export parquet), lane B (raw onboarding payloads) and the lead's recompute
from raw rows give the same 12 values to six decimals. On the 8 quarters with data:
mean -0.00146, p 0.51. Costs 0.5 bp: -0.00047, p 0.73; 2 bp: -0.00197, p 0.18.

## Data gaps (from the vendor, not the rule)

- ThetaData has no greeks for any 2016 SPX/SPXW EOD row (open interest present), so
  the four 2016 quarters have no G and enter as 0. The judged set is in effect 2017 and
  2023; 2016 cannot be judged from this vendor.
- Greeks are missing (iv_error 100, zero bids) from 2020-08 to 2021-12; the four alarmed
  acquisitions (bed0efa8, 28454e34, f398ba21, ab81e555) are excluded, so 2020Q2-2022Q1
  has no G. None is in a judged quarter.
- Open interest is null on about 30-40% of 2017 rows; G is a partial sum there (judged
  days: share of OI with valid gamma mean 0.96, min 0.69).
- No quotes on 2019-05-14 (vendor 400 on the whole-chain request; pull split around it)
  and 2019-08-28; both dropped with the next day's missing F(t-1).
- iv_error 100 rows on judged t-1 days: 3,767 of about 8.5M; adding them back flips G's
  sign on 0 judged days.

## Description only (not judged)

- G < 0, 2018-2022 (12 quarters with G): +0.0045, p 0.38, 8 of 12; 2022 carries it
  (+0.050 over 97 trades).
- G >= 0 days lose: 2018-2022 -0.0048, p 0.07; all years -0.0064, p 0.002, 5 of 20.
- Unconditional in the judged windows: -0.0069 a quarter, p 0.008, 0 of 8 positive.
- Share of days with G < 0: 31.7% overall, 24.2% in the judged windows.
- The two forwards often use different expiries (402 of 496 judged days), so r1 carries
  a small carry step; kept as stated.

## Evidence

Scratch (not kept): lane A `gmA/`, lane B `gmB/`, lead `gmL/recompute.py`. Data:
catalog asset `index_options:raw:theta-spx-gamma-momentum:v20261214`.
