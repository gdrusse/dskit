# What the ThetaData API offers for a profitable scheme: research of 13 December

Researcher: Claude Fable 5.2 (owner's request); recorded and checked by Claude Opus 5.5.

## Question

After option selling closed (`2026-12-13-fill-probe-results.md`), which ThetaData-based
scheme could become a profitable production-like system (MIO, ML, algorithmic trading)?

## Finding

**Nothing found clears the bar.** Options-as-information for stock selection fails both
the post-2008 literature and an exploratory check on our data. The least-bad candidate is
an end-of-day SPX momentum overlay: about +0.007 a quarter net, p 0.36, carried by 2020.

- Lead check: SPX momentum rows recomputed from the 5-minute levels (2018-01-02 to
  2022-12-30): 15:30 +2.74 bps gross, net +0.0110 a quarter, p 0.212, 11 of 20; 15:35
  +2.12 bps, +0.0070, p 0.361, 10 of 20; identical to the researcher's. The stock-sort
  table was not recomputed.
- Disclosure: the researcher called three live option snapshot endpoints (AAPL) to test
  access; about 120 bytes of 2026-12-11 rows reached the console, nothing was stored or
  used. No 2024-2025 history was requested.

## Subscription (verified live)

Stock FREE, Options STANDARD, Index FREE, Rate FREE; 4 concurrent requests.

| Endpoint | Granularity | History | Access |
|---|---|---|---|
| option/history/eod, greeks/eod (IV, Greeks, underlying price) | daily, whole chain | 2016+ | yes |
| option/history/ohlc, quote, at_time/quote | to 1 minute / tick / clock time | 2016+ | yes |
| option/history/trade, trade_quote | tick | 2016+ | yes |
| option/history/open_interest | daily, whole chain | 2016+ | yes |
| option/history/greeks/first_order, implied_volatility | intraday, carries underlying price | 2016+ | yes |
| greeks second_order/all, trade_greeks | intraday | - | no (Pro) |
| Index options SPX, SPXW | as options | 2016+ | yes |
| stock/history/eod | daily | Free from 2023-06 | no for our years |
| stock ohlc/quote/trade, index history, rates | - | - | no (higher tiers) |

Side door: intraday option IV rows carry `underlying_price` (stocks and SPX), so
reference intraday prices exist; tradable stock quotes do not.

## Literature

- Option-implied stock predictors (Cremers-Weinbaum, Xing-Zhang-Zhao) fade after 2008
  and are partly look-ahead (Honarvar-Howard 2025); IV spread and skew proxy borrow fees
  (Muravyev-Pearson-Pollet, JFE 2025); predictors lose ~58% after publication
  (McLean-Pontiff).
- Signed option volume (Pan-Poteshman) needs proprietary data; ThetaData lacks it.
- Index option alphas about zero for 15 years (Dew-Becker-Giglio 2025); matches our SPY
  put-writing result.
- Single-stock option strategies are eaten by spreads (Goyal-Saretto, Santa-Clara-Saretto);
  retail 0DTE loses mostly to costs.
- Market intraday momentum (Baltussen-Da-Lammers-Martens, JFE 2021): return to 15:30
  predicts the last half hour, stronger when dealer gamma is negative; index costs ~1 bp.

## Exploratory checks (2018-2022, not tests)

Option signals sorting next-week stock returns (963,821 stock-days, ~550 stocks a week,
quintiles each Wednesday, enter next close, 5 bps a side): call-minus-put IV spread
-0.0170 a quarter net (p 0.17); smirk -0.0050 (p 0.83); IV-spread changes wrong sign;
put share of volume -0.0116. All earned in 2020 and lost in 2021-2022. Caveats: some
price-only returns, uncleaned outliers, no borrow fees.

SPX end-of-day momentum (sign of previous close to entry, hold to 16:00, 1 bp): see the
lead check above; by year at 15:35 +1.3, +0.7, +7.2, -0.4, +1.8 bps a trade.

## Recommendation and runners-up (the researcher's)

1. **End-of-day index momentum overlay, traded only when dealer gamma is negative**
   (gamma from SPX/SPXW open interest times gamma). SPY or ES at the close over a held
   SPY core. ML small; MIO does not fit; algorithmic execution fits. Data: SPX/SPXW/SPY
   open interest and greeks/eod 2016-2023 (~1-2 GB parquet, 2-3 h). First test on
   2016-2017 and 2023, overlay profit > 0 at 1 bp with p <= 0.10.
2. Smirk-ranked stock book in thinly traded option names, monthly: MIO fits (cardinality,
   lots, turnover); needs borrow fees; expected to fail a clean test.
3. Hold the index: SPY at +0.025 a quarter beat everything tested.

## Open questions for the owner

1. Next: (a) prestate the gamma overlay test, (b) runner-up 1 as a clean test, (c) close
   and hold the index.
2. Stock data: (a) buy ThetaData stock tier, (b) another vendor, (c) index levels only.
3. May 2023 score a new prestated test: (a) yes, (b) no, 2016-2017 only.

## Sources

ThetaData subscriptions https://thetadata.net/docs/Articles/Getting-Started/Subscriptions.html;
Cremers-Weinbaum (JFQA 2010); Honarvar-Howard 2025 https://optionmetrics.com/?p=2405;
Muravyev-Pearson-Pollet (JFE 2025); Neuhierl et al. (Management Science);
McLean-Pontiff; Johnson-So (JFE 2012); Ge-Lin-Pearson (JFE 2016); Pan-Poteshman (NBER
w10925); Dew-Becker-Giglio (Chicago Fed WP 2025-17); Muravyev-Ni (JFE 2020);
Baltussen-Da-Lammers-Martens (JFE 2021) https://www3.nd.edu/~zda/intramom.pdf. Scratch
scripts (`research-theta/`) are not kept.
