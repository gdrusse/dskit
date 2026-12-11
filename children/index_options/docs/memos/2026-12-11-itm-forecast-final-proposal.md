# ITM forecast: final proposal (2026-12-11)

Written by Claude Fable 5.2 for the owner's decision. Evidence:
`2026-12-09-itm-final-rule-decision.md` (the rule, the share check, the one
2023 score, the 20 methods) and the literature check
`../research/stock-options/2026-12-11-itm-premium-instability-literature.md`.
Revised the same day after four more tests the owner authorised (below).

## TL;DR

Recommend one change: start from a market probability that respects the
volatility smile, and add the model's correction for calls only. On 2018-2022
it beats the flat market in all five years (-0.0058 on 2020-2022 against the
locked rule's -0.0038). It was found after about 35 tries on these years and
has no clean test: 2023 is spent and 2024-2025 are sealed.

## What ran, and what it showed

Log loss minus the market on flagged options, negative = better. Each year is
fitted on earlier years only; 17 dubious stocks excluded.

| | 2018* | 2019* | 2020 | 2021 | 2022 | 2023 |
|---|---|---|---|---|---|---|
| Rule (calls 1.0, puts 0.2) | -0.0100 | -0.0084 | -0.0085 | -0.0035 | +0.0006 | -0.0026 |

*Cells flagged on 2017-2019 outcomes: biased in the rule's favour.

- **Average:** -0.0038 over 2020-2022 (SE 0.0016); better than the market in
  5 of 6 years; 4 of 12 quarters lost in 2020-2022, worst +0.0169 (2020 Q1).
- **The one clean score, 2023:** -0.0026, t -1.6, not significant. The market
  recalibrated on 2020-2022 scored -0.0035 there; calls were even, puts won,
  the reverse of 2022.
- **Alternatives:** 20 other methods on 2018-2022 (recalibrations, pricing
  kernel, rolling fits, stacking, pooling, per-stock offsets, realized
  volatility, skew, retrained models). None beats the rule on 2020-2022; none
  beats the market in 2022. The nearest (half-strength recalibration plus the
  rule) is +0.0006 behind (SE 0.0026) with a worst quarter of +0.060.
- **Not run:** no score on 2024-2025 (sealed, Path A0003).

## Four more tests (2026-12-11, 2018-2022 only, designs fixed before scoring)

Log loss minus the flat market, year-equal means:

| Method | 2018* | 2019* | 2020 | 2021 | 2022 | 2018-2022 | 2020-2022 | Worst quarter 2020-2022 |
|---|---|---|---|---|---|---|---|---|
| Locked rule | -0.0100 | -0.0084 | -0.0085 | -0.0035 | +0.0006 | -0.0060 | -0.0038 | +0.0169 |
| Smile market, linear (nothing fitted) | -0.0089 | -0.0180 | -0.0108 | -0.0034 | +0.0014 | -0.0079 | -0.0043 | +0.0289 |
| Smile market + correction 1.0 / 0.2 | -0.0151 | -0.0244 | -0.0163 | -0.0059 | +0.0039 | -0.0116 | -0.0061 | +0.0497 |
| **Smile market + correction, calls only** (post hoc) | -0.0084 | -0.0185 | -0.0117 | -0.0053 | -0.0005 | -0.0089 | **-0.0058** | +0.0283 |
| Model with three demand inputs, rule shares | -0.0102 | -0.0083 | -0.0072 | -0.0033 | +0.0004 | -0.0057 | -0.0034 | +0.0157 |
| Breakdown monitor, trailing year | -0.0100 | -0.0082 | -0.0085 | -0.0035 | +0.0003 | -0.0060 | -0.0039 | +0.0169 |

- **Smile market.** Per chain, implied volatility is fitted as a straight
  line in log strike (calls and puts together, 3 or more strikes); the
  probability is N(d2) minus the smile-slope term. 0.08% of rows keep the flat
  value. It lowers put probabilities (16.0% to 13.8%; realized 9.9%). A
  quadratic fit is noisier (worst quarter +0.085).
- **Where the model adds value.** On top of the smile market the correction
  adds -0.0076 for calls (SE 0.0007) and +0.0001 for puts (SE 0.0020) on
  2020-2022. So the put gain of the locked rule was the smile, not the model.
  That is why the calls-only row was added after seeing the results.
- **Calls-only against the locked rule:** -0.0021 on 2020-2022 (SE 0.0011),
  -0.0029 on 2018-2022 (SE 0.0007). It loses 5 of 12 quarters to the rule's 4
  (2020 Q1 +0.028, the rest under +0.005).
- **Demand inputs** (log price, skewness of recent returns, implied over
  realized volatility): no gain. **Monitor:** switches off too rarely to matter.
- **Years needed** for the locked rule's gain to reach t = 2 at the 2020-2022
  spread between years: about 6 overall, 26 for puts alone.

## Why this is the expected result

- Risk-neutral probabilities need a correction to forecast outcomes, and a
  simple transformation wins out of sample, on single stocks too (Fan,
  Taylor, Sandri 2018: best in 87% of likelihood comparisons).
- Fitted weights lose to fixed or equal weights because of estimation error
  (Smith, Wallis 2009); that is what the 20 methods showed.
- Option-selling premia sit inside very wide sampling error: years of gains,
  a few weeks of losses (Broadie, Chernov, Johannes 2009, on index puts). Three
  fair years cannot separate a put premium from luck.
- Against us, on a different target: machine learning and the implied minus
  realized volatility gap do rank single-stock option returns across stocks
  over 25 years (Bali et al. 2023; Goyal, Saretto 2009).

## Proposal

1. **Forecast (changed):** puts use the smile market probability p_s as it is.
   Calls use logit p = logit p_s + f(x), f = the existing start-from-market
   LightGBM correction (46 features, not refitted). This replaces a_put = 0.2
   with a market-derived adjustment and nothing fitted on the put side.
2. **Fallback if the owner prefers the smaller worst quarter:** keep the
   locked rule (1.0 / 0.2 on the flat market).
3. **Benchmark:** report against both the flat and the smile market. Against
   the smile market the forecast's edge is calls only.
4. **Claim:** "better than the market on average on 2018-2022, chosen on those
   years, not proven". No further tuning on 2018-2023.
5. **Risk:** losing quarters are handled in the portfolio (copula, MIO
   sizing), as the owner decided on 2026-12-09.
6. **Clean test:** score the frozen forecast once on 2024-2025 when the owner
   unseals it. Until then the copula work can use it as the working forecast.

## Tie to the copula (Path A0014)

The copula memo of 10 December ran on the retired 9-feature classifier and
stopped on one finding: its probabilities sat near 10% every quarter while 3%
to 27% of flagged options finished in the money. The same check on today's
forecasts, every flagged row, percent:

| | 2020 Q1 | Q2 | Q3 | Q4 | 2021 Q1 | Q2 | Q3 | Q4 | 2022 Q1 | Q2 | Q3 | Q4 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Realized | 26.7 | 2.7 | 5.2 | 5.2 | 11.8 | 8.3 | 11.4 | 22.2 | 17.7 | 15.8 | 13.9 | 8.4 |
| Flat market | 15.9 | 16.4 | 15.0 | 14.6 | 16.7 | 16.1 | 15.6 | 15.4 | 14.3 | 14.2 | 13.6 | 12.9 |
| Locked rule | 14.5 | 14.6 | 13.8 | 13.2 | 15.0 | 14.6 | 14.5 | 14.2 | 12.7 | 12.6 | 12.2 | 11.6 |
| Proposed | 13.0 | 13.2 | 13.3 | 13.1 | 15.6 | 14.8 | 14.2 | 14.1 | 12.9 | 12.8 | 11.9 | 11.6 |

- **No forecast tracks the quarterly swings, the market's own included**
  (correlation of predicted with realized across the 12 quarters: about 0 for
  all three). The swings are market-wide shocks after the quote day.
- So "check that the probabilities move with volatility" cannot be the gate
  for the copula rerun: nothing we have passes it. The quarterly swings have to
  come from the dependence model (joint tails, a market factor), which is the
  copula memo's own second step.
- **What changes for the copula:** its input becomes this forecast in place of
  the 9-feature classifier. The predictions are not yet registered as a
  source; the four `joint-scenarios-w<Y>.json` point at the old ones. 2023's
  outcomes were used for the locked rule only.

## Path text (applied 2026-12-11 on the owner's instruction)

- **A0013:** "Retired 2026-12-11: the 2026-12-07 classifier (setting r2_60, 9
  features) is superseded by A0015; its document is in
  docs/explanations/archive/itm-classifier-20261207/", locked N.
