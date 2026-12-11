# ITM probability: frozen method list

Written 2026-12-10 by Claude Fable 5.2 BEFORE any score of any method below was looked at
(a first run of the dev-preds methods was started and stopped unread; its list was identical to D1-D13).
Nothing here was chosen on 2023, and no 2023 file was opened.

## Common definitions

- Row = one flagged option quote. `p_mkt` = Black-76 N(d2) at the mid; `lm` = logit(p_mkt); `lz_A` = logit of the
  start-from-market LightGBM; `f = lz_A - lm`; `T = (expiry - quote_date) / 365`; `s = +1` call, `-1` put.
- "Per type" = calls and puts fitted separately. All fits are maximum likelihood (log loss), no penalty unless stated.
- Walk-forward: scoring year Y uses only rows with `expiry < Y-01-01` ("earlier rows"). Monthly settings use
  `expiry < first day of the quote month`.
- Earlier rows come from the flagged rows of dev-preds.parquet (quote years 2018-2022). For Y = 2018 there are none:
  every fitted piece keeps its unfitted prior (recal = market, shares = locked 1.0 / 0.2, offsets = 0), so 2018 is
  not a test of fitted methods; it is reported and marked. For Y = 2019 the fit has one year (2018 quotes expiring in
  2018) whose cells were flagged on 2017-2019 outcomes.
- Baselines in every table: `market` (lm), `recal` (D1), `rule` (lm + a f, a_call 1.0, a_put 0.2, nothing fitted).
- Scores: log loss minus market by year and call/put; year-equal means; worst quarter; quarters lost; standard
  errors clustered by expiry week.

## D: methods that run on dev-preds.parquet alone (script `ideas.py`, summary `summarize.py`)

