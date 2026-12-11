# ITM classifier, scored year by year, 2020 to 2023

Run of 7 December 2026 by Claude Fable 5.2 for Russell. Procedure: Path A0012
(cells per year) and A0013 (classifier). Method documents:
`docs/explanations/option-miscalibration-test.pdf` (section 15) and
`docs/explanations/archive/itm-classifier-20261207/itm-classifier-training.pdf`
(section 9; archived 2026-12-11, replaced by `docs/explanations/itm-forecast.pdf`).

## TL;DR

The frozen classifier was refitted once per year on all earlier data and scored
on that year's flagged cells; it beat a constant guess in all four years and
ranked options well in 2021 to 2023 (AUC 0.81 to 0.84). 2020 is the weak year
(AUC 0.71): the model had seen only 2017 to 2019. Largest caveat: in 2021 and
2022 the model's average probability was too low for puts, by 4 and 9 points.

## What ran

One fit and one score per scored year Y. Nothing was re-chosen per year.

| Item | Value |
|---|---|
| Model | LightGBM, setting `r2_60`, frozen on 2017-2019 |
| Features | 9, frozen on 2017-2019 |
| Fit rows | every complete row with entry day and expiry on or before 31 Dec of Y-1 |
| Scored rows | rows entered in year Y whose cell was flagged by the cell test on bets expiring 2017-01-01 to 31 Dec of Y-1 |
| Cell test | ratio statistic, 8 lags, block bootstrap, false discovery rate 10%, sellers and buyers as separate families |
| Dataset | `ml-dataset-itm v20261207`, 614 stocks, 79,339,540 rows, nothing dated 2024 or later |
| Rows dropped for a missing input | 112,577 (0.14%), never filled |

A cell is one stock, one option type, one days-to-expiry bucket and one
distance bin. Log loss is the mean of
`-(itm*ln(p) + (1-itm)*ln(1-p))` over the scored rows; lower is better.

## Cells selected per year

Every flag is on the sell side (the options were overpriced by more than the
spread). No buy-side cell passed in any window.

| Scored year | Window of the test | Admitted cells | Flagged | Calls | Puts | Stocks | Flagged with rows in year |
|---|---|---|---|---|---|---|---|
| 2020 | 2017-2019 | 15,480 | 2,477 | 808 | 1,669 | 345 | 2,366 |
| 2021 | 2017-2020 | 18,774 | 1,053 | 459 | 594 | 270 | 918 |
| 2022 | 2017-2021 | 22,274 | 1,680 | 807 | 873 | 365 | 1,492 |
| 2023 | 2017-2022 | 24,996 | 2,259 | 1,405 | 854 | 457 | 1,983 |

The flags were recomputed from the per-test rows in a second pass and match
exactly. A flagged cell with no rows in the year (111, 135, 188, 276) had no
quote in that cell that year; it is listed with empty scores.

Cells shared between years (a cell = stock + type + bucket + bin):

| | 2020 | 2021 | 2022 | 2023 |
|---|---|---|---|---|
| 2020 | 2,477 | 703 | 696 | 613 |
| 2021 | | 1,053 | 819 | 662 |
| 2022 | | | 1,680 | 1,261 |
| 2023 | | | | 2,259 |

472 cells are flagged in all four years; 4,503 distinct cells are flagged in
at least one. The count falls for 2021, the first window that holds the crash
of early 2020; that the crash is the cause is likely but was not tested.

**The full list**, one row per year and flagged cell (7,469 rows), with the
test's mean, t and p-value and the classifier's scores, is
`docs/memos/data/2026-12-07-itm-walkforward/cells-2020-2023.csv`.

## Scores per year

"Constant guess" is the log loss of predicting the year's own in-the-money
rate for every row. It uses hindsight, so it is a hard reference.

| Year | Fit rows | Scored rows | Expiry weeks | ITM rate | Mean probability | Log loss | Constant guess | Brier | AUC |
|---|---|---|---|---|---|---|---|---|---|
| 2020 | 25,548,978 | 1,363,337 | 59 | 9.06% | 9.95% | 0.2874 | 0.3040 | 0.0791 | 0.715 |
| 2021 | 39,085,681 | 542,583 | 58 | 13.23% | 10.40% | 0.3189 | 0.3907 | 0.0967 | 0.814 |
| 2022 | 53,877,142 | 696,430 | 58 | 14.33% | 8.80% | 0.3296 | 0.4109 | 0.1021 | 0.842 |
| 2023 | 67,797,830 | 587,841 | 51 | 5.54% | 5.79% | 0.1739 | 0.2141 | 0.0463 | 0.821 |

