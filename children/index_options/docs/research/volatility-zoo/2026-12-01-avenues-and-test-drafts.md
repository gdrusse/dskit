
Draft, 2026-12-01. Nothing here was run at scale, built or registered. Follows research action A1656.

## Question

Which of the eight avenues can give a forecast better than the option-implied distribution on the 2020-2023 walk-forward folds, is the gain volatility skill (spread and tails) or only a direction lean, and what workflow and pre-registered test would settle each survivor?

## Finding

No avenue has evidence of volatility skill today: on a direction-free (folded) score every zoo cell is at or below the market, a perfect in-year rescale of the market's spread would gain only 0.25% (SE 0.41), and the market's spread error changes sign from year to year, so the first experiment is to build the direction-free score and the recalibrated-market benchmark, and only event and intraday inputs deserve a gated test after that.

Numbers marked "proxy" are mine: best cell s2-i0-la-gaussian3-free, validation rows of folds 2-5 (188,018 rows), centre-neutral curves at the 0.5-spaced knots, |z| ≤ 2.5, SE by quote month. Directional proxy reproduces A1656 (0.53 against the evaluator's 0.56; years 1.13 / 1.04 / -0.85 / 0.75). Folded proxy: G(a) = F(a) - F(-a) scored against 1{|y| ≤ a}, a = 0.5 ... 2.5.

| # | Avenue | Verdict | Evidence | Volatility or direction | Data available? | Cost |
|---|---|---|---|---|---|---|
| 1 | Recalibrate the market | Partly: confirmed as a cheap benchmark, refuted as volatility skill | A1656: PIT map 0.28 directional. Mine: walk-forward folded rescale 0.00 (SE 0.12); market spread error at a = 1.5: +0.008, -0.035, +0.010, -0.016, 0.000 in 2019-2023 (no stable sign). Literature gain is the risk-premium (location and skew) correction | Direction only | Yes, no new data | Small; some code |
| 2 | Event calendar | Partly: untested; the one avenue aimed at spread | Dubinsky et al. 2019: the option-implied earnings move is large and informative, so the market already prices events; an edge needs the market's event width to be biased. Panel has no event column; term_slope_prev (in I2) did not help (I2 vs I0 folded -0.06, SE 0.12) | Volatility, if anything | Theta Data has no earnings or macro calendar (dividends and splits only). An event flag can be derived from Theta chains we hold (event_kink_h; ChainEventDetector is retrospective and unusable as an input) | Medium: new panel version |
| 3 | Intraday realised volatility | Weak: claim overstated | Blair, Poon, Taylor 2001: intraday returns add nothing significant beyond implied volatility; Busch et al. 2011: implied volatility adds to realised, not the reverse. Ours: daily realised inputs (I1: rv_1..rv_66, up/down, implied minus realised) are worse than I0, directional -0.06 (SE 0.05), folded -0.06 (SE 0.12) | Volatility | Theta Data serves stock intraday bars (history depth by plan: about 2016 on Standard; unverified for our plan). Our connector pulls end-of-day only | Medium-high: connector change, pull, panel version |
| 4 | Market-wide state | Refuted for volatility level; rates and trend untested | Mine: state = cross-sectional median chain_atm_iv, terciles from prior years. State-conditioned rescale -0.14 (SE 0.19), negative in all 4 years. The lean pays most in the high-volatility state (2020 +2.05, 2021 +2.41, 2023 +1.49) and 2022 was 89% high-volatility with -0.70: this state would have raised the 2022 lean, not flipped it | Direction; one falling year cannot test it | Index prices and own index IV already onboarded from Theta (theta-prices-index-daily, theta-own-iv-index-daily); Theta has a rate end-of-day endpoint; index history depth depends on plan | Medium |
| 5 | Breadth | Refuted as stated | Random name subsets, month-cluster SE: directional 0.468 (8 names), 0.435 (16), 0.425 (32); folded 0.329, 0.287, 0.258. 4x the names cuts the directional SE about 10%, not 50%: the error is a common factor (A1656: 8 of 32 names positive in 2022) | Same lean | Theta covers it; only 32 of 35 names passed the quote-quality rules; A0009 limits names to the locked 166 | High |
| 6 | Longer DTE | Refuted | Directional gain 0.10 / 0.40 / 0.60 / 0.72 by horizon (claim reproduced) with SE 0.27 / 0.37 / 0.47 / 0.57, so t ≤ 1.3; folded -0.12 / -0.08 / -0.02 / -0.10. It is the lean growing with horizon; the 2022 loss grows too | Direction | n/a | n/a; choosing a horizon after seeing this conflicts with A0002 and A0006 |
| 7 | Lean-free training | Confirmed as a measurement, not an edge | Folded gain of 8 cells: -0.03 to -0.32, none positive overall; best cell -0.60 / +0.25 / +0.11 / 0.00 by year | Defines the volatility test | Yes | Small; code for the metric |
| 8 | More tuning or architectures | Confirmed: nothing | 33 cells span 0.26-0.58 directional, all within one SE (0.25-0.31); folded ≤ 0 for all checked | None | Yes | Days, no gain |

Power warning: folded month-cluster SE is about 0.26, so gain/SE ≥ 2.5 needs a folded gain near 0.65%, more than twice what a perfect yearly spread correction offers. A pass requires row-level spread skill; expect failures and plan the stop.

## Drafts

### Common test (pre-registered before any run)

- Rows: the 187,805 roster rows of eval/final-brier, folds 2-5, unchanged. Nothing dated 2024 or later (A0003); the holdout opens once, only for a promoted recipe (A0004).
- Primary P: listed-strike Brier gain over market° (B_brier, as the evaluator computes it).
- Direction-free companion V (folded listed-strike Brier): for each listed strike with standardized distance a = |z|, probability G(a) = F°(a) - F°(-a), outcome 1{|y| ≤ a}, squared error averaged over the row's listed strikes; F° is the centre-neutral curve, read at -a by the scorer's own interpolation. Gain = 1 - mean(model) / mean(market°). A pure left-to-right shift of mass leaves V unchanged.
- Comparison set: market°, the recalibrated market (once built), s2-i0-la-gaussian3-free.
- Pass, all required: P and V both > 0 overall and in ≥ 3 of 4 years; V gain / SE ≥ 2.5 with quote-month clusters (Bonferroni for up to 8 candidates at one-sided 5%; a plain 2.0 only if one candidate is ever tested); V > 0 against the recalibrated market too; A0007 on B_brier (3 of 4 years, 3 of 5 regimes); gates G1-G5; the evaluator's null pass count reported beside the result.
- Stop: an avenue stops at its first failed gate, with no retuning and no second variant. The programme stops when D0, D1 and D2 have failed; conclusion "no volatility edge over this market on these names".
- Path: V as a gate is a wording change to A0005/A0007 (owner). Until then V is reported beside P and the pass above is a proposal.

### Validation stage for any new input (owner instruction; template = fifth panel v20261128)

1. Source: Theta Data through dskit/onboarding/libs/thetadata.py, with a declared exclusive end of 2024-01-01.
2. Onboarding in a new root: dskit.onboarding register-source, acquire (backfill), validate, certify, publish, journal actions as A1565-A1569.
3. New panel version planned and registered with storage_catalog.py, built on D: under storage_guard; SHA-256 recorded; the generator's panel block and source pins updated in a new settings.json.
4. Per-year fill reports 2017-2023 (as A1570-A1576): rows with any filled input reported; no imputed inputs. An input under the coverage floor is dropped or its rule fixed; alarmed batches stay out.
5. inputs-removed.json updated; accept-panel run.
6. Independent actual-input audit by a second model (reproducer as build/audit_inputs_independent.py): prior columns preserved exactly on shared keys, new columns recomputed from raw, zero unresolved findings.
7. Only then does a fit document name the column.

### D0. Direction-free score and recalibrated-market benchmark (avenues 1 and 7) - first

- Hypothesis: the walk-forward recalibrated market captures the lean (P > 0) and shows V ≈ 0; if so, every later claim must beat it on V.
- Workflow:
  1. ADR-0335 amendment, approved before code: (a) metric V in the evaluator's metric set (children/index_options/index_options/volatility_zoo_scores.py, array owner in dskit/pipeline/libs/cdf_metrics.py); (b) StrikeRegionScores writes the recalibrated-market curve to rows.parquet (owed under ADR-0335 Revision 3 item 3; CDFExperiment already fits it per fold). Sweep first; test-first.
  2. Configuration only: a cdf_grid_methods document with kind pit_map on the market component, learning rule prior_validation, then a rolling variant; make_eval_doc.py with recalibrated_market present and one market_only candidate.
  3. One lean-free control cell: s1-i0-la refit with mirrored rows (each row also presented with -y and the mirrored market quantiles). Needs an option on CDFExperiment (dskit/pipeline/libs/cdf_experiment.py); skip if the amendment is refused.
- Data: none new. Compute: re-score 2 cells (about 20 min each), one evaluator run (15-30 min, 9.5 GiB, alone), one Gaussian fit (5-8 min). Fits and scoring may run side by side; the evaluator alone.
- Test: the common test for the recalibrated market and the mirror cell. Expected: P ≈ 0.3, V ≈ 0. V passing would be a surprise worth a second look, not a promotion.

### D1. Event inside the horizon (avenue 2)

- Hypothesis: when an earnings date lies inside the horizon the market's width is biased in a stable direction, and a flag lets the model correct it. An event flag carries no up or down information, so any gain should appear in V.
- Validation stage: no new vendor. New input event_kink_h (share of horizon implied variance concentrated before the front expiry; feature 29 of docs/research/distribution-modeling/2026-10-18-theta-chain-feature-engineering.md) from the onboarded theta-raw-chain-features, same-day information only. Thin names lack a bracketing expiry: such rows are filtered, never filled, and the fill report decides whether the input survives. An external earnings or FOMC/CPI calendar would need a non-Theta source with point-in-time dates: not proposed.
- Workflow:
  1. Gate without a network: location_scale grid method on the market with event_kink_h as the feature, prior_validation; pin μ = 0 (check that the kind allows it; otherwise a small option). Minutes.
  2. If the gate's V > 0 in ≥ 3 of 4 years: settings.json input set IE = I0 + event_kink_h, one Stage 1 cell (LA, gaussian3, fixed), step.sh / run_cells.sh, score, evaluate.
- Code: the panel builder's feature rule (ChainDayFeatures owner); the rest is configuration. Compute: one fit, one score, one evaluator run, under an hour.
- Test: common test; also V on rows with event_kink_h above its training median (stratum fixed now, by an input, not by outcomes).

### D2. Intraday realised volatility (avenue 3) - only if the plan covers 2017 onward

- Hypothesis: 5-minute realised variance over 1, 5 and 22 sessions predicts the row's spread error where daily realised inputs did not. Realised variance is unsigned; use no signed semivariance in the first test.
- Validation stage: Theta stock intraday bars for the 32 names, 2017-01-03 to 2023-12-31 (about 4.4 million 5-minute bars). The connector has end-of-day paths only: extend dskit/onboarding/libs/thetadata.py under an ADR-0263 amendment. Checks: session completeness per day, half days from Theta's calendar endpoint, split adjustment against the daily bars already validated, daily sum of squared returns against rv_1 (must correlate, must not be identical). Days with missing bars filter the row.
- Workflow: gate as in D1 (location_scale, feature log(intraday rv_22 / implied variance)); then input set IR = I0 + three intraday measures, one cell.
- Test: common test, plus IR against the existing I1 cell on V: no better than daily realised inputs means stop.
- Compute: pull hours (rate-limited); fit and scoring as D1.

### D3. Market-wide state (avenue 4) - last, gate only

- Hypothesis: index implied volatility level and term slope, and the rate level, predict the market's spread error. Restricted to scale (μ = 0), because a state-dependent lean cannot be tested with one falling year.
- Validation stage: theta-prices-index-daily and theta-own-iv-index-daily are onboarded; rates from Theta's end-of-day rate endpoint; the VIX index only if the index plan reaches 2017. All are date-keyed tables: a keyed_tables block in the panel configuration with max_age_days 0.
- Workflow: the location_scale gate only. My proxy with the vol-level state was -0.14, so the prior is a fail; a network cell only if the gate passes.

Not drafted: 5 (revisit only after some candidate passes V; then more names shrink the folded SE about 12% per doubling), 6 and 8.

### Order and rough calendar

1. D0: amendment, code, review 2-3 days; runs half a day. Everything else depends on V and the benchmark.
2. D1: panel version and validation 2-3 days; gate and cell 1 day.
3. D2: confirm the plan's history depth first (a refusal ends it); connector, pull, validation 1-2 weeks.
4. D3: 1-2 days, after D1.
One evaluator at a time; fits and scoring in parallel where memory allows; outputs on D:.

## Sources

Scripts: /tmp/claude-1000/-home-russell-dskit/5b94c2ee-bda6-4617-b6aa-da980d848c76/scratchpad/a1.py and a2.py in the same folder. Data: /mnt/d/volatility-zoo-wf-20261130/zoo/scores/<cell>/rows.parquet (y, model_cdf_*, market_cdf_*, band = val, quote and settlement before 2024-01-01); eval/stage1-la, stage1-ld, stage23-i0, final-brier leaderboard.csv; panel frame.parquet columns chain_atm_iv, rv_22, implied_minus_realized_variance, term_slope_prev, same bounds at the read call. Literature from abstracts and search summaries, not full texts. Theta Data plan details from public documentation and a third-party SDK index; our own plan was not checked.

- Liu, Shackleton, Taylor, Xu (2007): https://research.nottingham.edu.cn/en/publications/closed-form-transformations-from-risk-neutral-to-real-world-distr/
- Shackleton, Taylor, Yu (2010): https://eprints.lancs.ac.uk/id/eprint/45542
- Blair, Poon, Taylor (2001): https://econpapers.repec.org/RePEc:eee:econom:v:105:y:2001:i:1:p:5-26
- Busch, Christensen, Nielsen (2011): https://econpapers.repec.org/RePEc:eee:econom:v:160:y:2011:i:1:p:48-57
- Dubinsky, Johannes, Kaeck, Seeger (2019): https://doi.org/10.1093/rfs/hhy060
- Bollerslev, Tauchen, Zhou (2009): https://scholars.duke.edu/publication/732839
- Theta Data stock intraday bars: https://docs.thetadata.us/operations/stock_history_ohlc.html
- Theta Data index bars: https://docs.thetadata.us/operations/index_history_ohlc.html
- Theta Data subscriptions (history depth by plan): https://docs.thetadata.us/Articles/Getting-Started/Subscriptions.html
- Endpoint index (rates, calendar, dividends and splits; no earnings): https://userfrm.github.io/ThetaDataDx/llms.txt

Independent check (main session, 2026-12-01): on the 188,018 validation rows of s2-i0-la-gaussian3-free (zoo/scores rows, folds 2-5, band val), knot Brier at |z| <= 2.5 gives directional +0.66% (2020 1.39, 2021 1.31, 2022 -1.07, 2023 0.93) and folded -0.07% (-0.60, +0.25, +0.11, 0.00) against market°, confirming no direction-free edge.
