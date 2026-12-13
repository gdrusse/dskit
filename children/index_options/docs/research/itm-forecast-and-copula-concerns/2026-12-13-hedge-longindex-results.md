# Hedging with the stock, and index put-selling on 2008-2023: results

## Question

(1) Can the losses of the flagged put book be hedged by trading the stock itself?
(2) Does selling puts on SPY beat cash over 2008-2023? Rules:
`2026-12-13-hedge-longindex-prestatement.md`, fixed before the runs.

## Method

One Claude Sonnet 5.5 lane ran each part and a second rebuilt it from the raw rows with
its own code; both verifiers agree on every number. The lead (Claude Fable 5.2) rebuilt
B4 (with its own implied volatility solved from the mid), P0, P1 and the SPY holding
line from the raw rows and got the same figures.

Unit: excess over cash per quarter, as a fraction of cash-secured capital, at the
primary setting (75% of the half-spread paid, fee 0.65 dollars a contract).

## Finding

**Neither part produces a lead. By the consequence stated before the run, option
selling is closed on these data.**

### Part 1: hedging the flagged puts with their own stock (16 quarters, 2020-2023)

| Book | Mean excess | p | Holm p | Quarters above cash | Worst quarter | Sd of quarterly excess | Against B0 |
|---|---|---|---|---|---|---|---|
| B0 no hedge | -0.0091 | 0.277 | - | 8 of 16 | -0.083 | 0.032 | - |
| B4 short stock, held | -0.0085 | 0.089 | 0.089 | 5 of 16 | -0.067 | 0.020 | +0.0006 (p 0.91) |
| B5 short stock, daily | -0.0105 | 0.012 | 0.024 | 5 of 16 | -0.088 | 0.022 | -0.0014 (p 0.76) |

- The hedge does what a hedge does: it cuts the swings by about a third and the worst
  quarter of the held hedge from -8.3% to -6.7%.
- It does not make money. Over the 16 quarters the options lost 18,569 (dollars per
  share, summed) and the held hedge lost a further 42,607: it gained in the falls
  (2020Q1 +14,040; 2021Q4 +19,223; 2022Q1-Q3 +40,695) and gave back more in the
  recoveries (2020Q2-Q4 -100,196).
- With the swings reduced, the remaining loss is clearer: the hedged books are below
  cash with p 0.09 and 0.01. What is left after hedging is the gap between the
  volatility priced in and the volatility that followed, and on these cells it is
  negative for a seller.
- The test favoured the hedge: no trading cost, borrow fee or dividend on the short
  stock. In 2018-2019 the hedge also cost: B0 +0.0069, B4 +0.0009, B5 -0.0053.

### Part 2: selling monthly SPY puts (64 quarters, 2008-2023; 181 trades)

| Series | Mean excess | p | Holm p | Quarters above cash | Worst quarter | Worst year | Largest fall | Mean / sd |
|---|---|---|---|---|---|---|---|---|
| P0 at the money | +0.0097 | 0.234 | 0.469 | 48 of 64 | 2020Q1 -0.245 | 2008 -0.344 | 0.337 | 0.15 |
| P1 5% out of the money | +0.0052 | 0.386 | 0.469 | 52 of 64 | 2020Q1 -0.236 | 2008 -0.216 | 0.239 | 0.11 |
| Holding SPY (description) | +0.0250 | 0.025 | - | 47 of 64 | 2008Q4 -0.217 | 2008 -0.438 | 0.535 | 0.29 |

- Index put-selling earned about 1% a quarter over cash at the money, in three
  quarters of four, and is not distinguishable from zero because of a few large falls.
  Not a lead.
- Holding the index did better. P0 minus holding SPY is -0.0153 a quarter (p 0.031),
  P1 -0.0198 (p 0.031); under another reading of the quarterly return the gaps are
  -0.0127 and -0.0171 (p 0.089 and 0.073). The put books were steadier by standard
  deviation, worst year and largest fall, but their single worst quarter was larger
  than SPY's.
- Halves, description: 2008-2015 P0 +0.0146, P1 +0.0093, SPY +0.0192; 2016-2023 P0
  +0.0048, P1 +0.0011, SPY +0.0307. The premium is smaller in the later half.
- Fill and fee move the SPY books by about 0.00001 a quarter.

## Checks and open points

- Admission of the SPY data, whole period: puts quoted on 99.90% of sessions; crossed
  quotes 0.015% of rows; implied spot within 1% of the close on 99.50% of sessions;
  the source's close equals the benchmark bars' on all 2,012 sessions of 2016-2023.
  All pass as the lead meant the third check (the expiry nearest 30 days, no window).
  With the 23-37 day window added it would be 87.24%, because sessions of 2008-2012
  with only monthly expiries have no expiry in the window; on sessions that have one
  it is 99.60%. 2008 alone is 95.65%.
- One entry was dropped (2015-11-30, bid and ask both zero); six sessions of January
  2008 had no expiry in the window. No rate was missing.
- `sign_flip_test` enumerates and refuses above 20 values. For 64 quarters the lanes
  used an exact grid convolution, checked against the dskit routine on short series
  and against sampling; the lead's sampling gives the same p (0.234, 0.385, 0.025).
- The cash growth from the 3-month Treasury rate differs from the dataset's growth by
  at most 0.0008 on the 38 entries that have both; the source of the difference was
  not traced.
- A quarter of the SPY books rests on one to three trades.
- The run lane's summary said the put books had smaller worst quarters than SPY; the
  verifier corrected this (Major, wording only; the tables were right).
- Scratch tables and scripts are in the session scratchpad and are not kept.

## What it means

- Every way of selling tested on 12-13 December ends the same: the flagged
  single-stock book is below cash on capital, hedged or not, at any fill; index
  put-selling is positive, small, and worse than holding the index.
- The empirically supported way to be paid on these data is the plain equity premium
  (holding the index), not option selling.

## Sources

- `2026-12-13-hedge-longindex-prestatement.md`, `2026-12-13-fills-index-results.md`,
  `2026-12-13-capital-angles-results.md` (this folder).
- SPY: `/home/russell/data/index_options/ob/raw/philippdubach-options/20261002T160041Z-backfill-622bc2bd/payload/files/spy/`.
- Rates: `/home/russell/data/index_options/ob/raw/fred-market-features/` (`dgs3mo.jsonl`).
