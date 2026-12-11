# Volatility-correction zoo: design

Written 2026-11-29 by Claude Fable 5.2 at the owner's request, for the next session to build. Status: **design, nothing run**. Evidence behind it: the session memo `docs/memos/2026-11-24-mio-design-session.md` (both 29 November sections) and `/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/analysis/`.

## 1. Why

The tuned `fl21` network is the market's own curve moved up. Its whole gain over the raw market curve (+0.77%, 2020 to 2023) is a constant bullish lean; with the centres matched nothing is left, and direction was not forecastable by anything tried. Its spread is well calibrated, but its variance is too low (realized over forecast 1.30), its far lower tail too thin (0.95% below z = -3 against 2.04% realized), and its volatility ranking of stocks equals the market's (0.255 against 0.253). The selection score rewarded the lean because the selection year, 2019, rose.

The owner's ruling (29 November): stay on **statistical predictability only** (A0002: no P&L or strategy economics), measure the predictability the MIO's trades depend on, use **one consistent metric set** at every stage, and train the zoo on the metric it is selected on.

## 2. The published forecast is centre-neutral

Let F be a candidate's CDF in z (return over the reference scale; z = 0 is no move). The forecast that is published, scored and handed to the MIO is

- F°(z) = 0.5 · F(z) / F(0) for z < 0
- F°(z) = 0.5 + 0.5 · (F(z) - F(0)) / (1 - F(0)) for z >= 0

It keeps the candidate's two conditional shapes (given a fall, given a rise) and sets the chance of a fall to one half. The same map applied to the market curve gives the comparator **market°**. One half is the only centre not chosen after seeing 2020 to 2023; it is a fixed rule, not a tuned value. On the existing rows: network shape with one half +0.86% over the raw market curve (0.00 to +1.70), 2022 at -0.61%; market° +0.32% (+0.09 to +0.56).

Because the map is part of the method and the score is applied to what is published, every score below stays a proper score of the published forecast (A0002).

## 3. Metric set (one definition, every stage, every candidate, every seed)

All are computed on the published forecast F°, on market-eligible validation rows, against three references: **market°**, the raw market curve, and the per-name historical baseline. Intervals: two-way cluster-robust by expiry and symbol (A0005) and a quote-month block bootstrap beside it; report both.

| # | Metric | What the MIO takes from it | Role | Exists |
|---|---|---|---|---|
| P | A0002 threshold-weighted CRPS, gain % over market° on rows every candidate forecasts | size of the move beyond the strikes (tail loss) and the strike probabilities, in one proper score | **Primary: ranks, tunes** | `GridCDFMethod.grid_score_rows` |
| W | P split into the lower half (z < 0) and the upper half | the put side and the call side separately | Gate (lower), record (upper) | new, small |
| B | Brier score and reliability at the listed strikes; wing twCRPS at the listed wings | probability of finishing beyond each listed strike | Gate | `StrikeRegionScores` (`decision_strike_brier`, `decision_wing_twcrps`, reliability cells) |
| T | Share of outcomes below the forecast's 1%, 2.5%, 5%, 10% points and above its 90%, 95%, 97.5%, 99% points; forecast mass beyond z = ±3 against realized | CVaR reads the lower tail | Gate (1%, 5%, 95%), record (rest) | indicators in `ChronologicalCDFStudy.scores` |
| C | Central coverage at 50%, 80%, 90%; PIT histogram in tenths; Berkowitz test | the copula builds scenarios from PITs and assumes them uniform | Gate (50%, 80%), record (rest) | `PitCalibration`, `BerkowitzTest` |
| V1 | Realized second moment over forecast variance (mean of y² over mean of v) | a level error scales every position the same wrong way | Gate | new, small |
| V2 | QLIKE: mean of log v + y²/v, and its difference from each reference | volatility accuracy, robust to a noisy target | Record | new, small |
| V3 | Slope of y² on v (Mincer-Zarnowitz), clustered | whether a higher forecast means a proportionally higher move | Record | `ClusteredCalibrationSlope` |
| R1 | Daily rank correlation across stocks of v with y²; the same **partial** on the market curve's variance | the MIO chooses among stocks, so ranking matters | Record | `CrossSectionIC`, `partial_spearman` |
| R2 | Weight on v beside the market's variance in a joint regression of y², month-clustered | whether the forecast adds information to the market's | Record | new, small |
| D | CRPS (full), the raw-market and baseline gains of P, gains by year, quarter, DTE bucket, stock and regime (A0007) | context and the A0005 and A0007 gates | Record | existing |

