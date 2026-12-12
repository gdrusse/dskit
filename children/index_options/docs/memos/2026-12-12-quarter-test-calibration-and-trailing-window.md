# Close-out of the forecast and copula concerns: quarter test, calibration check, trailing window

Recorded 12 December 2026 by Claude Fable 5.2 (lead; code by Claude Opus 5.5,
reviews by Claude Sonnet 5.5). Report only; no pass rule. Read beside
`2026-12-11-joint-scenarios-accepted-forecast-2020-2023.md` and the research
notes in `docs/research/itm-forecast-and-copula-concerns/`.

## TL;DR

Three small builds answered three questions. (1) Tested on one value per
quarter, the accepted forecast's gain over the flat market is not established
overall (p 0.27), but it is on calls (p 0.001). (2) A three-parameter
calibration of the smile probability is not better than the accepted rule and
swings much more; the rule stays. (3) A two-year window for the copula's
history changes almost nothing; the joint-tail error does not come from old
crash data. The forecast and the 11 December scenarios stand as the inputs for
the optimizer stage.

## What was built (ADR-0342 amendment 2, ADR-0331 amendment 5; owner approved 12 December)

- **dskit:** `sign_flip_test` in `dskit/pipeline/stats.py`; `PairedBinaryScore` reports `quarter_test` in every scope when `quarters_of` is set (equal-quarter mean, t, exact two-sided sign-flip p).
- **Child, JSON only:** `itm-calibration-template.json`, `workflow-itm-calibration.json`, `itm-calibration-args.json`, `itm-calibration-score-2018-2022.json`. Four documents, not the two first planned: the forecast template fixes its estimator and no forecast document may change (all are byte-identical to before).
- **Child code:** optional `ranks.trailing_days` in `JointRunPlan`; documents `joint-scenarios-w<Y>-trailing.json` (730 days, fixed before any run), each differing from its 11 December twin only in name, notes and that key.
- **Review:** every slice RED then GREEN, one Sonnet lens each, one final lens on the merged branch. Open Critical or Major: none. One Major was found and fixed (no document stated how the calibration-against-rule number is computed; the recipe is now in the score document's notes). Mutations noticed: calibration 79 of 79, quarter test 33 of 38 then the five gaps closed, trailing window 25 of 30 (three equivalent, one on a line older than the change, one gap closed).

## 1. Quarter-level test of the accepted forecast (2020 to 2022, twelve quarters)

Mean log-loss difference against the flat market; negative is better. From the
saved score of 11 December, through `sign_flip_test`.

| Scope | As reported 11 December | Equal-quarter mean | t (11 df) | Sign-flip p | Quarters worse |
|---|---|---|---|---|---|
| All flagged options | -0.0058, t -2.94 (163 expiry weeks) | -0.0053 | -1.19 | 0.27 | 5 of 12 |
| Calls | | -0.0070 | -5.10 | 0.001 | 1 of 12 |
| Puts (smile alone) | | -0.0045 | -0.91 | 0.40 | 5 of 12 |

Outcomes inside a quarter share one market move, so the quarter-level column is
the fairer one. Quarters are themselves only roughly independent. The split by
type was not stated before looking; read it as supporting evidence.

## 2. Calibration check (2018 to 2022; nothing made or scored for 2023)

Model: logit p = a + b x logit(smile) + c x is_call, fitted each year on the
forecast's own panel, windows, seeded 15% sample and scored rows. Five fits,
16 to 22 seconds and 2.8 to 3.0 GB each; lbfgs converged in 9 or 10 iterations;
row counts equal the forecast's every year. b ran from 1.06 to 1.19.

| Mean log-loss difference against the flat market | 2018 | 2019 | 2020 | 2021 | 2022 | Worst quarter |
|---|---|---|---|---|---|---|
| Calibration | -0.0197 | -0.0286 | -0.0160 | -0.0041 | +0.0133 | +0.0800 (2020 Q1) |
| Rule in force (A0015) | -0.0082 | -0.0185 | -0.0117 | -0.0053 | -0.0005 | +0.0283 (2020 Q1) |

**The reading rule, fixed before the run** (twelve quarterly differences,
calibration minus rule, 2020 to 2022): mean +0.0044 (calibration worse), t 0.66,
sign-flip p 0.53. By the rule as written, no difference is detected between the
boosted model and a three-parameter calibration over all options.

What the split shows (not pre-stated): on calls the rule beats the calibration
(mean +0.0060 for calibration minus rule, p 0.0005); on puts nothing separates
(p 0.57). The calibration's slope above one stretches the market's probabilities,
which pays in calm years and costs heavily in a crash and in 2022. A0015 is
unchanged.

## 3. Copula with a two-year trailing window (2020 to 2023)

Same forecast, cells, snapshots and settings grid as 11 December; only the rank
history's start moves. Pilot first (2022, fold 2021Q4: 2.5 minutes, 321 stocks,
none absent). Code `93979791`. Settings chosen were the same as 11 December
(t with 8 degrees of freedom in 2020 and 6 after; shrinkage 0 every year).