On the flagged cells of each training period the log loss was 0.169, 0.205,
0.213 and 0.128, with in-the-money rates of 4.9%, 6.5%, 7.6% and 3.5%. In every
year the scored cells finished in the money about twice as often as they had in
training.

**Reading it.**

- **2020.** Trained on 2017-2019 only, the model had never seen a crash. It
  still beats the constant guess (0.287 against 0.304) but ranks weakly.
- **2021 and 2022.** Ranking is strong. The level is too low: mean probability
  10.4% against 13.2% realized, and 8.8% against 14.3%.
- **2023.** Level and ranking are both good (5.8% against 5.5%).

## Scores by option type

| Year | Type | Cells | Rows | ITM rate | Mean probability | Log loss |
|---|---|---|---|---|---|---|
| 2020 | put | 1,610 | 1,183,358 | 9.28% | 10.36% | 0.299 |
| 2020 | call | 756 | 179,979 | 7.63% | 7.26% | 0.211 |
| 2021 | put | 528 | 431,953 | 16.15% | 12.44% | 0.382 |
| 2021 | call | 390 | 110,630 | 1.82% | 2.43% | 0.073 |
| 2022 | put | 783 | 479,549 | 20.21% | 11.33% | 0.451 |
| 2022 | call | 709 | 216,881 | 1.32% | 3.22% | 0.062 |
| 2023 | put | 736 | 234,220 | 4.66% | 6.53% | 0.146 |
| 2023 | call | 1,247 | 353,621 | 6.12% | 5.30% | 0.193 |

The shortfall of 2021 and 2022 is in puts: the flagged put cells finished in
the money far more often than the model said (20.2% against 11.3% in 2022).

## Scores by distance from the stock price

Distance bin is in units of the stock's expected move; 0.25 is nearest the
money, 2.75 the far wing. Each cell is ITM rate / mean probability / log loss.

| Bin | 2020 | 2021 | 2022 | 2023 |
|---|---|---|---|---|
| 0.25 | 26.2% / 35.3% / 0.588 | 41.7% / 32.0% / 0.706 | 50.9% / 32.5% / 0.770 | 34.8% / 38.3% / 0.640 |
| 0.75 | 14.5% / 20.0% / 0.421 | 24.6% / 17.8% / 0.592 | 31.1% / 17.9% / 0.681 | 19.6% / 21.0% / 0.489 |
| 1.25 | 8.7% / 9.8% / 0.295 | 11.7% / 9.2% / 0.387 | 15.8% / 9.1% / 0.465 | 10.3% / 9.6% / 0.331 |
| 1.75 | 5.9% / 4.3% / 0.225 | 5.0% / 4.6% / 0.219 | 7.1% / 4.2% / 0.267 | 4.2% / 4.0% / 0.179 |
| 2.25 | 4.2% / 1.8% / 0.184 | 1.8% / 2.1% / 0.101 | 2.8% / 1.9% / 0.128 | 1.5% / 1.7% / 0.080 |
| 2.75 | 2.9% / 0.8% / 0.147 | 0.6% / 1.0% / 0.041 | 1.1% / 0.9% / 0.058 | 0.5% / 0.9% / 0.034 |

In 2020 the far wings (2.25 and 2.75) finished in the money two to four times
as often as the model said: that is the crash. In 2021 and 2022 the shortfall
is near the money (0.25 and 0.75).

## Scores by days to expiry

Each cell is ITM rate / mean probability / log loss.

