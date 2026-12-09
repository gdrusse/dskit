# ITM final forecast rule: decision (owner, 2026-12-09)

Decided by Russell on 9 December 2026, after the 2017-2021 reselection
(`2026-12-09-itm-reselect-2022.md`) and an independent review by Claude Fable
5.2. Numbers reproduced by Claude Opus 5.5 from the raw per-row predictions.

## TL;DR

The final forecast is the market's probability plus a classifier's
correction: the full correction for calls, one fifth of it for puts. The owner
accepts losing some quarters to the market for a higher average. Not yet
validated out of sample: 2023 is scored once, by the plan below.

## The rule

    logit p = logit p_mkt + a_type · f(x),   a_call = 1.0,   a_put = 0.2

- `p_mkt`: Black-76 N(d2) at the mid (the 2026-12-07 benchmark).
- `f(x)`: LightGBM classifier on the in-the-money label, log loss, trained
  with `init_score = logit p_mkt`, so its trees are the departure from the
  market (model A of `adhoc_shrink.py`). Inputs: the 46 selected features.
- `a`: fixed shares; nothing is trained for them.

## Evidence (2020-2022 flagged cells, each year fitted on earlier years)

Log loss minus market (negative = better), from
`docs/memos/data/2026-12-08-itm-reselect-2022/` (`adhoc_shrink.py`, `frontier.py`):

| a_put | 2020 | 2021 | 2022 | Worst quarter | Quarters lost of 12 | All |
|---|---|---|---|---|---|---|
| 0 | -0.0009 | -0.0019 | -0.0018 | -0.0004 | 0 | -0.0013 |
| **0.2** | **-0.0085** | **-0.0035** | **+0.0006** | **+0.0169** | **4** | **-0.0050** |
| 0.4 | -0.0136 | -0.0030 | +0.0054 | +0.0368 | 5 | -0.0063 |

- **Calls:** a_call = 1.0 beats the market in 12 of 12 quarters; 1.0 vs 0 is
  -0.0069 (t -8.9). Optima per year 1.1-1.8, but above 1.0 gains at most
  0.0002, so 1.0.
- **Puts:** the best share swings by year (2020 0.9, 2021 0.25, 2022 0);
  equal-weighting the years gives 0.25; choosing on two years and scoring the
  third picks 0.05 / 0.5 / 0.7 and costs +0.026 when 2022 is held out. 0.4 vs 0
  is t -1.35. The put correction is mostly a level bet that puts are
  overpriced; the level changed sign by 2022. 0.2 keeps part of that premium
  and caps the damage; it is NOT significantly better than 0.
- **Why the forecast and not only sizing:** flagged rows are 73% puts; a_put =
  0 would show the optimizer no put edge. Stress-year losses are to be
  controlled in the portfolio (copula, MIO), not the forecast.

## Caveats

- The 46 features and the tuning were chosen on 2017-2021, so 2020-2021 are
  not out of sample for selection; only 2022 is.
- The model variant matters: on 2022 calls model A (15% sample) -0.0057, plain
  model B -0.0029, the full reselected `r2_03` only -0.0009 (t -1.2).
- Five expiry weeks (2020 W09/11/12, 2022 W03/20) outweigh the whole put gain.
- 2022 calls: a plain recalibration of p_mkt fit on 2020-2021 beat the model
  (-0.0072 vs -0.0057).

## Validation plan (fixed before any 2023 score)

1. Freeze the model variant (start-from-market, 46 features), the sample
   fraction and the LightGBM setting before fitting.
2. Confirm the shares on walk-forward 2018-2022: year-equal-weighted mean log
   loss, smallest share within one clustered standard error of the best;
   a_put capped at 0.25. Report if it disagrees with 1.0 / 0.2.
3. Score 2023 once: the rule, the market, and the market recalibrated on
   earlier years; by year, call/put and quarter; standard error clustered by
   expiry week.

## Status

Decision recorded; nothing new run. Path row is owner-only: proposed text
for the owner to approve, "A00xx: ITM final forecast = logit p_mkt + a·f(x),
f from the start-from-market LightGBM; a_call 1.0, a_put 0.2; quarters may be
lost to the market for a higher average (owner 2026-12-09)". Blocked: C: 1.6
GiB and D: under their reserves; the validation runs need space first.
