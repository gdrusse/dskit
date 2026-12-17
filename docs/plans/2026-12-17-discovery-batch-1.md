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
  200,000 random sign flips (two-sided; the exact `sign_flip_test` stops near 20 periods, and the two agree on 18). Daily
  gains are added within a month.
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

## Rules fixed on 2026-12-17, second group, before scoring

**Shared.** 598-stock closes `daily-closes v20261208`, options `ml-dataset-itm v20261211`, 17 doubtful stocks out. A stock
counts in a month if it ranks in the top 300 by average dollar volume in the month before, so trading starts in February 2017.
Price returns without dividends on both sides, since 149,272 stock-days of delisted names have no dividend
field. Signals use closes; trades happen at the next close. Cost: 5 basis points a side on stocks, 0.5 on SPY, charged on
every change of weight. Benchmark: cash; price returns are not credited with interest. Short fees are not charged.

**Change to ideas 5 and 6.** The SEC site refused the company list to a client without contact details, and the owner's
address is not sent out. So earnings news is read from the options: at-the-money volatility (20 to 45 days, within half a
deviation) falling more than 10% on the day of the move means an expected event has passed.

**5. Follow moves on expected news.** Move: the stock's return less SPY's is beyond 3 deviations of its previous 60 days.
With the volatility fall, trade in the direction of the move for 20 sessions, hedged dollar for dollar with SPY. Each
position is 1/n of capital, at most 1/10.

**6. Fade moves without expected news.** Same move, no such fall. Trade against it for 5 sessions, same sizes and hedge.

**8. Expiration week.** On the Friday before each monthly expiration week, find the strike with the most open interest (calls
plus puts) within 5% of the price, among that expiration's options. If it is 1% to 5% away, trade toward it from the next
session's close to the expiration close, hedged with SPY. Same sizes. Names: the 230-root Theta store less roots with any
quality alarm, and in the top 300.

**9. Basket without expensive far calls.** At each month's last close, rank the top 300 by far-call volatility (one to two
deviations out, 20 to 45 days) less at-the-money volatility. Hold the cheaper 80% in equal weights until the next month.
Benchmark: SPY at the same volatility. Description only: gain over holding all ranked names.

**10. Light ML with MIO.** Monthly. Eleven inputs: 5-day, 22-day and 120-to-22-day momentum, two realized volatilities,
at-the-money volatility, its ratio to realized, far-call and far-put volatility less at-the-money, option spread, dollar
volume. Rows with any missing input are dropped. LightGBM predicts next month's return over the group average, cut at
30%: 200 trees, depth 3, rate 0.03, 200 rows a leaf, five seeds, never tuned, refitted monthly on finished earlier months.
The MIO (HiGHS) picks 25 longs and 25 shorts at 2% each: most predicted gain less trading cost, net beta within 0.05, and
no loss over 5% in any of the last six months replayed. Scored from January 2019, 60 months; 4 of 5 years must be positive.

## Results

A negative average counts as p = 1 in the Benjamini-Hochberg ranking, so a losing rule cannot lower the bar for others.

| Rule | Gain a month over benchmark | p | At double cost | Years above 0 | Verdict |
|---|---|---|---|---|---|
| 1. Option boxes | -0.14% a year | 0.013 (a loss) | -0.62% | 3 of 6 | Fails |
| 2. Overnight SPY | -0.23% | 0.47 | -0.44% | 1 of 7 | Fails |
| 3. Month-end rebalancing | +0.02% | 0.95 | +0.01% | 3 of 7 | Fails |
| 4. Federal Reserve days | -0.10% | 0.38 | -0.10% | 2 of 7 | Fails |
| 7. Fear curve | +0.09% | 0.76 | +0.08% | 4 of 7 | Fails |

- **1.** At midpoint prices the box beats Treasuries by 0.34% a year; our measured fill costs more than that. August 2020 to
  December 2021 has no usable quotes (the SPX bids are all zero in 2021), so 67 months were scored. No filling of
  those months could give 5 positive years of 7.
- **4.** The 55 decision days averaged +0.13% over cash against +0.05% on other days, too few to matter.

## Slips

- While checking a file's format, three index closes dated 16 December 2026 were printed. Sealed data; not used.
- The Federal Reserve page for 2021-2023 also lists later meeting dates; only 2021-2023 was parsed.
