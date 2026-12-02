## Question

Are the 32 names' options mispriced around earnings (event inside the option's life; announcement-day volatility crush), and how large is the crash risk of the T6 sell cells when the COVID crash is included? Pre-registered as Amendment 3 of /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md.

## Finding

No earnings mispricing at mid, and the T6 sell cells carry a real but survivable crash cost.

- Earnings dates: SEC EDGAR 8-K item 2.02 acceptance times (owner's email in the SEC User-Agent only). Validation: 31 names kept, reaction-day absolute returns 2-5 times other days for every one; BIDU excluded (files no 8-K); name-years outside 3-6 filings excluded by the rule (TSLA all years, which files delivery reports under 2.02; AVGO 2017; PYPL 2019; REGN 2023; UAL 2017-2018).
- E1, earnings inside the horizon (COVID excluded): at-the-money straddles held to expiry earn the same with or without an earnings date inside (difference +0.14% of spot at mid, t 0.7, 3/7 years; after costs +0.05, t 0.2). No single-option strike bin passes. For these large caps the market prices earnings correctly (the literature's underpricing is strongest in smaller firms).
- E2, announcement-day crush: 1-day delta-hedged gains of options held over the reaction day are lower than on other days at mid (-5.7 vs -1.6 bp of spot; difference -4.1, t -1.1, not significant). After costs the difference is -22.6 bp (t -5.5, 7/7), which is wider spreads on event days, not a tradeable mispricing for either side.
- T6 crash risk (confirmed sell cells, seller P&L at the bid, full sample including COVID; 265,260 rows): mean +0.18% of spot per option; positive every year except 2020 (2017 +0.32, 2018 +0.16, 2019 +0.23, 2020 -0.35, 2021 +0.31, 2022 +0.22, 2023 +0.30); worst quote date -9.8% (2020-02-14), worst month -6.4% (2020-02); rows overlapping the COVID window took back 42% of the total gain. The profile is the classic short-tail one: steady gains, one crash month that erases close to half.

## Evidence

Scripts and outputs in /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/: earnings_dates.py (earnings/edgar-202.csv, raw SEC responses gzip-compressed in earnings/raw/), earnings_and_crash.py (earn-validation.csv, earn-results.csv, crash-rows.csv, earn.out). Chains: theta-exact-expiry archive 2017-2023; rows: zoo market-eligible rows; month-clustered SEs, the E1 single-option statistics computed exactly from per-month sums; E2 pairs crossing a year end are not formed (disclosed). Run under flock, storage_guard and a 3 GB cap (peak 1.8 GB).

## Sources

SEC EDGAR submissions API (data.sec.gov). Gao, Xing and Zhang (2018); Dubinsky, Johannes, Kaeck and Seeger (2019). Internal context: the 2026-12-01 mispricing battery note.