| Days | 2020 | 2021 | 2022 | 2023 |
|---|---|---|---|---|
| 8-14 | 6.7% / 7.4% / 0.206 | 5.5% / 5.2% / 0.163 | 5.8% / 4.6% / 0.166 | 2.8% / 3.3% / 0.104 |
| 15-21 | 7.9% / 8.8% / 0.257 | 10.0% / 8.2% / 0.252 | 8.8% / 6.6% / 0.225 | 3.8% / 4.3% / 0.133 |
| 22-35 | 9.3% / 10.6% / 0.293 | 14.8% / 11.8% / 0.341 | 15.3% / 9.8% / 0.352 | 6.3% / 6.3% / 0.197 |
| 36-60 | 10.0% / 10.5% / 0.318 | 18.1% / 13.4% / 0.428 | 25.5% / 13.3% / 0.538 | 10.1% / 10.0% / 0.280 |

## What this does not show

- **No trading result.** These are forecast scores. No price, cost or position
  enters them.
- **No significance test between years or against another model.** The
  comparison with the constant guess is a plain difference of means.
- **Rows are not independent.** Options that expire in the same week share one
  outcome; the 51 to 59 expiry weeks per year are the effective sample.
- **The 49-feature reference fit was not run** for these years, so the gain of
  the 9 features is shown only on 2017-2019.

## Checks performed

- The flags of every window were recomputed from `cell-tests.jsonl` (per side,
  10% rule on the bootstrap p-value): 0 differences in all four years.
- Every scored row has its entry day inside the scored year and its cell in
  that year's flagged list; no scored cell is outside the list.
- The log loss recomputed from the saved predictions equals the run's reported
  value to 1e-9 in each year, and the row counts match.
- Every read is bounded at the read call to dates before 2024-01-01.

Not performed: an independent agent review of the yearly run; a rerun for
reproducibility.

## Reproducibility

All JSON paths are under `children/index_options/configs/`.

| Purpose | File |
|---|---|
| Workflow (step `final`) | `workflow-itm-lgbm-s5-s6-final.json` |
| Run template | `itm-lightgbm-final-template.json` |
| Shared inputs | `itm-ml-args.json` |
| Per-year dates and scored-cells column | `itm-ml-window-2020.json` to `-2023.json` |
| Yearly overlay (dataset version, one panel, features) | `itm-ml-walkforward-args.json` |
| The 9 features | `decisions/itm-w2020/choice-features.json` |
| The frozen setting | `decisions/itm-w2020/choice-final.json` |
| Dataset registration | `source-store-itm-dataset-v20261207.json` |
| Cell test per year | `stage1-cell-test-w2020.json` to `-w2023.json` |

Command, per year, from `children/index_options/configs` with `PYTHONPATH` set
to the `fable/array-fit-20261205` checkout:

```
python -m dskit.pipeline workflow workflow-itm-lgbm-s5-s6-final.json \
  --args itm-ml-args.json --args itm-ml-window-<YEAR>.json \
  --args itm-ml-walkforward-args.json \
  --args decisions/itm-w2020/choice-features.json \
  --args decisions/itm-w2020/choice-final.json --only final
```

| Year | Run folder under `.../w<YEAR>/s6-final/runs/` | Document hash (first 16) |
|---|---|---|
| 2020 | `index-options-itm-lightgbm-final-final-2019-12-31-43c3e584` | `36a3ef0999610863` |
| 2021 | `index-options-itm-lightgbm-final-final-2020-12-31-af5c19f7` | `10d57a4575088c67` |
| 2022 | `index-options-itm-lightgbm-final-final-2021-12-31-2b813133` | `deff690bd944d854` |
| 2023 | `index-options-itm-lightgbm-final-final-2022-12-31-0425a20d` | `4c5468b09278c810` |

- Runs: `/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/`
  (each holds the model, the predictions and the resolved document).
- Dataset: `/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/`
  (pin `df73b4504752e3d5...`; built by `data/2026-12-07-itm-walkforward/add_window_cells.py`
  from `v20261205b` plus the four flag lists).
- Cell tests: `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<YEAR>/`.
- Panel: `/mnt/d/survivorship-20261201/ml-plan-20261204/panels-v20261207/` (rebuildable).
- Tables above: `data/2026-12-07-itm-walkforward/score_cells.py`.

## Handoff

Complete for the four years. The run needs the `fable/array-fit-20261205`
branch, which is not reviewed or merged. Next authorized action: none; the
owner decides what follows (the copula gate, or the level shortfall on puts).
