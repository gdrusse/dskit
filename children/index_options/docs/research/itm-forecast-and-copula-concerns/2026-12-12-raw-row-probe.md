# Raw-row probe of the forecast, the copula and the flagged cells

## Question

Are the accepted forecast (Path A0015) and the copula scenarios (Path A0014) good
enough to size positions, and is there another angle? The owner asked for a look at
the rows themselves, not the memos (2026-12-12).

## Method

Four Claude Fable 5.2 investigators, each with a neutral question and no access to
memos, notes or earlier conclusions. The lead (Claude Fable 5.2) recomputed each
headline number from the rows. Everything is in-sample and exploratory on 2018-2023
(the forecast lane on 2018-2022 only; no forecast-against-market score on 2023).
Every pattern below is a hypothesis.

## Finding

**Forecast (4,772,455 scored rows, 20 quarters 2018-2022).**

- Most of the error is one shift per quarter that follows the market's direction. The
  mean put residual is positive only in the five down quarters (2020Q1 +0.160,
  2021Q4 +0.105, 2022Q1 to Q3 +0.081, +0.059, +0.036) and negative in the other fifteen.
- Puts: the forecast equals the smile on every row. The call gain over the flat market
  sits in far out-of-the-money calls (zb at or above 1.5: mean -0.0074, better in 12 of
  12 quarters 2020-2022, 414,363 rows). On the other calls it is level (-0.0001, 5 of
  12, 88,392 rows), and nearest the money it is worse.
- 32% of calls have a quote wider than their own mid. The call gain may be a correction
  of a poor mid price. Not tested.
- Possible defect: DWDP calls 2019Q2, 719 rows, 0.7% in the money against 0.219
  predicted, mean spot 37.7 against mean final price 31.6 (looks like an unadjusted
  spin-off).

**Dependence (daily closes, 24 quarters 2018-2023).**

- Average pairwise correlation per quarter runs 0.119 to 0.577 (mean 0.275, sd 0.108).
  The fitted estimate stayed between 0.16 and 0.30.
- Nothing known beforehand predicts it at quarterly grain (trailing correlation,
  trailing volatility, implied volatility: r 0.1 to 0.25, n 24; about 0.4 monthly,
  n 72). Nothing warned of 2020Q1.
- Daily correlation misstates the horizon: 2021-2023, 0.273 at 1 day against 0.218 at
  42 days; 2020, 0.408 against 0.576. The draws use the daily matrix at every horizon.
- Joint lower tail over joint upper tail at 5%: 1.17 at 1 day, 1.58 at 10 days, 1.43
  at 42 days (396 stocks). The t and Gaussian copulas are symmetric.
- Not recomputed by the lead: shrinkage 0 wins on a pair-only score while the raw
  matrix has up to 107 negative eigenvalues; the chosen degrees of freedom fall once
  2020Q1 enters training.

**Simulated against realized (663 snapshots, 16 quarters 2020-2023).**

- Count variance ratio, t arm: 1.50 overall, 0.85 without 2020Q1, 6.85 in 2020Q1.
  Pairs: 5.0, 0.34, 41.6. The spread is the same in every state.
- All 8 breaches of the t 99% count level are in 2020Q1; the largest ratio elsewhere is
  0.97. Worst snapshot (session 2020-02-14, expiry 2020-03-20): 513 in the money
  against a 99% level of 305 and a maximum of 496 over 10,000 scenarios.
- Input probabilities overstate: 29,752 realized against 36,998 expected (0.80; by
  year 0.68, 0.89, 1.00, 0.75).
- Loss (rebuilt from the saved draws; matches the run's loss CRPS): 7 breaches of the t
  99% level per snapshot, all 2020Q1, worst 3.77 times. Per quarter book no breach
  (realized at most 0.30 of the 99% level), because one draw per stock serves every
  expiry of the year.
- A model-free level, "every put finishes in the money at 90th-percentile depth", was
  breached once, by 1.13 times.

**Selling every flagged row (bid, held to expiry, one share per row).**

| Slice | Rows | Payoff / premium at bid |
|---|---|---|
| 2018, 2019 (the years that chose the cells) | 1,057,906; 1,117,745 | 0.42; 0.25 |
| 2020 | 1,358,832 | 0.93 (2020Q1 alone 4.05) |
| 2021 | 541,878 | 1.20 |
| 2022 | 696,096 | 1.61 |
| 2020-2022 | 2,596,806 | 1.18 (0.96 at mid; 0.90 without 2020Q1) |

- Profitable in 7 of 12 quarters; about 93% of rows win. Puts are 98% of premium.
  Weighting by 1/spot gives 1.22, so it is not only expensive names.
- Puts by state at the quote date: market-wide implied volatility, lowest fifth of days
  2.83 against highest 0.43; stock 5-day realized volatility, 1.49 against 0.65 (high
  better in 11 of 12 quarters). Leans on 2020.
- Calls lose where the quote is wide (3.84 against 0.75; 11 of 12 quarters).
- Stricter cells (Benjamini-Hochberg adjusted p; the test runs at 0.10): at or below
  0.001, 1.07; 0.001 to 0.01, 1.21; 0.01 to 0.05, 1.20; 0.05 to 0.10, 1.31. Strictest
  beats loosest in 9 of 12 quarters; without 2020Q1 0.56 against 1.14. It does not
  avoid 2020Q1 (4.54) or 2022 (1.48).

## Reading

Further forecast or copula tuning will not make either trustworthy for sizing: the
dominant error is the market's direction and the crash exceeded every scenario. Size
from a worst-case rule, use the copula to rank and diversify, and first test on unseen
rows whether any stated selection of cells earns on capital.

## Sources

- Predictions: `/home/russell/data/index_options/runs/itm-forecast/v20261211/w<Y>/runs/*/artifacts/forecast/predictions.parquet`
- Dataset: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261211/`
- Daily closes: `/home/russell/data/index_options/derived/daily-closes/v20261208/`
- Copula runs: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/` and `v20261212-trailing/`
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/cell-tests.jsonl`
- Scripts (scratch, not kept): the investigators' and the lead's checks under the session scratchpad `probe/`.
