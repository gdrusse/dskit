## Question

Is there option mispricing in the 32 names, 2017-2023, beyond terminal calibration: volatility (delta-hedged returns), cross-sectional predictors, surface rich/cheap, calendar effects, and specific stock x strike x DTE cells; and does any of it survive the bid-ask spread out of sample? Pre-registered in /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md (Amendment 1, owner: the COVID crash window 2020-02-15 to 2020-06-30 is excluded from the primary analysis; full sample reported as sensitivity).

## Finding

Mispricing at mid exists in several forms, but only one survives costs out of sample: held-to-expiry selling of far out-of-the-money options in specific names (T6). Everything traded over 1-5 days loses to the spread.

| Test | Primary result (COVID excluded) | After costs | Verdict |
|---|---|---|---|
| T1 delta-hedged 5-day gains | long options lose 2-5 bp of spot per week in every bucket (volatility risk premium; t about -2); only deep-ITM puts pass (-8.1 bp, t -6.5, 7/7), a dividend artifact of the hedge (payers -13.9 vs non-payers -3.4) | -24 to -116 bp per round trip | not tradeable |
| T2 cross-sectional sorts (IV-RV, term slope, rv_66, skew, illiquidity) | none passes; IV-RV and term slope have the wrong sign; best illiquidity t 2.3 (2.7 full) | about -80 bp | nothing |
| T3 surface rich/cheap reversion | cheap minus rich +22.4 bp per 5 days, t 25.5, 7/7 (passes at mid; partly quote noise reverting) | -115.9 bp | not tradeable |
| T5 weekend effect | puts lose 2.9 bp more over weekends (t -3.2, 6/7), as Jones and Shemesh (2018) | 1-day round trip about 55 bp | not tradeable |
| T6 cells (symbol x DTE x z bin x side) | discovered 2017-2020: 543 single-option, 291 probability; confirmed 2021-2023: 125 and 22; chance expects 0.04 (sign-flip null, 95th percentile 0) | all 125 positive after bid/ask in 2021-2023 (+0.1 to +0.5% of spot per option; AVGO +0.9) | candidate edge |
| T0 data checks | archive spot equals the vendor's daily close on 99.93% of symbol-dates (not an independent source: no certified close exists); parity violations beyond the spread concentrate in TIGHT spreads, so wide-spread quotes are not stale | n/a | wide-spread effect not a staleness artifact |

T6 detail: every confirmed cell is a SELL of a far out-of-the-money option: puts at z -2.75 to -1.25 in GILD, MU, NOW, GOOGL, AAPL, ISRG, GS, GM and others (106 cells); calls at z >= +2.25 in NEM, CHTR, WDC, C, GS, BBY, UAL (19 cells). Probability cells: the market overstates crash odds for GOOGL and NOW by 2-5 points. Full sample (COVID included): 66 single and 11 probability cells confirmed.

Cautions on T6: (1) the cells follow each stock's trend (puts overpriced in names that rose, calls in names that lagged), consistent with persistent trends in a hindsight-chosen name list: a broader, validated universe is required; (2) excluding COVID removes the crash that tail sellers must pay for, which favours this result (half survive with it); (3) the 125 cells are about 29 correlated stock-side groups; (4) one crash can erase years of +0.2% edges, and the confirmation window holds none for most names. Holdout (2024-2025) only by owner decision.

## Evidence

Scripts and outputs in /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/: t6_cells.py (t6-excovid-*, t6-full-*), delta_hedged.py (dh-*, 12.1M complete 5-day paths, one contract hand-checked exactly), surface_checks.py (sc-*, 233k chains fitted, four contracts hand-checked to 1e-13). Data: theta-exact-expiry archive 2017-2023 (end-of-day bid, ask, IV, greeks, split-adjusted underlying), zoo rows for outcomes, panel characteristics bounded before 2024. SE clustered by quote month. Every heavy run serialised by flock and admitted by storage_guard (peaks 1.8-3.1 GB). Open choices each agent made are written in its script's docstring and output. Incident: two runs logged to the same scratch file; the T1 run's own dh.out is intact.

## Sources

Bakshi and Kapadia (2003); Goyal and Saretto (2009); Vasquez (2017); Cao and Han (2013); Boyer and Vorkink (2014); Christoffersen, Goyenko, Jacobs and Karoui (2018); Jones and Shemesh (2018). Internal context: A1648, A1649, the knot-level and listed-strike calibration notes of 2026-12-01.
