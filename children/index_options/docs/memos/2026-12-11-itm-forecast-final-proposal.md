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

Proposal only; the locked rule stands until the owner decides. Path rows are
owner-only. Proposed text if accepted: "A00xx: ITM forecast: puts = smile
market probability (linear implied-volatility fit per chain); calls = that
plus the start-from-market LightGBM correction; chosen on 2018-2022, not
proven; no further tuning on 2018-2023; risk handled in the portfolio; scored
once on 2024-2025 when unsealed (owner 2026-12-11)". Path A0013 (the 9-feature `r2_60` classifier) is outdated and its document is archived; proposed replacement text for A0013: "Retired 2026-12-11: the 2026-12-07 classifier (setting r2_60, 9 features) is superseded by the ITM forecast row; its document is in docs/explanations/archive/itm-classifier-20261207/", locked N. Method document: `../explanations/itm-forecast.pdf`. Code, tables and logs:
`data/2026-12-08-itm-reselect-2022/`, `data/2026-12-10-itm-methods-2018-2022/`
(`skew.py`, `score_skew.py`, `score-skew-detail.log`, `monitor_power.py`,
`demand_fit.py`). Predictions: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/methods/`.
