# ITM forecast: final proposal (2026-12-11)

Written by Claude Fable 5.2 for the owner's decision. Evidence:
`2026-12-09-itm-final-rule-decision.md` (the rule, the share check, the one
2023 score, the 20 methods) and the literature check
`../research/stock-options/2026-12-11-itm-premium-instability-literature.md`.
Nothing new was run for this memo.

## TL;DR

Keep the locked rule as the forecast, stop searching for a better one on
2018-2022, and move the effort to the portfolio stage. The rule beats the
market on average but is not proven better; the literature says that is the
expected state after three to five years, and that a fixed, shrunken
correction is the right shape.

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
- **Not run:** a smoothed-smile market probability; no score on 2024-2025
  (sealed, Path A0003).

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

1. **Forecast:** keep logit p = logit p_mkt + a·f(x), a_call 1.0, a_put 0.2,
   f = the start-from-market LightGBM on 46 features. No retuning of shares,
   features or settings on 2018-2023.
2. **Claim:** "better than the market on average, not proven". Downstream
   stages treat the edge as small and uncertain.
3. **Risk:** losing quarters are handled in the portfolio (copula, MIO sizing),
   not by further forecast changes. This follows the owner's 2026-12-09
   decision.
4. **Monitor, do not re-fit:** report the rule against the market by quarter;
   a pre-set breakdown test (two consecutive years worse than the market, or a
   fluctuation test as in Rossi 2013) triggers a review. The trigger is the
   owner's to set.
5. **Clean test:** the only untouched evidence is 2024-2025. Score the frozen
   rule there once, when the owner unseals it; nothing may be chosen on it.
6. **Optional, bounded (one run each, owner's call):** (a) a smoothed-smile
   market probability as benchmark and starting point; (b) a simulation of how
   many years separate the put correction from zero; (c) a winner's-curse
   corrected estimate of the flagged-cell premium (Andrews et al. 2024). None
   is expected to change item 1.

## Limits

- Features and settings were chosen on 2017-2021; the shares after seeing
  2020-2022. 2023 was scored once and is spent.
- Standard errors cluster by expiry week and ignore the search, so they are
  too small. Five expiry weeks outweigh the whole put gain.
- Log loss is not profit: no costs, sizing or correlation are in these numbers.
- Most cited literature is on indexes and on returns; 7 of the sources were
  opened, 4 re-checked, the rest rest on snippets (see the research note).

## Status and handoff

Proposal only; no decision recorded. Path rows are owner-only. Proposed text if
accepted: "A00xx: ITM forecast = logit p_mkt + a·f(x), f from the
start-from-market LightGBM, a_call 1.0, a_put 0.2; better than the market on
average, not proven; no further tuning on 2018-2023; risk handled in the
portfolio; frozen rule scored once on 2024-2025 when unsealed (owner
2026-12-11)". Code and tables: `data/2026-12-08-itm-reselect-2022/`,
`data/2026-12-10-itm-methods-2018-2022/`.
