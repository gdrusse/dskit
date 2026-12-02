## Question

Does the T6 sell-wing edge survive the names that delisted, were acquired or went bankrupt in 2017-2023, and what do those names and the COVID crash cost the confirmed sell cells?

## Finding

The edge survives the dead names statistically, but its blow-up cost is large: on the full sample the COVID window took back about 59% of everything earned outside it, and takeovers are the main single-name risk for the call-selling cells.

- Recovery: 12 of 13 dead names pass validation with free prices (the option chain's own underlying close, cross-checked against Alpaca's raw close: 99.79-100% of days within 1%; splits WLL 1:4, RAD 1:20, CHK 1:200 confirmed by Alpaca). SDRL stays dropped on coverage. Stooq, Nasdaq Data Link WIKI and Tiingo were unavailable (bot walls or no key). Independent audit: 24 units, 9,092 contracts, 300 T6 rows, 0 mismatches.
- T6 arm (d), COVID excluded: 12 names, 16 confirmed single-option cells against a null 95th percentile of 0, all seller-side and positive after costs (mean +0.235% of spot); arm (b) with dead names: 698 to 713 confirmed, mean after-cost edge +0.085 to +0.088, no cell flipped. Caveat: 8 dead names died before 2021 and can only enter discovery.
- Crash risk, full sample including COVID, seller P&L at the bid for every row in the 713 confirmed cells (80 names, 1.29 million rows): mean +0.059% of spot per option; by year 2017 +0.17, 2018 +0.10, 2019 +0.19, 2020 -0.54, 2021 +0.13, 2022 +0.18, 2023 +0.14; worst quote date -8.9 (2020-02-14), worst month -6.1 (2020-02); COVID-window rows lost 1.42 times the net total, about 59% of what was earned outside the window.
- Bankrupt names with confirmed cells (CHK, WLL, RAD; JCP has none): net +1,454 (sum of per-option % of spot), 2020 -271; the worst row was a CHK call sold the day after its 1:200 reverse split (stock 15.56 to 39.94 in a week).
- Applying the pooled confirmed buckets blindly to every dead name (a diagnostic, not a T6 result): dead names lose overall (-13,732); bankruptcies gain (+40,855: JCP and CHK large gains, WLL and RAD losses), takeovers lose heavily (TWTR -42,409, S -21,301, CELG -18,006, YHOO -4,922), mostly sold calls overrun by the deal jump.

## Evidence

Files: /mnt/d/survivorship-20261201/deadnames/ (validation/price-check.json, drop-list.json, rules-dead.json, validation-dead.sha256; out/t6-dead-summary.json, t6-dead-by-name.csv, t6-b-change.json; out/crash-b-plus-dead/crash-summary.json, crash-rows.csv, crash-monthly.csv, crash-rows-dead-pooled-buckets.csv; scripts/crash_dead.py). Deviations: the Yahoo bars rule was replaced for these names by chain-built bars checked against Alpaca (days Alpaca contradicts get no bar); YHOO outcomes after the rename use AABA closes (flagged); outcomes per security life for CHK, WLL and SDRL; 269 rows excluded where the chain has holes.

## Sources

Theta Data option EOD (onboarded pull); Alpaca market data (free tier, existing credentials). Context: 2026-12-02 survivorship-100 note; Amendments 1-4 of the pre-registration.