v is the variance of the published curve about zero, taken the same way for every forecaster. Record R1 and R2 without gating: beating the market's ranking is the hope, not a requirement.

**Gates** (fixed here, before any run; a candidate failing one is ineligible whatever its P):

| Gate | Passes when |
|---|---|
| G1 lower wing | lower-half gain over market° is at or above zero |
| G2 strikes | listed-strike Brier is at or below market°'s |
| G3 tail rates | below the 5% point: 3.5% to 6.5%; below the 1% point: 0.5% to 2.0%; above the 95% point: 3.5% to 6.5% |
| G4 coverage | 50% central: 47% to 53%; 80% central: 77% to 83% |
| G5 variance level | V1 between 0.85 and 1.20 |

On 2020 to 2023 the current recipe passes G4 and fails G5 (1.30) and G3 (6.52% below its 5% point), so the gates bind.

**Selection rule.** Among eligible candidates take the best P, then choose the candidate with the fewest inputs whose P is within one standard error of it (`OneStandardErrorSelector`). Report how many candidates pass beside how many would by luck (A0007's wording). No blend of metrics, no second look with a different metric.

## 4. Periods

Recommended, and already what A0003 and A0004 say: **select on 2020 to 2023 by walk-forward folds, test once on the sealed holdout.**

| Fold | Train | Validate | Use |
|---|---|---|---|
| 1 | 2017 to 2018 | 2019 | warm-up: timing and learning curves, never ranked |
| 2 to 5 | 2017 to the prior year end | 2020, 2021, 2022, 2023 | scored; P pooled over the four, each year shown |

The fold file exists: `/home/russell/data/index_options/theta-strike-screen-20261018/registration/strike-screen-folds-walkforward.jsonl` (check its boundaries against the fifth panel's `label_reaches` rule before use). Reasons: one rising year cannot rank volatility or tail forecasts (2019 has no crash and no bear year), and the centre-neutral forecast removes the direction factor that made the years incomparable. Consequence, to state in every report: 2020 to 2023 is then a selection sample, not a test; the only test is 2024 to 2025, sealed, opened once for the promoted recipe (A0003).

The alternative the owner used on 28 November (2019 decides, two folds in `fold-2019-chronological.jsonl`) stays a switch: it is one fold-file setting. Run it beside the recommended one in Stage 0 to see how differently they rank; do not select on it.

## 5. Stages

**Stage 0. Scorer and rescoring, no fit.** Build the centre-neutral map and the metric set (section 7), then apply them to forecasts that already exist: the tuned `fl21` quarterly forecasts (2019Q4 to 2023Q4), and the 27 models of the 2019 zoo (`/home/russell/data/index_options/runs/zoo-selection-2019/v20261128/`). This gives the baseline table and shows at once whether a richer-input model already in hand (`wide-mlp64`, 72 inputs) beats `fl21` on the new metrics. Minutes of compute.

**Stage 1. Inputs by loss, 25 fits.** Encoder and capacity fixed at the tuned values (MLP, hidden 64, encoder output 64, dropout 0.10, weight decay 0.05, learning rate 2e-4, 5 epochs); fixed location; three Gaussian components; seeds 11, 29, 47 pooled linearly (A0004's seeds).

| Input set | Columns (all already in the fifth panel) | Count |
|---|---|---|
| I0 market | 19 `rn_q_*`, `log_sessions_to_expiry`, `calendar_days_per_session` (this is `fl21`) | 21 |
| I1 + realized | I0, `rv_1`, `rv_5`, `rv_22`, `rv_66`, `down_rv_5`, `down_rv_22`, `up_rv_5`, `up_rv_22`, `implied_minus_realized_variance`, `own_iv` | 31 |
| I2 + surface | I1, `chain_log_atm_iv`, `chain_log_skew25`, `chain_log_curvature25`, `chain_log_rel_spread`, `chain_log_put_call_oi`, `chain_log_atm_iv_change_1`, `term_slope_prev`, `chain_liquidity_asymmetry`, `rn_interior_mass`, `rn_variance`, `rn_skewness`, `rn_kurtosis`, `rn_left_tail_integral`, `rn_right_tail_integral` | 45 |
| I3 + stock | I2, `vl_log_volume_ratio`, `vl_log_dollar_volume`, `vl_amihud`, `vl_log_volume_ratio_66`, `momentum_5`, `momentum_22`, `ret_lag_0` to `ret_lag_21` | 73 |
| I4 + name | I3 with one head per stock (`ticker_heads` true) | 73 |

Never use the inputs in the panel's `inputs-removed.json` or the four failing the 10% fill gate. No input is filled: each arm lists its inputs in `complete_columns`, so input sets forecast different rows, and P is always taken on the rows every candidate forecasts (`min_share_of_base_rows` 0.5, as the 2019 zoo did).

| Loss | Terms (`_CompositeLossCDF`, one global and one local) | Why |
|---|---|---|
| LA | `crps` + `tail_crps` | the current loss; control |
| LB | `crps` + `wing_twcrps` | trains on the wings the trades use |
| LC | `crps` + `tail_crps` + `decision_brier` | adds the listed-strike probabilities |
| LD | `nll` + `tail_crps` | likelihood punishes a thin far tail |
| LE | `nll` + `wing_twcrps` | both |

All five are configuration. Training on the centre-neutral curve itself is not available without code; Stage 1 trains on the raw mixture and publishes F°, and Stage 0 measures how much that mismatch costs (compare the fixed-location and free-location models already in the 2019 zoo before and after the map).

**Stage 2. Shape of the head, about 15 fits.** For the three best eligible Stage 1 cells: family Gaussian with 3 components, Gaussian with 5, Student (`family` student, degrees at least 3) with 3, each with fixed and with free location. The Student and five-component arms are the direct test of the thin far tail.

**Stage 3. Controls and post-hoc methods, about 8 units.** The tuned `fl21` as it is; one TCN and one GRU on I3 with the best loss (the return lags are the only true sequence); the linear pool of the best candidate with market° at weights 0.25, 0.5, 0.75 (existing `linear_pool` kind); market° alone. A pool is eligible like any candidate and counts as having its base model's inputs.

**Stage 4. New inputs, only if Stage 1 shows inputs matter (I1 to I3 beat I0 beyond one standard error).** In order of readiness: (a) cross-sectional context built from the panel itself: each day's median and the stock's rank of `rn_variance`, `chain_log_atm_iv` and `rv_22` across the 32 names; (b) market-wide volatility: VIX and VIX3M level, ratio and 5-day change from the onboarded Cboe index sources (confirm coverage of 2017 to 2023 and `known_at` timing first); (c) an earnings date inside the forecast window: no source after 2020 is onboarded, so this needs a new onboarded source and is last. Each joins through the panel source's `keyed_tables`, as the stock-volume inputs did, which means a new panel version with its own acceptance, not an edit of the fifth.

**Stage 5. Tuning.** The two best eligible candidates. Tuner as before (`bo.py`: Gaussian-process search, 10 Sobol starts, expected improvement), 100 trials each, five seeds 11, 29, 47, 53, 71 pooled, objective P on the selection folds with the gates checked on every trial and recorded. Space: learning rate 1e-5 to 1e-3 (log), dropout 0.0 to 0.5, weight decay 0.01 to 1.0 (log), hidden 32, 64, 128, encoder output 8, 16, 32, 64, epochs 1 to 10, weight of the local loss term 0.25 to 4 (log), components 3 or 5 (Student degrees 3 to 30 if a Student head is being tuned). Then, as on 29 November: an edge test where the optimum sits on a bound, and a confirmation of the winner against the untuned candidate on five fresh seeds.

**Stage 6. Promotion.** Quarterly expanding retrains 2019Q4 to 2023Q4 through `index_options.quarterly_forecasts` (A0008's sequence, five seeds, linear pool, then the centre-neutral map), the full metric set by quarter, and A0005 and A0007 read against market°, the raw market curve and the baseline. Then the owner's decision on A0008; the holdout stays sealed until then.

## 6. What every run records

For every candidate, seed and fold: the document as run, its hashes, per-row scores, and every metric of section 3 with both intervals, including the ones that do not gate. One leaderboard file per stage with all metrics as columns, the gate results, the rows used, and the count passing beside the count expected by luck. Run documents are saved under `configs/` and registered in the journal as they are made (the 29 November tuning and quarterly documents still are not; do those first).

## 7. What is JSON and what is code

| Piece | Kind |
|---|---|
| Input sets, losses, families, heads, seeds, folds, tuner space, pools | JSON and the existing run scripts |
| The centre-neutral map applied to a grid CDF, and its use in the published quarterly forecast | new code in dskit (a grid-method kind beside `pit_map` and `location_scale`); ADR and sweep first |
| Metrics W, V1, V2, R2, the tail-rate table and the month-block interval; one scorer that assembles these with the existing B, T, C, V3, R1 | new code in dskit, small; the rest already exists |
| The zoo generator and ranking (`zoo.py`, `evaluate_zoo.py`, `bo.py`) | exist only in the run folders; bring them under the repository before reuse, do not copy them a third time |
| Stage 4 inputs | panel source configuration plus one onboarded source for earnings dates |

So the build is: an ADR, two small pieces of dskit code with tests, then configuration.

## 8. Cost (extrapolated, to be measured on the first unit)

A five-seed fit on the 2019 folds took 80 s and 2.5 GiB (135 trials measured). Walk-forward folds train on several times the rows over four scored folds, so allow 5 to 10 minutes per three-seed candidate: Stage 1 to 3 about 4 to 8 hours on two GPU slots, tuning about 15 to 30 hours. Stage 0 is minutes. Nothing launches until C: is above its reserve (2.8 GiB free on 29 November against 10 GiB; run `D:\compact-wsl-20261129.ps1` as Administrator) and each launch passes the storage and compute gates.

## 9. Owner decisions before the first fit

1. **Periods:** select on 2020 to 2023 by walk-forward folds (recommended; A0004 as written) or on 2019 only as on 28 November.
2. **Path wording:** A0002 keeps its score; add that the published forecast is centre-neutral, market° is a reference, and the variance and ranking metrics are recorded. A0005 and A0007 gain market° as a comparator. A0008's recipe is replaced only on promotion. These rows are the owner's to write.
3. **Gate thresholds** of section 3: accept or change them now, not after results.
4. **Stock list:** the 32 names of the fifth panel, as on 29 November (A0009 still says 166).

## 10. Limits of this design

- The claims about what the MIO reads from the forecast follow `docs/explanations/archive/mio-chain-20261130/mio-forecast-to-scenarios.pdf`; they were not re-checked against the optimiser's code.
- The centre-neutral numbers come from one pattern search that was not independently re-derived.
- Thresholds in G3 to G5 are judgement, set before any candidate was scored on them.
- Selecting on 2020 to 2023 leaves 2024 to 2025 as the only untouched evidence; if the promoted recipe fails there, there is no further sample.
