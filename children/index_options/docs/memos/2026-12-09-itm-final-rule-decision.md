# ITM final forecast rule: decision (owner, 2026-12-09)

Decided by Russell on 9 December 2026, after the 2017-2021 reselection
(`2026-12-09-itm-reselect-2022.md`) and an independent review by Claude Fable
5.2. Numbers reproduced by Claude Opus 5.5 from the raw per-row predictions.

## TL;DR

The final forecast is the market's probability plus a classifier's
correction: the full correction for calls, one fifth of it for puts. The owner
accepts losing some quarters to the market for a higher average. The share
check on 2018-2022 picked 0.80 / 0.25; the owner left the choice to Claude, who
kept 1.0 / 0.2. Scored once on 2023 (2026-12-10): slightly better than the
market (-0.0026, t -1.6, not significant) and no better than the market
recalibrated on 2020-2022 (+0.0009, t 1.3).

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

## Share check, 2018-2022 (2026-12-10)

Ran steps 1 and 2 only. Frozen variant: model A, 46 features, `choice-hpo.json`
(`sobol_03`), 15% row sample, seed 20261208; five yearly fits on the Mac. The
2020-2022 predictions reproduce the ones the rule was chosen on (2,596,804
rows, largest logit difference 2e-13). 4,772,455 rows scored, 17 stocks excluded.

The rule (1.0 / 0.2) minus the market, log loss, negative = better:

| 2018* | 2019* | 2020 | 2021 | 2022 | Year-equal 2018-2022 | Year-equal 2020-2022 |
|---|---|---|---|---|---|---|
| -0.0100 | -0.0085 | -0.0085 | -0.0035 | +0.0006 | -0.0060 (SE 0.0011) | -0.0038 (SE 0.0016) |

Share picked by the fixed rule (smallest within one SE of the best):