- **A0015 (new), ITM forecast:** "Owner 2026-12-11: puts = smile market
  probability (straight-line implied-volatility fit per chain, nothing fitted
  on outcomes); calls = that plus the correction of a LightGBM started from
  the flat market probability (46 features, setting sobol_03, fitted each year
  on rows quoted and expired before it). Scored by log loss against the flat
  market on flagged cells: year-equal means, errors clustered by expiry week.
  Chosen on 2018-2022, not proven; quarters may be lost to the market for a
  higher average; no further tuning on 2018-2023; scored once on 2024-2025
  when unsealed." Files: docs/explanations/itm-forecast.pdf; this memo;
  configs/decisions/itm-w2022/choice-features.json and choice-hpo.json. Locked Y.
- **A0014, Joint scenarios (copula):** "Owner 2026-12-07, updated 2026-12-11:
  first model is a Student t copula from julia/DskitCopulas (Gaussian and
  independence as controls). For a scored year, dependence is measured on
  daily stock returns from 2017-01-01 to 31 December of the prior year, using
  all of a stock's sessions (dependence only); a stock needs 125 trading days.
  Shrinkage and degrees of freedom are chosen by forward quarterly holdout,
  the same rule every year. Mixed expiries: daily correlation times the square
  root of shorter over longer horizon. Payoffs: the ITM forecast (A0015) on
  flagged options decides crossing; depth comes from pooled prior-year
  history. Built (ADR-0331 amendments 2-3) and scored on 2020 and 2021 with
  the retired classifier: Student t beats independence in both years and
  Gaussian in 2020 only; not production-ready. Next: register the A0015
  predictions and rerun 2020-2023. No forecast, the market's included, tracks
  the quarterly swings of the in-the-money rate, so those are tested in the
  dependence model (joint tails, recent-data correlations), chosen on earlier
  years only. 2024-2025 stays sealed." Files add:
  docs/memos/2026-12-10-joint-scenarios-2020-2021.md;
  index_options/joint_runs.py; configs/joint-scenarios-w2020..w2023.json.

