# Controlled tests of the raw-row probe: rules stated before the runs

## Question

Which of the patterns in `2026-12-12-raw-row-probe.md` hold on rows that did not
produce them? The owner asked for controlled tests on 2026-12-12. This note fixes every
rule, measure and decision before any test is run. Nothing here may be changed after a
result is seen; a change is a new note.

## What was already seen (disclosure)

- All patterns were found on the flagged rows of 2020-2022.
- For 2023, only the totals per quarter of the copula's snapshot rows were seen (payoff
  and premium, all cells together). No split of 2023 by volatility, strictness,
  moneyness, momentum or quote width was looked at.
- 2018-2019 rows use the cells of the 2020 window, which were chosen on 2017-2019
  outcomes. Their level is biased toward profit. A difference between two selections of
  the same cells is less exposed, and is used; a rule built from the cell test's own
  p-values is not tested there.

## Common definitions

- Rows: dataset `ml-dataset-itm v20261211`, flag `in_cells_<Y>` for the row's year
  (2018 and 2019: `in_cells_2020`), quote date and expiry both before 2024-01-01, bound
  at the read. The 17 excluded stocks are absent. No row is filled; a row with a missing
  value in a rule's measure is dropped from that rule and counted.
- Sale: one option per row at `bid * growth`, held to expiry. Payoff: put
  `max(strike - ST, 0)`, call `max(ST - strike, 0)`.
- Value per row: `v = 100 * (bid * growth - payoff) / spot` (per cent of spot).
- Quarter: by quote date. Unseen quarters: 2018Q1-2019Q4 and 2023Q1-2023Q4 (12).
- Difference for a rule: per quarter, mean `v` over the rows the rule keeps minus mean
  `v` over all flagged rows of the same type. One value per quarter.
- Test: `dskit.pipeline.stats.sign_flip_test` on the 12 values, two-sided.
- Family: the five rules R1, R2, R4, R5 and C1, Holm-adjusted.
- A rule passes when all hold: mean difference above 0; Holm-adjusted p at or below
  0.10; mean difference above 0 on the four quarters of 2023 taken alone.
- Always reported beside it, as description only: payoff over premium for kept and for
  all rows; the kept share of rows; the kept rows' own mean `v` per quarter; the same
  table on 2020-2022 (labelled as the years that produced the pattern); the same on the
  snapshot rows only (first session inside each days-to-expiry range per expiry).

## Test 1: selection rules

- **R1, market volatility (puts).** `V[d]` = median over stocks of the stock's median
  `b76_iv` among its dataset rows with `zb == 0.25` on session `d` (all dataset members,
  flagged or not). Keep a flagged put quoted on `d` when `V` of the previous session is
  above the median of `V` over all earlier sessions (at least 250; otherwise the day is
  not kept and is counted).
- **R2, stock volatility (puts).** Keep a flagged put when its stock's `rv_5` is above
  the median `rv_5` that day across the stocks with a flagged put.
- **R3, stricter cells (both types).** Keep rows whose cell has a Benjamini-Hochberg
  adjusted p at or below 0.001 in that year's sell-side cell test. Tested on 2023 only
  (four quarters): description, no pass or fail.
- **R4, no far tail (puts).** Drop puts with `zb` at or above 2.25.
- **R5, no run-up (puts).** Keep a flagged put when its stock's `momentum_22` is at or
  below the median that day across the stocks with a flagged put.
- **C1, no wide quotes (calls).** Drop calls with `opt_rel_spread` above 1.

## Test 2: is the call gain a quote-width artefact

- Rows: scored calls of 2020-2022 with `zb` at or above 1.5 (12 quarters).
- Recompute the flat market probability from the bid and from the ask
  (`ask = 2 * mid - bid`) with the same code and settings that produced `p_flat` from
  the mid (`option-probability-itm-v20261211.json`). A row whose bid gives no
  probability is dropped and counted, never filled.
- Per quarter: mean log loss of the forecast minus that of (a) the mid-based, (b) the
  bid-based, (c) the ask-based probability; and (a) again on rows with
  `opt_rel_spread` at or below 0.5.
- The gain is called real when the forecast beats the bid-based probability (mean
  below 0, sign-flip p at or below 0.10) and beats the mid-based one on the tight-quote
  rows under the same bar. Otherwise it is called a quote-width artefact.

## Test 3: corporate-action defects in the final price

- For every flagged row 2018-2023: `r_q = spot / close(quote date)` and
  `r_e = ST / close(expiry)`, closes from `daily-closes v20261208` (split-adjusted). A
  row is suspect when `abs(r_e / r_q - 1)` is above 0.02, or when either close is
  missing (counted apart).
- Report suspect rows by stock and month, their share of flagged rows and of premium,
  and the headline payoff over premium for 2020-2022 with and without them.
- A defect is confirmed for a stock when the suspect rows fall on one side of a date
  and the ratio is the same on every such row. No row is corrected here.

## Test 4: the worst-case level on years that did not produce it

- Level: every flagged put of a snapshot finishes in the money at the 90th percentile
  of past depth for its (type, range, moneyness) cell, one landing per stock, calls
  expiring worthless, minus premium at the bid. The depth table uses only expiries
  before the snapshot's year.
- Snapshots of 2018 and 2019 (cells of the 2020 window), same picker as the copula runs.
- Report: breaches, the largest realized over level, and the level over premium, per
  quarter; beside the same figures for 2020-2023.
- The level holds when no snapshot of 2018-2019 exceeds it by more than 1.13 times (the
  largest breach of 2020-2023).

## Sources

- `2026-12-12-raw-row-probe.md` (this folder).
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/cell-tests.jsonl`.
