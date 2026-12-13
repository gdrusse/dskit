# A wide search over cell selections: grid and judging stated before the runs

## Question

Is there a way of choosing cells (significance cutoff, population of stocks, type,
moneyness, days to expiry, side, weighting) that earns more than cash on capital in the
year after the choice? The owner asked on 2026-12-13 for a wide search over cutoffs,
populations and return patterns. This changes the earlier limit "no tuning on
2018-2023" for cell selection only; Path A0012 is not changed by this note.

## Why the rules are fixed first

A search over thousands of selections always finds one that looks good. So the grid is
finite and written here, the winner is picked by a procedure that only uses earlier
years, and the best of the grid is judged against the whole grid, not alone.

## What was already seen (disclosure)

The default selection (sell side, cutoff 0.10, all stocks) on every year 2018-2023, and
many splits of 2020-2022, in the four earlier notes of this folder. Every year through
2023 has been looked at. A survivor of this search is a lead for one test on the sealed
2024-2025, nothing more.

## Common definitions

- Years scored: 2020, 2021, 2022, 2023, each with that year's cell test
  (`stage1-json/w<Y>/cell-tests.jsonl`, which uses only expiries before the year).
- Rows: dataset `ml-dataset-itm v20261211`, all rows of the year whose (stock, cell)
  is in that year's cell test, flagged or not; cell = `type|db|zb`. Quote date and
  expiry before 2024-01-01, bound at the read. Snapshot rows only, picked with the
  copula's one calendar of sessions. Nothing is filled.
- Sell side: profit `bid * growth - payoff`; capital put `strike`, call `spot`.
  Buy side: profit `payoff - ask * growth`, `ask = 2 * mid - bid`; capital
  `ask * growth`.
- Rate per quarter by quote date: `R = sum(profit) / sum(capital * days / 91.25)`;
  cash the same with `profit = capital * (growth - 1)`; excess = R minus cash.
- Weighting: `row`, one option per row; `stock`, every stock in a snapshot gets the
  same capital (each row's profit, capital and cash are divided by the stock's summed
  capital in that snapshot before summing).
- Population measures per stock, from the dataset rows of the calendar year before:
  median `spot`; median `vl_log_dollar_volume`; median `b76_iv` on rows with
  `zb == 0.25`. Thirds are cut across the stocks in that year's cell test. A stock
  without rows in the year before is in no third and is counted.

## The grid (5,292 selections)

- Side (2): sell; buy. Each side uses its own test rows (`value_field`).
- Cutoff (7), on that side's test: all tested cells; Benjamini-Hochberg adjusted p at
  or below 0.10; 0.01; 0.001; `t` at or above 4; top tenth of cells by `t`; top tenth
  by `mean`.
- Type (3): puts; calls; both.
- Moneyness (3): all; `zb` at or below 1.25; `zb` at or above 1.75.
- Days (3): all; ranges 8-14 and 15-21; ranges 22-35 and 36-60.
- Population (7): all; top third and bottom third by price; by dollar volume; by
  implied volatility.
- Weighting (2): row; stock.

A selection is usable in a year when it has at least 1,000 entries and 20 stocks.

## Judging

1. **The picker (the test).** For target year 2022, rank the selections usable in
   both 2020 and 2021 by their mean excess over the eight quarters of 2020-2021; take
   the ten best; score their equal-weight average excess in each quarter of 2022. For
   2023, the same with the twelve quarters of 2020-2022. The eight quarterly values of
   2022-2023 go to `dskit.pipeline.stats.sign_flip_test`, two-sided. The picker is a
   **lead** when the mean is above 0 with p at or below 0.10. Reported beside it, as
   description: the single best instead of the ten; ranking by mean over standard
   deviation instead of mean.
2. **The whole grid (description with a bar for many attempts).** For selections usable
   in all four years: the share with mean excess above 0 over the 16 quarters; the best
   by `t`; and its family-wise p from the exact joint sign-flip of the 16 quarters (all
   65,536 sign patterns, the largest `t` over all selections under each).
3. **Carry-over curve (description).** Per year, the sell-side cells sorted into tenths
   by in-sample `t`; next-year excess per tenth (row weighting, all stocks); and the
   rank correlation between a cell's in-sample `t` and its own next-year rate, per year.
   The same for the buy side.
4. **Main effects (description).** Mean excess over 16 quarters for each level of each
   dimension, with the other dimensions at: sell, cutoff 0.10, both types, all
   moneyness, all days, all stocks, row weighting.

## Sources

- Earlier notes in this folder; cell tests under
  `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/`.
