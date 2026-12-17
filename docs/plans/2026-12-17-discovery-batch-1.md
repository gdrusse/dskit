# Discovery batch 1: rules and results

Limits: `2026-12-17-discovery-loop.md`. Rules are committed before they are scored. Discovery years 2017-2023 only.

## Tries already counted

| Closed test | p |
|---|---|
| Flagged puts, cash-secured | 0.21 |
| Own-stock hedge | 0.089 |
| SPY puts 2008-2023 | 0.23 |
| Flagged far calls at measured fills | 0.658 |
| Cell search, family-wise | 0.849 |
| S&P last half hour with dealer gamma | 0.51 |
| S&P daily-range trend | 0.58 |
| Kalshi S&P, paying the ask | 0.63 |
| Kalshi S&P, waiting orders | 0.55 |

## Common method

- **Unit:** calendar month, 84 of them. The score is the mean monthly gain over the benchmark after costs, with
  `sign_flip_test` (two-sided). Daily gains are added within a month.
- **Cash** earns the 3-month Treasury yield (DGS3MO, previous day, divided by 252 per session).
- **Same-volatility benchmark:** SPY's return over cash times one constant, the ratio of the two daily volatilities
  over the whole period. A measure of skill, not something that could be traded in advance.
- **Index fund cost:** 1 basis point a round trip, as in the earlier S&P tests.

## Rules fixed on 2026-12-17, before scoring

**1. Option boxes.** Seen first: median quote widths by strike, no price levels. On each month's last session, SPX
monthly options, expiry nearest 365 days (270 to 460). Lower strike: the multiple of 100 nearest 0.6 of the index; upper: nearest
1.4; moved to the nearest multiple with all four quotes. Buy the box at midpoint plus 0.683 of the four half-spreads (our only measured
fill) plus $1.50 a contract. Score: its simple annual yield less the same-maturity Treasury yield, interpolated between
DGS6MO, DGS1 and DGS2. Entry months overlap, so years are also counted. Description only: the yield at the midpoint.

**2. Overnight SPY.** Buy at every close, sell at the next open, dividends kept, cash not earned overnight. Benchmark: SPY
at the same volatility.

**3. Month-end rebalancing.** At the close of the fifth-last session, compare SPY's return since the previous month end
with a 10-year Treasury's (8.5 times the fall in DGS10, plus the yield earned). If SPY is ahead, short SPY until the last
close; if behind, buy it. One round trip a month. Benchmark: cash. The yield used is the previous day's.

**4. Federal Reserve days.** Hold SPY from the close before each scheduled decision day to that day's close, else cash.
Benchmark: SPY at the same volatility.

**7. Fear curve.** If VIX closes below VIX3M, hold SPY from the next open to the following open, else cash. Cost is paid when
the position changes, half a round trip each time. Benchmark: SPY at the same volatility.

## Results
