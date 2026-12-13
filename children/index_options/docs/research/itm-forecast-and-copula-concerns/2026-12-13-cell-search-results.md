# The wide search over cell selections: results

## Question

Does any way of choosing cells (cutoff, side, option type, moneyness, days to expiry,
group of stocks, weighting) earn more than cash on capital, in a way that carries from
earlier years into the next? Rules: `2026-12-13-cell-search-prestatement.md`, fixed
before the runs.

## Method

One Claude Sonnet 5.5 lane ran each part and a second rebuilt it from the raw rows with
its own code. The lead (Claude Fable 5.2) recomputed the picker, the whole-grid bar and
a sell-only picker from the saved table of 5,292 selections by 16 quarters. The
verifier of the grid rebuilt all 5,292 selections (largest difference 2e-13) and 126 of
them row by row without aggregation. No Critical or Major finding in either part.

Unit everywhere: excess over cash per quarter, as a fraction of capital. Sell-side
capital is the strike or the spot. Buy-side capital is the premium paid, so buy-side
values are far larger in size and are not comparable with the sell side.

## Finding

**No selection is a lead. The choice of cells carries no usable signal on capital.**

| Test | Result | Bar | Verdict |
|---|---|---|---|
| Picker: ten best by earlier mean, scored on the next year (8 quarters, 2022-2023) | mean -1.319, p 0.0078 | mean above 0 | not a lead |
| Picker variant: single best | mean -1.689, p 0.0078 | description | no |
| Picker variant: ten best by mean over sd | mean -0.123, p 0.258 | description | no |
| Whole grid: best of 2,326 usable selections (16 quarters) | t 1.72, mean +0.761, own p 0.110 | family-wise p at or below 0.10 | family-wise p 0.849 |
| Whole grid: share with mean above 0 | 9.85% (sell 5.6% of 1,542; buy 18.1% of 784) | description | - |

- The picker chose buy-side selections in both years: deep out-of-the-money long puts
  that paid in the fall of 2020 (earlier mean +1.5 to +3.2) and then lost -1.5 to -2.4
  per quarter in 2022 and 2023.
- The best selection by t is on the buy side (calls, top tenth of cells by mean, bottom
  third of stocks by price). Under the joint sign-flip over all 65,536 sign patterns,
  55,629 reach its t; the null 95th percentile of the largest t is 3.95.
- Best sell-side selection: t 1.24, mean +0.0052 (puts, zb at or above 1.75, days 8-21,
  cutoff 0.01, bottom third by price).
- Benjamini-Hochberg at 0.10 rejects no buy-side cell in any year (every adjusted p is
  1.0), so four of the seven buy-side cutoffs are empty.

**Carry-over of the in-sample t (Judging 3), sell side.** Pooled excess by tenth of t,
lowest to highest: -0.0160, -0.0157, -0.0131, -0.0100, -0.0053, -0.0029, -0.0050,
-0.0052, -0.0066, -0.0104. Every tenth is below cash. Top minus bottom +0.0056. Rank
correlation of t with the cell's own-year rate (at least 30 entries): 2020 +0.22, 2021
+0.06, 2022 -0.10, 2023 +0.15. The middle tenths do best; the most significant cells
are not the best.

**Main effects on the sell side (Judging 4), mean of 16 quarters.**

| Level | Excess | Level | Excess |
|---|---|---|---|
| default (cutoff 0.10, puts) | -0.0097 (t -1.50) | all cells, no cutoff | -0.0097 |
| cutoff 0.01 | -0.0074 | cutoff 0.001 | -0.0065 |
| puts | -0.0105 | calls | -0.0052 |
| zb at or below 1.25 | -0.0158 | zb at or above 1.75 | -0.0059 |
| days 8-21 | -0.0068 | days 22-60 | -0.0123 |
| top third by price | -0.0088 | bottom third by price | +0.0022 (t 0.29) |
| stock weighting | -0.0086 | row weighting | -0.0097 |

One level is above zero (bottom third by price) and it is not distinguishable from
zero; a rank-based cut of the thirds gives +0.0014 (t 0.15).

**Not pre-stated, by the lead, description only.** A picker restricted to the sell side
gives 2022-2023 quarters of +0.065, +0.068, +0.016, +0.015, +0.013, -0.070, +0.043,
-0.250: mean -0.0126, p 0.89. Six of eight quarters are above cash and two falls erase
them, the same shape as the plain book.

## What it means

- Flagged and unflagged cells earn about the same on capital, and stricter cutoffs help
  by a fraction of a per cent per quarter. The stage-1 flag is not a source of profit
  on capital.
- No searched subset of single-stock selling beats cash in 2020-2023 at the bid.
- What is left to decide the program is in `2026-12-13-fills-index-prestatement.md`:
  realistic fills, and selling on the index.

## Checks and open points

- Both lanes reproduce the plain book exactly (238,028 entries; all 16 quarters) and
  the cell test's own rejections (0 mismatches; sell 2,477 / 1,053 / 1,680 / 2,259).
- The lead's earlier anchor on flagged snapshot rows (355,301 rows, premium 321,145)
  is not reproduced by either lane; both get 355,339 and 320,984 and agree with each
  other. The lead's anchor is treated as wrong. No result rests on it.
- The cell-test files hold rows of 16 of the 17 excluded stocks. The Benjamini-Hochberg
  family includes them (the only reading that reproduces the stored rejections); the
  cells are dropped afterwards. The other reading changes no verdict.
- The top tenth is cut over all test cells, about 3% of which have no snapshot rows in
  2020-2023. Re-ranking without them changes no verdict (picker -1.320, p 0.0078).
- Scratch tables and scripts are in the session scratchpad and are not kept.

## Sources

- `2026-12-13-cell-search-prestatement.md`, `2026-12-13-capital-angles-results.md` (this folder).
- Dataset `ml-dataset-itm v20261211`; cell tests under
  `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/cell-tests.jsonl`.