| Window | Calls: best / picked | Puts: best / within one SE / after the 0.25 cap |
|---|---|---|
| 2018-2022 (the plan's window) | 0.95 / **0.80** | 0.50 / 0.35 / **0.25** |
| 2020-2022 only | 1.30 / 1.15 | 0.25 / 0.00 / 0.00 |

- **The check does not confirm 1.0 / 0.2 exactly.** The put answer depends on
  the two starred years. *2018 and 2019 have no cell test of their own; they
  use the 2020 cells, flagged on 2017-2019 outcomes, which favours a larger
  correction. Without them the put share picked is 0.
- The difference is small: 0.80 / 0.25 scores -0.0068 on 2018-2022 and -0.0038
  on 2020-2022, against -0.0060 and -0.0038 for the locked rule. Both lose the
  same 4 of 20 quarters (2020 Q1, 2021 Q4, 2022 Q1 and Q2); worst +0.0217
  against +0.0169.
- Calls at 1.0 win every quarter of 2020-2022 but lose 2018 (+0.0023) and three
  of the eight 2018-2019 quarters.
- The standard errors cluster by expiry week and do not count the search over
  features, settings and shares on 2017-2021, so they are too small.

Code and table: `docs/memos/data/2026-12-08-itm-reselect-2022/`
(`validate_fit.py`, `validate_shares.py`, `shares.csv`). Models, predictions
and logs: `/home/russell/data/index_options/runs/itm-lgbm-reselect-w2022/v20261207/validation/`.

## The one score of 2023 (2026-12-10)

Shares kept at 1.0 / 0.2. Scoring code written before the fit; fitted on
10,085,220 rows before 2023; 587,391 flagged 2023 rows scored. Options expiring
in 2024 are sealed, so the fourth quarter holds only those expiring by 31
December. Log loss difference, negative = the rule is better, errors clustered
by expiry week (51 weeks):

| Rows | Rule | Market | Recalibrated market | Rule - market (t) | Rule - recalibrated (t) |
|---|---|---|---|---|---|
| All 587,391 | 0.1794 | 0.1820 | **0.1785** | **-0.0026 (-1.6)** | **+0.0009 (+1.3)** |
| Calls 353,210 | 0.1922 | 0.1918 | 0.1959 | +0.0004 (+0.1) | -0.0037 (-5.4) |
| Puts 234,181 | 0.1600 | 0.1671 | 0.1522 | -0.0071 (-13.2) | +0.0079 (+5.1) |

By quarter against the market: -0.0077, +0.0003, -0.0069, +0.0065 (Q4 t +1.0,
all calls: +0.0176, realized 11.1% against 6.1% said by the market).

- **Not proven better than the market.** Puts carried 2023; calls, the part
  that won 12 of 12 quarters in 2020-2022, came out even.
- **The call/put pattern reversed from 2022**, as it did between 2021 and 2022.
- The recalibrated market (two numbers per side, no features) does as well
  overall, so the 46 features showed no gain over it in 2023.
- Errors treat expiry weeks as independent; overlapping lives make them too
  small. 2023 was also not untouched: the older model was scored on it.

2023 is spent: no share or setting may now be chosen on it and called validated.
Outputs: `validation/score-2023.csv` under the run folder above.

## Twenty other methods, 2018-2022 (2026-12-10)

The owner asked for at least 10 methods in every year 2018-2022, 2023 left out.
Claude Fable 5.2 fixed the list before scoring and ran 13 (18 variants); Opus
5.5 reproduced its main rows and ran its other six plus a seventh (R7).
**None beats the rule on 2020-2022, and none beats the market in 2022.** Log
loss minus market, year-equal means:

| Method | 2018* | 2019* | 2020 | 2021 | 2022 | 2018-2022 | 2020-2022 |
|---|---|---|---|---|---|---|---|
| **Rule (1.0 / 0.2)** | -0.0100 | -0.0084 | -0.0085 | -0.0035 | +0.0006 | -0.0060 | **-0.0038** |
| R5 rule, five models averaged | -0.0097 | -0.0084 | -0.0087 | -0.0035 | +0.0008 | -0.0059 | -0.0038 |
| R7 half recalibration (all options) + rule | -0.0186 | -0.0213 | -0.0154 | -0.0037 | +0.0096 | -0.0099 | -0.0032 |
| R6 trained on flagged cells | -0.0215 | -0.0209 | -0.0093 | -0.0038 | +0.0055 | -0.0100 | -0.0025 |
| R4 recalibration (all options) + trees | -0.0200 | -0.0275 | -0.0168 | -0.0016 | +0.0173 | -0.0097 | -0.0004 |
| R2 realized volatility mix | -0.0185 | -0.0257 | -0.0151 | -0.0006 | +0.0159 | -0.0088 | +0.0001 |
| R3 conditioned on vol premium | -0.0182 | -0.0255 | -0.0153 | +0.0010 | +0.0176 | -0.0081 | +0.0011 |
| R1 skew-aware market | +0.0008 | -0.0123 | +0.0530 | +0.0316 | +0.0189 | +0.0184 | +0.0345 |

*Cells flagged on 2017-2019 outcomes: favours any downward correction. R6 also
trains on those cells.

- The larger 2018-2022 gains come from the starred years. On 2020-2022 the
  gaps to the rule (R7 half + rule: +0.0006, SE 0.0026) are noise.
- R1 as specified fails mostly from noisy strike slopes: 6.5% of rows sit at
  the probability floor and carry 81% of its loss. Two repairs tried after
  seeing that still lose to the market on 2020-2022 (+0.0055, +0.0017).
- The seed does not matter: five models agree within 0.0002.

Specifications, code and all rows: `docs/memos/data/2026-12-10-itm-methods-2018-2022/`.

## Status

Locked rule unchanged (1.0 / 0.2), validation plan finished. Path row
is owner-only; proposed text: "A00xx: ITM final forecast = logit p_mkt +
a·f(x), f from the start-from-market LightGBM; a_call 1.0, a_put 0.2; quarters
may be lost to the market for a higher average (owner 2026-12-09)".