## Limits

- Features and settings were chosen on 2017-2021; the shares after seeing
  2020-2022. 2023 was scored once and is spent; the proposed forecast was
  never scored on it (owner: leave 2023 out).
- The calls-only choice was made after seeing 2018-2022; about 35 variants
  were scored on these years in all.
- The smile fit needs 3 strikes per chain; the copula design asks for
  probabilities on unflagged strikes too, where it is untested.
- Standard errors cluster by expiry week and ignore the search, so they are
  too small. Five expiry weeks outweigh the whole put gain.
- Log loss is not profit: no costs, sizing or correlation are in these numbers.
- Most cited literature is on indexes and on returns; 7 of the sources were
  opened, 4 re-checked, the rest rest on snippets (see the research note).

## Status and handoff

**Accepted by the owner on 11 December 2026** ("Let's go with the new work"): the
forecast of Proposal item 1 replaces the 9 December rule. Path A0013 (retired),
A0014 (updated) and A0015 (new) were written with the text below on the owner's
instruction. Proposed text if accepted: "A00xx: ITM forecast: puts = smile
market probability (linear implied-volatility fit per chain); calls = that
plus the start-from-market LightGBM correction; chosen on 2018-2022, not
proven; no further tuning on 2018-2023; risk handled in the portfolio; scored
once on 2024-2025 when unsealed (owner 2026-12-11)". Path A0013 (the 9-feature `r2_60` classifier) is outdated and its document is archived; proposed replacement text for A0013: "Retired 2026-12-11: the 2026-12-07 classifier (setting r2_60, 9 features) is superseded by the ITM forecast row; its document is in docs/explanations/archive/itm-classifier-20261207/", locked N. Method document: `../explanations/itm-forecast.pdf`. Code, tables and logs:
`data/2026-12-08-itm-reselect-2022/`, `data/2026-12-10-itm-methods-2018-2022/`
(`skew.py`, `score_skew.py`, `score-skew-detail.log`, `monitor_power.py`,
`demand_fit.py`). Predictions: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/methods/`.
