# All-day index trend rule (noise band): results

## Question

Rules: `2026-12-15-noise-band-prestatement.md` (approved 2026-12-14, confirmed
2026-12-15 after the gamma result, before the pull). Does the published all-day trend
rule on the S&P 500 earn more than nothing net of 1 bp a round trip on 2016Q1-2023Q4?

## Finding

**No lead: mean +0.0034 a quarter, t 0.56, sign-flip p 0.577, 17 of 32 quarters
positive. The lane closes; the recommendation is to hold the index (rule).**

| | Q1 | Q2 | Q3 | Q4 | Year |
|---|---|---|---|---|---|
| 2016 | -0.029446 | -0.005003 | -0.019753 | -0.003773 | -0.0580 |
| 2017 | -0.020035 | -0.021406 | -0.008629 | -0.028808 | -0.0789 |
| 2018 | +0.045274 | -0.017762 | -0.002735 | +0.056197 | +0.0810 |
| 2019 | +0.038695 | -0.046441 | +0.007414 | +0.017045 | +0.0167 |
| 2020 | +0.007079 | +0.010817 | +0.021151 | -0.044105 | -0.0051 |
| 2021 | +0.023062 | +0.022567 | +0.017823 | -0.067780 | -0.0043 |
| 2022 | -0.043748 | +0.082724 | +0.003985 | +0.062751 | +0.1057 |
| 2023 | +0.026519 | -0.015720 | +0.012430 | +0.027366 | +0.0506 |

Lane A (decoded rows), lane B (raw payloads, own scripts) and the lead's recompute give
the same 32 values to six decimals. 1,979 traded days of 2,027; 1.27 position changes a
day (the paper: about 1.3); a position on 60% of days. Stated before the run: about a 1
in 5 chance of a lead even if the published edge is true, so this is weak evidence
against the rule, not proof.

## Description only (not judged)

- Cost: gross +0.0073 a quarter, p 0.23; 0.2 bp +0.0065, p 0.29; 2 bp -0.0006, p 0.93.
- On the 12 quarters nobody had looked at (2016-2017, 2023): -0.0072, p 0.23, 3 of 12.
- Exit when the level re-enters the band: +0.0092, p 0.078, 18 of 32; on the 12 unseen
  quarters +0.0002, p 0.97. One of several variants: not a lead, and not to be pursued
  as one.
- Exit at 15:30: +0.0041, p 0.41.
- Close-to-close index return on the same days: +0.0412 a quarter, p 0.003, 26 of 32.

## Deviations and data

- `sign_flip_test` gives no p above 20 periods (`SIGN_FLIP_MAX_PERIODS`); the
  prestatement missed this. All p values for 32 quarters are the exact enumeration of the
  same statistic (meet in the middle), which equals the library on the 12-quarter subset
  (0.22900390625).
- The store carries rows on 15 US holidays of 2022-2023. Twelve have quotes frozen from
  about 11:30 and entered as traded days under the lead's brief; three have no bids.
  Without all 15: +0.0039, p 0.53, 17 of 32 (lanes and lead agree). No conclusion moves.
- Dropped days: 15 early closes, 11 with a missing level (among them 2019-05-14 and
  2019-08-28, empty at the vendor), 14 warm-up, 8 without a previous close.
- Levels are parity forwards from option mids, not traded SPY or ES prices, and were not
  checked against an outside index series.

## Evidence

Data: catalog asset `index_options:raw:theta-spxw-noise-band:v20261215` (7.2 GB,
293,839,938 rows with the gamma test's 15:30 and 16:00 stores; nothing dated 2024 or
later). Sources `configs/source-theta-spxw-quote-at-noise-band.json` and
`-noise-band-2016.json`. Scratch scripts (`laneA/`, `laneB/`, `lead/`) are not kept.
