# Joint scenarios (A0014 copula) rerun on the accepted forecast: 2020 to 2023

Recorded 11 December 2026 by Claude Fable 5.2 (lead; code by Claude Opus 5.5,
reviews by Claude Sonnet 5.5). Report only; no pass rule (owner). Read beside
`2026-12-10-joint-scenarios-2020-2021.md`.

## TL;DR

The accepted forecast (Path A0015) now runs as pipeline pieces, reproduces the
one-off on 2018 to 2022, and feeds the copula for all four years. Linking the
stocks still beats independence in every year, and the Student t beats the
Gaussian on counts in 2020 to 2022. The scenarios are not better than the 10
December ones: 2020 scores worse, 2021 slightly better, and the new
probabilities still do not follow the quarters.

## What ran

- **Forecast.** `python -m dskit.pipeline workflow workflow-itm-forecast.json --args itm-forecast-args.json --args itm-forecast-window-<Y>.json`, Y = 2018..2023, from `children/index_options`, each through `storage_guard`. One to two minutes and 3 to 8 GB a year.
- **Paired score.** `python -m dskit.pipeline run configs/itm-forecast-score-2018-2022.json --asof 2022-12-31` (9 seconds).
- **Copula.** `python -m index_options.joint_runs run configs/joint-scenarios-w<Y>.json --outputs <root>/w<Y>/run --julia <julia>`, code `5654fc10`, after a one-fold pilot of 2020 (fold 2019Q4, 2 min 22 s).
- **Inputs.** Dataset `ml-dataset-itm/v20261211` (598 stocks; the 16 doubtful members are absent; pin `22b73db6…`). Panel `itm-table-panel/v20261211/0703e9e6…` (78,652,481 rows). Predictions pin `a5eea83d…`. Daily closes `v20261208`, unchanged.
- **Limits kept.** Every read is bounded below 2024. No imputation. Nothing was tuned or chosen on 2018 to 2023. The 2023 predictions were never scored against the market.

| Year | Stocks | Flagged options | Snapshots (empty) | Minutes | Peak RAM | Disk | Identity | report.json sha256 |
|---|---|---|---|---|---|---|---|---|
| 2020 | 318 | 1,358,830 | 168 (39) | 24 | 6.4 GB | 2.9 GB | `0519bbce…` | `86bba91e…` |
| 2021 | 239 | 541,878 | 171 (39) | 22 | 3.5 GB | 2.4 GB | `fd1bcc90…` | `62b08abd…` |
| 2022 | 321 | 696,096 | 168 (39) | 44 | 4.8 GB | 5.2 GB | `4ee331e9…` | `450d8c06…` |
| 2023 | 390 | 587,391 | 156 (34) | 76 | 6.3 GB | 8.8 GB | `a55a46bb…` | `a4cf5645…` |

Outputs: `/home/russell/data/index_options/runs/joint-scenarios/v20261211/w<Y>/run/`.
Each year reports no excluded stock in the depth history or among the flagged rows.

**Not as planned.** 2022 and 2023 used more disk than the 3 GiB declared to
the guard for each (5.2 and 8.8 GB), and took longer than the 35 minutes
measured on 10 December. C: fell from about 72 to 49 GiB free over the four
runs (reserve 5). The guard refused three launches on Windows memory; each
was relaunched at the same declared peaks after memory was freed, and no
reserve was lowered.

## Acceptance of the forecast, before the copula

Checked by the lead from raw rows against the saved one-off predictions.

| Item | Result |
|---|---|
| Same rows | 4,772,455 of 4,772,455 over 2018 to 2022 |
| Flat and smile logits | dataset within 2e-13; float32 panel copies within 2.4e-7 (limit 2e-6); fallback flags identical |
| Smile market alone | all five years equal `itm-forecast.tex` section 10 to four decimals |
| Independent LightGBM refit | 2018 and 2022 corrections within 2e-14 (limit 1e-5) |
| Rule in force | every year within 0.0003 of section 10 |

The one difference: the pipeline draws its own 15% fit sample (owner approved),
so single predictions differ from the one-off and 2018 moves from -0.0084 to
-0.0082. Section 10 now carries the pipeline's row.

| Mean log-loss difference against the flat market | 2018 | 2019 | 2020 | 2021 | 2022 | 2020 to 2022 | Worst quarter |
|---|---|---|---|---|---|---|---|
| Rule in force, pipeline | -0.0082 | -0.0185 | -0.0117 | -0.0053 | -0.0005 | -0.0058 (se 0.0020) | +0.0283 (2020 Q1) |
| Smile market alone, pipeline | -0.0089 | -0.0180 | -0.0108 | -0.0034 | +0.0014 | -0.0043 (se 0.0020) | +0.0289 (2020 Q1) |

The errors are clustered by expiry week and are too small (few years, overlapping
options). The rule loses 5 of 12 quarters in 2020 to 2022.

## Copula results

CRPS is the gap between the simulated distribution and what happened; lower is
better. "Count" is how many flagged options finish in the money; "loss" is the
seller's summed loss per share. Means over all snapshots.