| # | Name(s) in output | Idea | Formula | Fitted on earlier rows | Source |
|---|---|---|---|---|---|
| D1 | `recal` | Platt recalibration of the market (baseline) | logit p = b0 + b1 lm, per type | b0, b1 per type, expanding window | Platt scaling; Fan, Taylor, Sandri 2018 (risk-transformed Black-Scholes best for stocks) |
| D2 | `kernel`, `kernel_b2` | Pricing-kernel (lognormal, power utility) shift: risk premium moves d2 by lam sqrt(T), up for calls, down for puts; variance premium rescales it | probit p = b probit(p_mkt) + s lam sqrt(T). `kernel`: b, lam shared by both types. `kernel_b2`: b per type, lam shared | probit ML, expanding | Liu, Shackleton, Taylor, Xu 2007; Bliss, Panigirtzoglou 2004 |
| D3 | `recal_tenor` | Recalibration whose level depends on time to expiry | logit p = b0 + b1 lm + b2 sqrt(T), per type | 3 numbers per type, expanding | Shackleton, Taylor, Yu 2010 (transformation value varies with horizon) |
| D4 | `beta` | Beta calibration: asymmetric curve, handles longshot overpricing | logit p = c + a ln p_mkt - b ln(1 - p_mkt), per type | 3 numbers per type, expanding | Kull et al. 2017; Fackler, King 1990; Ranjan, Gneiting 2010 |
| D5 | `recal_half` | Shrink the recalibration half-way to the market (unstable level) | lm + 0.5 (recal - lm) | as D1; the 0.5 is fixed | shrinkage / forecast-combination literature (equal weights) |
| D6 | `recal_tr2y`, `recal_ew1y`, `recal_mon`, `recal_mon12` | Rolling / online recalibration: track a drifting premium | D1 with: trailing two years of expiries; weights 0.5^(age in years of the expiry); refit each month, expanding; refit each month, trailing 365 days of expiries | as stated | Gupta, Ramdas 2023 (online Platt scaling) |
| D7 | `stack` | Logistic stacking of market and model | logit p = b0 + b1 lm + b2 f, per type | 3 numbers per type, expanding | Ranjan, Gneiting 2010 (recalibrated combination) |
| D8 | `recal+rule`, `half+rule` | Current shares applied on top of the recalibrated market | recal + a f; recal_half + a f; a = 1.0 / 0.2 locked | as D1 | combination of D1/D5 with the locked rule |
| D9 | `pool_lin`, `pool_logit` | Equal-weight pool of the rule and the recalibrated market | 0.5 p_rule + 0.5 p_recal; mean of the two logits | as D1; weights fixed | forecast-combination puzzle; Wang et al. 2022 review |
| D10 | `recal_sym` | Per-stock premium: shrunken offset per (symbol, type) | recal + d[symbol, type]; d minimises (log loss sum / m) + d^2 / (2 * 0.5^2), m = mean rows per (symbol, expiry, type); unseen symbol d = 0 | d per symbol and type, expanding | Driessen, Maenhout, Vilkov 2009; Carr, Wu 2009 (premia differ by stock) |
| D11 | `isotonic` | Non-parametric reliability curve | p = isotonic(p_mkt), per type, clipped to [1e-4, 1 - 1e-4] | expanding | Zadrozny, Elkan 2002; Fackler, King 1990 |
| D12 | `shares_wf` | Shares of the rule fitted walk-forward instead of locked | lm + a f, a per type, no intercept | a per type, expanding (2018: locked) | shrinkage of a model correction |
| D13 | `recal_pooled` | One recalibration for calls and puts together (cannot bet on one side's level) | logit p = b0 + b1 lm | 2 numbers, expanding | parsimony check on D1 |

13 distinct ideas, 18 fitted variants plus 3 baselines. Fixed settings: 0.5 shrink, two-year window, one-year
half-life, 365-day monthly window, prior sd 0.5, clip 1e-4, minimum 1,000 training rows per type else prior.

## R: methods needing a refit or columns that are not in dev-preds (runnable specifications, not run)

Dataset = the per-symbol parquet read by `validate_fit.py` (columns `quote_date, expiry, type, strike, spot, mid,
growth, actual_calendar_dte, itm, expiry_week, in_cells_Y`, the 46 features). Every read carries
`quote_date < Y+1-01-01` and `expiry < 2024-01-01`; training rows `quote_date < Y-01-01 and expiry < Y-01-01`.
Same 17-stock exclusion, same row filter (rows with any missing input dropped, nothing filled).

| # | Name | Idea | Specification | Fitted | Source | Rough cost |
|---|---|---|---|---|---|---|
| R1 | `skew_digital` | Skew-aware market probability: flat-vol N(d2) ignores the smile slope | Per (symbol, quote_date, expiry, type): sort strikes; implied vol sigma(K) from mid by the same Black-76 inversion; slope dsigma/dK by central difference of adjacent quoted strikes (one-sided at the ends; rows with no neighbour within 10% of K are dropped, not filled). Call: p_skew = N(d2) - K sqrt(T) n(d2) dsigma/dK (n = normal density); put: p_skew = N(-d2) + K sqrt(T) n(d2) dsigma/dK; clip to [1e-6, 1 - 1e-6]. Score p_skew raw, and D1 fitted on logit p_skew | nothing (raw) or D1 | Breeden, Litzenberger 1978; Crisostomo, Couso 2018 | no model fit; one pass over the test rows plus their chain neighbours (unflagged strikes needed), about 10-20 min, under 4 GB by symbol |
| R2 | `hist_mix` | Physical probability from realized volatility, mixed with the market | z_h = s (ln(F/K) - 0.5 v^2 T) / (v sqrt(T)), v = `rv_22` annualised as in the feature; p_h = N(z_h). Then logit p = b0 + b1 lm + b2 logit(p_h), per type | b per type, expanding, on all flagged earlier rows | Shackleton, Taylor, Yu 2010 (mixtures of real-world and historical densities); Fan, Taylor, Sandri 2018 | join `spot, growth, rv_22` to dev-preds rows; minutes |
| R3 | `recal_vrp` | Recalibration conditioned on the option's own volatility premium | logit p = b0 + b1 lm + b2 ln(sigma_iv / rv_22), per type; sigma_iv from the same inversion as p_mkt | 3 numbers per type, expanding | Carr, Wu 2009; Bollerslev, Tauchen, Zhou 2009 | as R2 |
| R4 | `A_from_recal` | Let the trees learn only what is left after recalibration | LightGBM as model A (46 features, `choice-hpo.json`, 15% sample, seed 20261208) with init_score = D1 logit fitted on the training rows of the same fold; p = init + trees; then the same shares 1.0 / 0.2 on the tree part | per year, as model A | residual stacking | five yearly fits as `validate_fit.py` (the Mac run), about the same time |
| R5 | `A_bagged` | Average several start-from-market models: less sample noise in f | Model A refitted with 5 seeds (20261208 + 0..4, each its own 15% sample); f = mean of the five tree parts; rule shares 1.0 / 0.2 | per year | bagging; forecast combination | 5 x R4 |
| R6 | `A_allrows_cells` | Train the correction on flagged-cell rows only, so it learns the premium where it is used | Model A with training rows restricted to `in_cells_Y` of the fold's own year flag set (no sampling if under the row budget) | per year | covariate-shift / target-population fitting | about R4 |

## Count

Tried on these years by this agent: 18 fitted variants + 3 baselines (all reported, none dropped). Earlier sessions
tried, on 2020-2022: shares grid for calls and puts, model A vs B vs r2_03, stress gate, regime features, own implied
vol as a feature (see `regime-results.csv`, `shrink-results.csv`); those are not repeated here.
