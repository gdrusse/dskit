# Four ways to trade the flagged cells, on capital: rules stated before the runs

## Question

Does any simple way of trading the flagged cells earn more than cash on the capital it
ties up, and is an optimizer worth designing? The owner asked for this screen on
2026-12-13. Every rule, measure and bar is fixed here before any run. Nothing may be
changed after a result is seen; a change is a new note.

## What was already seen (disclosure)

- Selling every flagged row unhedged, per share: payoff over premium by year and quarter
  2018-2023, and by many splits on 2020-2022 (`2026-12-12-raw-row-probe.md`,
  `2026-12-13-controlled-tests-results.md`).
- Not seen: any spread, any hedge, any exit rule, any figure on capital, any split of
  calls by forecast against market in profit terms.
- This is a screen on years that have all been looked at. A survivor is a lead, to be
  built in the pipeline and tested once on the sealed 2024-2025.

## Common definitions

- Data: dataset `ml-dataset-itm v20261211`; quote date and expiry before 2024-01-01,
  bound at the read. The 17 excluded stocks are absent. Nothing is filled; a row that
  lacks what a book needs is dropped from that book and counted.
- Entries: snapshot rows only. Per stock expiry and days-to-expiry range (8-14, 15-21,
  22-35, 36-60), the first session at or after expiry minus the range's upper bound,
  kept when days to expiry is above the lower bound (the copula's picker). Flag
  `in_cells_<Y>` of the quote year; 2018 and 2019 use `in_cells_2020`.
- Prices: sell at `bid`, buy at `ask = 2 * mid - bid`. `growth` multiplies a premium
  received or paid at entry. One option per row.
- Capital per row: put, `strike`; call, `spot`; put spread, the two strikes' difference.
- Rate per quarter, by quote date: `R = sum(profit) / sum(capital * days / 91.25)`,
  `days` = calendar days from quote to expiry. Cash: the same with
  `profit = capital * (growth - 1)`. Excess = R minus cash. One value per quarter.
- Judged on 2020Q1-2023Q4 (16 quarters; the cells were chosen on earlier years).
  2018-2019 are reported beside them as description.
- Test: `dskit.pipeline.stats.sign_flip_test`, two-sided, on the per-quarter values.
- Always reported: R and cash per quarter, the worst quarter, the largest fall of the
  cumulated sum of R, the number of entries, dropped rows with reasons, and payoff over
  premium.

## Puts

- **B0, plain.** Sell every flagged put snapshot row, hold to expiry.
  Profit `bid * growth - max(strike - ST, 0)`.
- **B1, spread.** With each B0 put, buy the put of the same stock, quote date and
  expiry whose `abs(z)` is at least 0.5 above the sold put's, taking the nearest such
  strike. Profit `(bid_sold - ask_bought) * growth - max(K_sold - ST, 0) +
  max(K_bought - ST, 0)`. A sold put with no such row is dropped from B1 and counted. A
  spread with credit at or below zero is kept.
- **B2, index hedge.** B0 plus, per row, a short position in SPY of value
  `p_flat * spot` opened at the quote date's close and closed at the expiry date's
  close. Hedge profit `-p_flat * spot * (SPY_expiry / SPY_quote - 1)`. SPY closes from
  the onboarded benchmark bars, read with the date bound; no dividend, borrow or
  trading cost. Capital as B0.
- **B3, exit.** B0, but on the first later session on which the same contract is quoted
  in the dataset with `ask >= 3 * bid_entry`, buy it back at that ask. Profit then
  `bid_entry * growth_entry - ask_exit`; otherwise as B0. The dataset holds a contract
  only while it has 8 to 60 days left and `abs(z)` at most 3, so later days are not
  watched. Capital and days as B0 (capital is not released early).
- Family for the puts: B1, B2, B3, Holm-adjusted, on two questions each:
  (i) excess over cash; (ii) R minus B0's R (B1 against B0 on the rows B1 keeps).
- A book is a **lead** when its mean excess over cash is above 0 with Holm-adjusted p
  at or below 0.10. It is an **improvement** when its mean difference from B0 is above
  0 with Holm-adjusted p at or below 0.10. B0 is reported with its own unadjusted test.
- Description only, no bar: each of B0-B3 restricted to stocks whose `rv_5` is above
  that day's median across stocks with a flagged put (rule R2 of the earlier note).

## Calls

- Rows: flagged call snapshot rows with `zb` at or above 1.5, quote dates 2018-2022.
  2023 is left out: the forecast may not be compared with the market on 2023 (Path
  A0015 and the lane's standing limit).
- **C0.** Sell all of them, hold to expiry. Profit `bid * growth - max(ST - strike, 0)`.
- **C4.** Sell only those whose forecast `prediction` is below `p_flat`.
- Judged on 2020Q1-2022Q4 (12 quarters). C4 is a **lead** when its mean excess over
  cash is above 0 with p at or below 0.10, and an **improvement** when C4's R minus
  C0's R is above 0 with p at or below 0.10 (Holm over the two).

## Gate

An optimizer is worth designing when at least one book is a lead. If none is, the next
work is the choice of cells, not sizing.

## Sources

- `2026-12-12-raw-row-probe.md`, `2026-12-13-controlled-tests-results.md` (this folder).
- SPY bars: `/home/russell/data/index_options/ob/raw/benchmark-daily-bars/20261003T155710Z-backfill-c6aaf795/payload/files/spy/underlying_prices.parquet`.