| Year | Measure | Student t | Gaussian | Independence | t on 10 December |
|---|---|---|---|---|---|
| 2020 | count | **52.1** | 53.9 | 71.2 | 45.5 |
| 2020 | loss | **804** | 838 | 1,053 | 690 |
| 2021 | count | **23.3** | 23.6 | 27.3 | 23.7 |
| 2021 | loss | **416** | 418 | 461 | 427 |
| 2022 | count | **22.7** | 23.0 | 26.0 | not run |
| 2022 | loss | **423** | 424 | 447 | not run |
| 2023 | count | **9.5** | 9.8 | 11.8 | not run |
| 2023 | loss | **61** | 64 | 73 | not run |

The 10 December column used the older classifier and 4,507 (2020) and 705
(2021) more flagged rows, so the two columns are close but not the same options.

Blocked bootstrap over 12 months, one-sided p-value that the first arm is better:

| Comparison | 2020 count | 2020 loss | 2021 count | 2021 loss | 2022 count | 2022 loss | 2023 count | 2023 loss |
|---|---|---|---|---|---|---|---|---|
| t against independence | 0.0005 | 0.001 | 0.003 | 0.059 | 0.0005 | 0.065 | 0.008 | 0.027 |
| t against Gaussian | 0.0005 | 0.001 | 0.018 | 0.28 | 0.0025 | 0.47 | 0.12 | 0.089 |

Not corrected across ranges, measures and years; twelve months is a small sample.

- **Settings chosen** (forward quarterly holdout on earlier years, as before): t with 8 degrees of freedom for 2020 and 6 for 2021 to 2023; shrinkage 0 every year, the edge of the grid.
- **Calibration.** The pooled PIT test rejects every arm in 2020 and 2021. For the t arm it does not reject loss in 2022 (p 0.30) or either measure in 2023 (0.11, 0.23). The Berkowitz test rejects every arm in every year. Overlapping snapshots make these p-values too small.
- **Both stocks in the money together** (pairs summed over snapshots):

| Year | Realized | t | Gaussian | Independence | Realized / t |
|---|---|---|---|---|---|
| 2020 | 50,206 | 42,934 | 40,515 | 32,747 | 1.17 |
| 2021 | 5,835 | 9,677 | 8,502 | 7,070 | 0.60 |
| 2022 | 10,485 | 16,061 | 13,874 | 11,986 | 0.65 |
| 2023 | 5,423 | 13,216 | 10,798 | 8,406 | 0.41 |

On 10 December the t arm simulated 25,862 (2020) and 5,130 (2021). The higher
probabilities now put many more pairs in the money: closer in 2020, too many
in 2021 to 2023.

## Why 2020 is worse: the level rose and still does not move

Share of flagged options finishing in the money, in percent:

| | 2020 Q1 | Q2 | Q3 | Q4 | 2021 Q1 | Q2 | Q3 | Q4 | 2022 Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Forecast | 13.0 | 13.2 | 13.3 | 13.1 | 15.6 | 14.9 | 14.2 | 14.1 | 12.9 | 12.8 | 11.9 | 11.6 |
| Flat market | 15.9 | 16.4 | 15.0 | 14.6 | 16.7 | 16.1 | 15.6 | 15.4 | 14.3 | 14.2 | 13.6 | 12.9 |
| Realized | 26.7 | 2.7 | 5.2 | 5.2 | 11.8 | 8.3 | 11.4 | 22.2 | 17.7 | 15.8 | 13.9 | 8.4 |

The older classifier sat near 10%; the accepted forecast sits near 13 to 15%.
That is closer in 2021 and 2022 (yearly 14.7 against 13.2, and 12.4 against
14.3) and further in 2020 (13.2 against 9.0), which is where the copula scores
fell. Within a year the forecast is as flat as before, so whole bad quarters
are still missed. 2023 is left out of this table on purpose.

## What was built and reviewed

- dskit: `OptionProbabilityColumns` (market probabilities as a dataset step), `OffsetClassifier` and a seeded `sample` on `SklearnTableFit`, empty `metrics` and `carry` on `TableBinaryScore`, `PairedBinaryScore` (role `report`). ADR-0342 amendment 1 and ADR-0331 amendment 4, owner approved 11 December.
- Child: the forecast run documents, two registrations, the four joint-scenarios documents repointed, and `JointYear.history` skipping excluded stocks.
- Every slice went RED then GREEN and through Sonnet lenses. Open Critical or Major: none. One Critical was found and fixed (the paired score could not be planned); two Majors on the run documents were fixed (unfilled values committed; pin test strengthened, 149 of 149 mutations noticed).

## Open

1. The probabilities do not follow the quarters; the copula cannot repair that.
2. No clean test is left for the copula: all four years are now scored. Only the sealed 2024-25 is untouched (A0003).
3. Deferred review Minors: the clustered error understates with few periods (documented); `joint_runs` hashes the 22 GB panel on every run (time and memory only); the run documents' `outputs.notes` still mention D:; `children/index_options/docs/RE-ENTRY.md` named the old predictions registration; the sweep tool's text-mention pass times out.
4. Known and unrelated: `tests/test_integration.py` and some MIO tests fail when the venv resolves dskit to another worktree.