| Year | Count CRPS, t: window / 11 Dec | Loss CRPS, t: window / 11 Dec | Pairs realized | Pairs simulated, t: window / 11 Dec | Minutes | RAM | Disk | Identity |
|---|---|---|---|---|---|---|---|---|
| 2020 | 51.5 / 52.1 | 795 / 804 | 50,206 | 44,884 / 42,934 | 25 | 6.2 GB | 2.9 GB | `4b567300…` |
| 2021 | 23.2 / 23.3 | 415 / 416 | 5,835 | 9,740 / 9,677 | 21 | 3.6 GB | 2.3 GB | `5c022f87…` |
| 2022 | 22.6 / 22.7 | 424 / 423 | 10,485 | 16,180 / 16,061 | 38 | 4.7 GB | 5.1 GB | `7c463900…` |
| 2023 | 9.5 / 9.5 | 61.5 / 61.3 | 5,423 | 13,697 / 13,216 | 62 | 6.4 GB | 8.7 GB | `43874110…` |

Outputs: `/home/russell/data/index_options/runs/joint-scenarios/v20261212-trailing/w<Y>/run/`.
No excluded stock in any history or among flagged rows. The t arm still beats
independence on the count every year.

- **Reading.** A small gain in 2020 and nothing after. Too many joint pairs are still simulated in 2021 to 2023, slightly more than before. The error is therefore not old crash data in the correlation; the flat single-stock probabilities remain the likely cause (research note `joint-dependence`).
- **Not like for like.** The horizon table is measured over the final record's sessions, so with the window it covers two years, not the history since 2017; do not compare its rows across the two runs.
- **Not a clean test.** All four years had already been scored.
- **Not as planned.** The guard refused 2021 three times on Windows memory while 2023 ran; it was queued behind the other lane and ran at the same declared peaks. Nothing was written by a refused launch and no reserve was changed. Disk stayed inside the declared peaks.

## Limits kept

Every read is bounded below 2024. No imputation; the 17 doubtful stocks stay
out. Nothing was tuned: one calibration model and one window length, both
stated in the ADR before running. The forecast was not scored on 2023.

## Open

1. Owner: which scenarios feed the optimizer. The two sets are nearly the same; the 11 December ones follow Path A0014 as written.
2. The calls-only edge is the forecast's real contribution; puts carry the smile alone.
3. Review Minors left: `sign_flip_test` raises OverflowError on absurd magnitudes; a `ranks` key with a typo is refused only after the data reads (as before the change); the calibration workflow would render a 2023 window if one were passed (the notes forbid it).
4. Carried from 11 December: `joint_runs` hashes the 22 GB panel on every run; the sweep tool's text pass times out.
