# ITM classifier against the market's own probability, 2020 to 2023

Run of 7 December 2026 by Claude Opus 5.5 for Russell. Follows the memo
`2026-12-07-itm-classifier-yearly-2020-2023.md`, on the same scored rows.

## TL;DR

On the flagged cells, the option price says an option finishes in the money
more often than it does, and the classifier is closer: it beats the market
clearly in 2023 and on calls in most years. It loses to the market in 2022,
when the market's put probabilities were right and the model's too low. Largest
caveat: the market probability is risk-neutral, so part of its excess is the
premium that made these cells sell-side flags in the first place.

## What was compared

For every scored row of the four yearly runs (3,190,191 rows), two
probabilities of finishing in the money:

- **Model:** the frozen classifier's prediction, unchanged.
- **Market:** the Black-76 probability at the option's mid quote:
  `sigma` from `black76_implied_vol` (dskit `option_pricing`), forward
  `F = spot × growth`, `t` calendar days / 365; `p = N(d2)` for a call and
  `N(-d2)` for a put, `d2 = ln(F/K)/(sigma√t) − sigma√t/2`.

Both are scored on the same rows with log loss and Brier score. The difference
(model minus market, negative = model better) is averaged per row, and its
standard error is clustered by expiry week; `t` is their ratio. Five 2020 rows
whose mid could not be inverted are left out of both scores; nothing is filled.

Every scored row was matched back to the dataset by rebuilding the panel's row
order and checked: label, quote day, expiry, option type and `z` equal on every
row, and the rebuilt row count equals the panel's 79,226,963.

## Result per year

| Year | Rows | ITM rate | Model mean | Market mean | Log loss model | Log loss market | Diff | t | Brier t | AUC model | AUC market |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2020 | 1,363,332 | 9.06% | 9.95% | 15.45% | 0.2874 | 0.3066 | −0.0192 | −1.3 | −3.3 | 0.715 | 0.687 |
| 2021 | 542,583 | 13.23% | 10.40% | 15.96% | 0.3189 | 0.3078 | +0.0111 | +0.5 | +0.8 | 0.814 | 0.836 |
| 2022 | 696,430 | 14.33% | 8.80% | 13.80% | 0.3296 | 0.3049 | +0.0247 | +2.2 | +2.7 | 0.842 | 0.854 |
| 2023 | 587,841 | 5.54% | 5.79% | 7.80% | 0.1739 | 0.1822 | −0.0083 | −5.0 | −6.0 | 0.821 | 0.807 |

51 to 59 expiry weeks per year.

**Reading it.**

- **The market overstates the in-the-money chance** in 2020, 2021 and 2023,
  by 6.4, 2.7 and 2.3 points on average. That is what a sell-side flag means:
  the buyer paid for more than happened.
- **2023:** the model beats the market on both scores (t −5.0 and −6.0) and
  ranks slightly better.
- **2020:** the model is better on Brier (t −3.3) and ranks better; on log loss
  the gain is the same sign but not distinguishable from zero (t −1.3).
- **2021:** a tie. The market ranks slightly better.
- **2022:** the market wins (t +2.2 log loss, +2.7 Brier). Its put
  probabilities (18.4%) were close to what happened (20.2%); the model's were
  11.3%.

## By option type

| Year | Type | ITM rate | Model | Market | Log loss diff | t |
|---|---|---|---|---|---|---|
| 2020 | call | 7.63% | 7.26% | 7.49% | −0.0090 | −5.4 |
| 2020 | put | 9.28% | 10.36% | 16.66% | −0.0208 | −1.2 |
| 2021 | call | 1.82% | 2.43% | 4.12% | −0.0114 | −9.3 |
| 2021 | put | 16.15% | 12.44% | 19.00% | +0.0169 | +0.6 |
| 2022 | call | 1.32% | 3.22% | 3.58% | −0.0041 | −4.2 |
| 2022 | put | 20.21% | 11.33% | 18.42% | +0.0377 | +2.3 |
| 2023 | call | 6.12% | 5.30% | 6.46% | +0.0005 | +0.2 |
| 2023 | put | 4.66% | 6.53% | 9.82% | −0.0214 | −9.4 |

The model beats the market on calls in 2020 to 2022 and on puts in 2023. Its
losses are on puts in the falling markets of 2021 and 2022, and they grow with
days to expiry: in 2022 the gap is +0.002 at 8-14 days and +0.063 at 36-60
days (`market-benchmark.csv` has every bucket).

## What this does not show

- **No trading result.** Beating the market's probability is not a profit:
  the comparison ignores the spread, sizing and the payoff size.
- **The market probability is approximate.** Black-76 `N(d2)` ignores the
  slope of the smile across strikes (the exact probability also needs
  `dσ/dK`), and the forward has no dividend term. Both shift the market number
  by an amount not measured here.
- **Risk-neutral, not real-world.** The market number includes the premium for
  bearing crash risk; the model's does not. On cells chosen because sellers
  earned that premium, the market is expected to lose on average.
- Rows are not independent; the expiry week is the unit of the standard error.

## Reproducibility

- Script: `docs/memos/data/2026-12-07-itm-walkforward/market_benchmark.py`
  (`python market_benchmark.py OUT_DIR`, with `PYTHONPATH` on the repo; run
  through `storage_guard.py run`).
- Inputs: the four yearly runs under
  `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/w<YEAR>/`,
  dataset `ml-dataset-itm v20261207`, panel `84b3414c...` on D:. Every read
  is bounded to dates before 2024-01-01.
- Outputs: `.../v20261207/market-benchmark/rows.parquet` (one row per scored
  option with both probabilities) and `market-benchmark.csv`, copied to
  `docs/memos/data/2026-12-07-itm-walkforward/market-benchmark.csv`.
- Checks: the model's log loss per year equals the run's reported value;
  the row matching checks above. Not performed: an independent review.

## Handoff

Complete. Nothing further is authorized. The 2021-2022 put shortfall is now
measured against the market as well as against outcomes: the market had it
right in 2022.
