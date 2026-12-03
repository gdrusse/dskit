## Question

We re-ran T6 on the 191-name sample of Amendment 4 with the review fixes switched on: Amendment 5 bad-quote exclusions, point-in-time EFFR growth, and security ids that split a reused ticker. Does any conclusion change?

## Finding

No conclusion changes sign, and no cohort loses confirmation in any of the five combinations (clean-2x2-v20261203.json). The base run reproduces every saved summary, cell and crash file (regression-v20261203.json: 1,093 fields across 48 files).

- Dead names: once CHK and WLL are split at bankruptcy (12 to 14 symbols), confirmed cells fall from 16 to 5 with the COVID window excluded, and from 11 to 4 on the full sample. The dead-name support is thin.
- The 63 rule-chosen names (100 minus the original 32): the mean after-spread edge per confirmed cell rises from 0.068 to 0.089 percent of spot when bad-quote days are excluded (COVID window excluded). Point-in-time EFFR growth barely moves it (0.06833 vs 0.06826 with exclusions off).
- Correction: the README line "No test was run on next-100 or recon names" is wrong for six names (AVGO, BIDU, PANW, PYPL, UAL, NOW), which are in the original 32. See review-fixes-20261203/CORRECTIONS.md and AMENDMENT-6-DRAFT-v2.md.
- Test design, decided by the owner on 2026-12-03. These are decisions, not results:
  - Three stages: statistical tests find the strategy, a tail-only ML model handles risk, and the MIO sizes positions.
  - Single options only, with a decision per cell.
  - The first flag is set at mid; the final check is at the traded price.
  - Both buying and selling are open.
  - At-the-money IV is not interpolated: a row with no strike in the band is dropped.
  - Vendor IV is accepted, subject to a recomputation check.
- Still open (owner): standard errors and the multiple-testing rule. A research agent recommended empirical-Bayes shrinkage of cell estimates, all expiries with dependence-robust errors, and the full history including 2020 as the primary test, then confirmation on 2021-2023 with a false discovery rate. Amendment 6 is a draft only and must be rewritten around this design. The 2024-25 holdout stays sealed.

## Sources

- /mnt/d/survivorship-20261201/clean-rerun-20261203/ (README.md, out/clean-2x2-t6-v20261203.csv, out/clean-2x2-v20261203.json, out/regression-v20261203.json, AMENDMENT-6-DRAFT.md, AMENDMENT-6-DRAFT-v2.md, outputs.sha256)
- /mnt/d/survivorship-20261201/review-fixes-20261203/CORRECTIONS.md
- Pre-registration: /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md (unchanged)
