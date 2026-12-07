## Question

Which option cells were priced wrong by more than the bid-ask spread, 2017-2022, across every validated stock, with one false-discovery correction?

## Finding

- **Tested:** 614 securities (190 examined first, 264 from next-100 and the December top 250, 160 from ranks 251-400), 24,996 cells, 49,992 tests (sell at the bid, buy at the ask).
- **Flagged at Benjamini-Hochberg 10%:** 1,960 (1,959 sell, 1 buy: BKNG call 8-14 days, bin 0-0.5), in 428 securities; 1,748 at 5%. Largest flagged p 0.0039; smallest flagged t 1.61.
- **Where:** calls 1,237, puts 723. Days to expiry 8-14: 754; 15-21: 547; 22-35: 400; 36-60: 259. Distance bins from the money outward: 44, 93, 236, 422, 552, 613.
- **2023 sign check:** 1,719 flagged pairs have 2023 bets; 1,374 keep the sign (80%).
- **Limit:** 48% of flagged sell cells never had a losing expiry in the window. A flag is not a trade; the tail is the risk model's job.
- **Stocks:** 750 securities passed validation; 727 have rows from their admission year (Path A0009); 113 of those have no cell with 20 bets in 12 months. Left out by the owner: 56 with incomplete coverage and 33 with unsettled identity.
- **Third pull (ranks 251-400, 282 tickers):** 210 test-ready. Out: 13 early coverage, 1 price check, 23 whole-life coverage, 33 identity, CHTR already tested, RDSA no data. Five batches whose only alarm was date coverage pass on trading sessions (owner: holidays are not missing days); eight alarmed batches stay out.
- **Correction on 4 December:** a first pooled run used sessions before admission for rank-selected stocks (2,069 flags of 57,220 tests). An independent review caught it; 1,541 of those remain flagged.
- **Distribution check (750 securities, 4.13 million rows, 248 million tradable quotes):** no missing value, no interpolated volatility, 54 free-money quotes, stale share at most 4.6%. Eight securities have volatility outside 3-500% for real reasons (AMC, GME squeeze; AIMT, ATHN, IPOF, LOGM, PSTH, TIF pinned). Owner, 5 December: keep them; that item is reported, not refused.
- **Method changes since 3 December:** one family over all stocks; extra bootstrap draws use one random stream per pair (522 against 525 flags on the first 190 stocks; 9 borderline pairs differ).
- **Standard procedure:** `/mnt/d/survivorship-20261201/onboard/` (`onboard.sh PULL select|pull|validate|list|test-inputs`, `test.sh`). It reproduces the third pull's validation exactly (210 roots, same reasons). The distribution check and the admission rule were wired into it on 5 December; that test step has not been run end to end.
- **Not done:** vendor implied volatility not recomputed; whole-life coverage not run on the 200 securities examined first; SHEL held to 2023 in this run (company rule gives 2018).

## Sources

- Definition: `docs/explanations/option-miscalibration-test.pdf` (sections 0 and 14).
- Results: `/mnt/d/survivorship-20261201/test-results-20261204/` (`results-admitted.csv`, `flagged-cells-admitted.csv`, `stocks-tested-admitted.csv`, `stocks-validated-not-tested-admitted.csv`, `admission-years.csv`, `profile/`, `test-admitted.log`).
- Code: `/mnt/d/survivorship-20261201/test-statistic-20261203/` (`wk_build_final.py`, `wk_build_admit.py`, `wk_test_par.py`).
- Third pull: `/mnt/d/survivorship-20261201/recon2/` and `final-list-recon2-20261204/out/`.
