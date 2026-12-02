## Question

What gives the strongest and most reliable listed-strike Brier gain over the centre-neutral market (market°) on the 2020-2023 walk-forward folds of the volatility zoo (volatility-zoo-wf-20261130), and is tuning one cell (135-trial GP search) worth its cost?

## Finding

The whole ~0.5% Brier gain of every zoo cell over market° is a skew (direction) bet, not volatility skill. The centre-neutral map fixes F(0) = 0.5, but every model moves mass from the left side to the right side of the market curve, so it wins when the stock rises and loses when it falls. On the evaluator's own rows (eval/final, s2-i0-la-gaussian3-free, 187,805 rows): gain +4.82% on rows whose outcome y > 0, -4.60% on rows with y <= 0, 0.56% overall; across the 48 months the gain correlates 0.856 with the share of rising outcomes; the share rising was 0.608, 0.550, 0.449 and 0.565 in 2020-2023, and 2022 (the only year under half) is the only losing year. Checked by the main session from eval/final/rows.parquet joined to zoo/scores/<cell>/rows.parquet (column y).

Ranked options (research agent; gains on a proxy score, see Evidence; t(month) = quote-month clusters):

| Option | Gain vs market° | Reliability | Cost | Code / Path |
|---|---|---|---|---|
| Equal average of the 5 top cells | 0.54 (SE 0.24) | t(month) 1.4; 3/4 years | fits exist | config, unverified |
| Best single cell | 0.50-0.53 | t(month) 1.2-1.4; 11/16 quarters | done | none |
| Model pooled with a recalibrated market (walk-forward weight) | 0.45 (SE 0.19) | t(month) 1.5; 2022 -0.69 | small | needs the next row |
| Recalibrated market alone (walk-forward PIT map, expanding) | 0.28 (SE 0.16) | 3/4 years; 2022 -0.61 | small (pit_map kind exists) | the absent A0007 benchmark |
| Symmetrised market° (no fit) | 0.39 (SE 0.14) | 2022 -0.35 | trivial | new benchmark, owner call |
| Walk-forward pool weight, model with market° | 0.41 | weights 0.77-1.09: pool wants ~all model | none | none |
| 135-trial tuning of one cell | about 0.0-0.1 (judgement) | cannot change the 2022 sign | days of GPU | none |
| Faster adaptation (trailing 2 years) | -0.07 to -0.22 | worse than expanding | n/a | none |
| Variance-scale recalibration | 0.01 (in-year oracle 0.08) | nothing to win | n/a | none |
| Regime / direction inputs (VIX, rates, factors) | untested | only route that could flip 2022, but it is a direction forecast | new panel version | Path decision |

No option is significant with quote-month clusters. The models beat the simple recalibrated market by only 0.22 (SE 0.12, t(month) 1.1).

Two points need the owner: (1) whether the skew bet is wanted (it is the documented gap between risk-neutral and physical densities, a risk premium that pays in rising markets and loses in falling ones; with a direction-free score, Brier of the folded |y|, the model shows no edge: -0.15); (2) A0007's per-stock baseline is not centre-neutral (its F(0) is 0.41-0.44), so it wins on drift in rising years; against a centre-neutral baseline the model wins every year (+2.84, +0.36, +2.03, +1.27 on the proxy). Changing that comparison would be a Path wording change.

## Evidence

Data: /mnt/d/volatility-zoo-wf-20261130/zoo/scores/<cell>/rows.parquet (model_cdf_*, market_cdf_*, baseline_cdf_*, pooled_cdf_*, y, actual_calendar_dte, market_sd_z, fold, band) and eval/final/rows.parquet (*.B_brier); the 187,805 roster rows; nothing dated 2024 or later read.

Proxy: Brier averaged over a uniform 0.1 grid on |z| <= 2.5, curves linear between knots, centre-neutral applied; not the listed-strike Brier. It gives 0.504 for I0 Gaussian3-free against the evaluator's 0.560, same year signs (1.19 / 1.00 / -0.85 / 0.65 against 1.44 / 1.08 / -0.92 / 0.59), row-level difference correlation 0.87.

Where the gain comes from: market shape with the model's implied scale -0.05 (proxy); the model's symmetric part on the market's skew -0.04; the model's skew part on a symmetric market +0.55. By knot (proxy): model° sits 1-3 points below market° at every knot except 0 in every year; gain +1.0 to +1.35 at z = 0.5 to 2.5, -0.4 to -1.3 at z = -1.5 to -2.5. By DTE: 8-14 days 0.08, 15-21 0.40, 22-35 0.60, 36-60 0.72; the 2022 loss grows with DTE (-0.23 to -1.24). By symbol: 24 of 32 positive overall but 8 of 32 in 2022 (a common factor, not stock selection). By market spread quintile: flat (0.36 to 0.78).

Recalibration (leak-free, fitted on rows whose expiry precedes the test year, 2017 onward): PIT map 0.28 (0.66 / 0.55 / -0.61 / 0.52); two-sided scale 0.26 (2022 -2.22; fitted left 0.78, right 1.21); Beta(a, b) 0.21; global scale 0.007; scale conditional on market spread and DTE 0.012; in-year oracle 0.08. Combination: pool weights fitted on out-of-sample predictions from 2019 on; the 5-cell average beats one cell by 0.03 (SE 0.03); the beta-transformed linear pool was not evaluated (optimiser did not move).

Not verified: the evaluator's listed-strike numbers for any new method (proxy only); strike-level moneyness; two-way clustered SEs; regime inputs, quarterly retraining and earnings effects; whether cell averaging is configuration only.

## Sources

From search summaries and abstracts, not full texts.

- Liu, Shackleton, Taylor, Xu (2007), closed-form transformations from risk-neutral to real-world distributions: https://research.nottingham.edu.cn/en/publications/closed-form-transformations-from-risk-neutral-to-real-world-distr/
- Shackleton, Taylor, Yu (2010), risk-transformed densities best at 2-4 weeks; mixtures with historical densities help: https://eprints.lancs.ac.uk/id/eprint/45542
- de Vincent-Humphreys and Noss (2012), Bank of England working paper on empirical calibration of option-implied densities: https://www.bankofengland.co.uk/working-paper/2012/estimating-probability-distributions-of-future-asset-prices
- Ranjan and Gneiting (2010), beta-transformed linear pool: https://arxiv.org/pdf/1106.1638
- Bollerslev, Tauchen, Zhou (2009), variance risk premium: https://scholars.duke.edu/publication/732839
