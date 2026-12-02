## Question

Amendment 4 of /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md: on 94 new names chosen from December 2016 data only (top 75 and bottom 25 of a mispricing score built from five frozen characteristics), does the T6 seller edge (selling out-of-the-money options held to expiry, confirmed 2021-2023 after costs) hold in each arm, and pooled with the Amendment 2 names, does seller overpricing rise with the score's characteristics, as predicted?

## Finding

T6 holds in both arms, but the control arm is at least as strong per name, and the cross-sectional prediction holds only at mid and only for three of five characteristics; after crossing the spread it reverses.

- T6, COVID window excluded (primary). High arm (72 names): 293 confirmed single-option cells against a sign-flip null 95th percentile of 1 (null mean 0.07); all seller side; 288 positive after bid/ask; mean after-cost edge +0.239% of spot per option (median +0.145); 53 names carry a cell. Control arm (25 names): 170 confirmed against a null 95th percentile of 0; all seller side; all 170 positive after costs; mean +0.145 (median +0.094); 17 names. Cells per name: 4.1 high, 6.8 control. Full sample (COVID included): 191 and 62 confirmed, after-cost means +0.175 and +0.073. Dropping the stopped-trading rows changes nothing material (292 and 170). Dead names with cells: ATVI, BBBY, CERN (16 cells, after-cost +0.276).
- Pooled tercile test (191 names: the two arms plus the Amendment 2 100's 82 kept and 12 recovered dead names; 29 dead names in all), monthly top-minus-bottom tercile of the seller edge over every single-option cell, 80 months, one-sided Bonferroni over five:
  iv_atm (high = more overpriced): mid +0.341 (t 6.6, p 9e-11, 7 of 7 years) holds; after bid/ask -1.230 (t -17.7).
  atm_rel_spread (high): mid +0.273 (t 7.0, p 6e-12) holds; after costs -0.827.
  otm_call_vol_share (high): mid +0.067 (t 1.9, p 0.15) does not pass; after costs -0.172.
  trade_size (low): mid -0.278 (t -6.9) the opposite of the prediction; after costs +0.870.
  spot (low): mid +0.352 (t 7.1, p 3e-12) holds; after costs -1.151.
  The prediction therefore holds at mid for 3 of 5 characteristics. After bid/ask the predicted-overpriced terciles are worse for the seller on the whole chain (wide spreads), and on the out-of-the-money wings alone the after-cost long-short is about zero (-0.04, -0.005, -0.005 for IV, spread and price, |t| below 1). The full sample gives the same signs and sizes.
- Delisted names apart: without the 29 dead names the signs are unchanged and otm_call_vol_share also passes at mid (+0.151, t 5.0); the dead names alone run strongly the other way on that characteristic. Among dead names, the high-IV and low-price terciles show the largest mid overpricing (+0.76 and +0.78) and the worst after-cost edge (-2.4 and -2.5).
- Crash risk (Amendment 3 construction, full sample, seller at the bid): high arm mean +0.156% per option, worst row -76.2 (an SWN call sold 2020-03-10), worst quote date -12.1 (2020-02-19), worst month -9.5 (2020-02), drawdown -281; the COVID window took back 41.5% of what was earned outside it. Control arm mean +0.064, worst row -50.8 (COF put), worst month -8.4 (2020-02), took back 60.4%. Both arms 2020 mean -0.59.

## Evidence

Pull and fix: 769 snapshots, 84.5 million rows (s1-s3 rc 0; s4 resumed 14:25-15:27Z, rc 0). The s4 stop was a restart duplicate: pull 137 committed a snapshot but failed in the staging cleanup on D: before its evidence and cursor were saved, so pull 138 re-pulled the same batch (byte-identical payload). The duplicate is kept and excluded (V0, resume_clean_pull rule); s4 was resumed from its untouched cursor by a driver copy whose verify checks the admitted set and tolerates only overlaps with an alarmed snapshot (validation/s4-duplicate.json, driver/verify_admitted.py). Excluded snapshots: that duplicate and one LNG date_coverage alarm.

Validation (drop list fixed and hashed at 15:43Z before any result: validation/validation.sha256, deadroute/validation/validation-dead94.sha256): 68 kept on the Yahoo route; 24 names routed through the dead-name route (chain underlying vs Alpaca with symbol mapping off): 23 pass (99.9-100% of days within 1%, no split in any window), ETP fails (its 2017-04-28 unit exchange is a 0.66 price jump with no Alpaca split). Dropped: ETP, HTZ (Yahoo bars only for the post-bankruptcy equity, coverage 0 in 2017), WATT (coverage 0.856 in 2019). Audits: 100 units and 33,252 contracts, then 46 units and 13,562 contracts, against the raw payload and fresh Terminal answers, 0 mismatches; 600 T6 rows recomputed, 0 mismatches.

Deviations: the s4 verify above; inventory sets the duplicate's units apart so coverage counts each date once; corrections before any result: ATHN's later SPAC rows cut (reuse from 2021-12-15), QVCA's rename dated 2018-03-12 from the data (first build kept under deadroute/superseded-20261202T1531); the tercile construction (static terciles, equal-weight monthly long-short, all single cells, wings as a secondary) was written in scripts/amendment4.py before results because Amendment 4 does not specify it; HTZ was not routed; the Terminal ran until the two audits finished.

Files under /mnt/d/survivorship-20261201/next94/: out/ (a4-t6-summary.json, a4-terciles.json and .csv, crash-a4/crash-summary.json, t6-a4-*/, results.sha256, analysis-code.sha256), validation/, deadroute/, scripts/amendment4.py, logs/.

## Sources

Internal data only: Theta Data option end-of-day through the onboarding connector; Yahoo daily bars (existing recipe) for 68 names; Alpaca daily bars and corporate actions (free tier, existing credentials) for the dead-name route. Context: the 2026-12-02 survivorship-100 and dead-names-and-crash notes; Amendments 1-4 of the pre-registration.
