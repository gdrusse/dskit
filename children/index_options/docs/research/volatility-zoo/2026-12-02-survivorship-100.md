## Question

Is the T6 edge (selling far out-of-the-money options in specific names, held to expiry, confirmed out of sample after costs on the 32 hand-picked survivor names) an artifact of survivorship in the name list? Pre-registered as Amendment 2 of /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md: 100 single stocks ranked by December 2016 option volume (2016 information only), 2017-2023 chains through the validated path, T6 unchanged.

## Finding

The edge is not specific to the hand-picked names, but survivorship through delisting remains untested. By the written rule the result passes on (c), the 63 kept names outside the original 32: 521 confirmed single-option cells against a sign-flip null 95th percentile of 0, 517 of them positive after bid/ask, mean after-cost edge +0.068% of spot per option (median +0.11); 58 of the 63 names carry at least one confirmed cell. Every confirmed cell is seller-side overpricing, mostly the wings at |z| 1.75-3. On the 82 kept names: 698 confirmed (null 95th 0), 693 positive after costs, mean +0.085%. The original 32 with the same scale definition: 273 confirmed, 268 positive, mean +0.13%. Full-sample (COVID included) counts are about 40% lower in every arm.

Not settled: no name that delisted, was acquired or went bankrupt in the window survived validation, so arm (d) is empty and dropping dead names is itself survivor-selective. Cause: the price-basis step needs validated daily stock bars; the existing source (Yahoo through StockDailyBars) answers 404 for every dead name, and our Theta stock tier is FREE (stock history answers 403). Fixing (d) needs Theta Stock Standard or another approved bar source.

## Evidence

Pull: 5 h 05 min, 159.2 million rows over 158,977 root-dates, 47.3 GB on D: (70 GiB admitted by storage_guard); 3 of 843 snapshots alarmed and excluded, never cleared (F 2017-05 to 2018-02 and MO 2023 for iv_error_100, WLL 2020-21 for date_coverage). Tables: 85 names, 84.7 million archived rows. Identity: 13 companies ended in the window (TWTR, CELG, GG, AKS, P, S with the root reused by SentinelOne, DOW reused by Dow Inc., JCP, CHK, WLL, RAD, SDRL, YHOO); 6 renames (FB, VRX, ABX, SLW, BBRY, ETE) not followed into successor roots. Drop list fixed before any T6 result: 18 dropped (15 without valid bars, F, DB and SDRL on coverage), 82 kept. Independent audit: 100 units and 56,006 contracts checked against the raw payload and fresh Terminal answers, 0 mismatches; 300 T6 rows recomputed, 0 mismatches. Files: /mnt/d/survivorship-20261201/validation/ (rules.json, drop-list.json, fill-report.csv, exclusions.csv, identity.csv, audit.json, alarms.json, validation.sha256) and /mnt/d/volatility-zoo-wf-20261130/studies/survivorship/ (t6_survivorship.py, t6-*/, t6-survivorship-summary.json). Deviations from the pre-registration: (d) empty and the stopped-trading flag never fired; alarm rule made strict (drops F); renamed roots not followed; open interest not pulled (T6 does not need it).

## Sources

Internal data only (Theta Data option EOD through the onboarding connector; Yahoo daily bars for the price basis). Context: the 2026-12-01 mispricing-battery and earnings/crash-risk notes.
