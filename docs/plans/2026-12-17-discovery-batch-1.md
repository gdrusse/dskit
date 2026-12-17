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
| 5. Follow expected news | -0.44% | 0.16 | -0.61% | 4 of 7 | Fails |
| 6. Fade unexpected moves | +0.04% | 0.93 | -0.40% | 4 of 7 | Fails |
| 8. Expiration week | -0.10% | 0.034 (a loss) | -0.20% | 2 of 7 | Fails |
| 9. Basket without expensive far calls | -0.19% | 0.32 | not rescored | 2 of 7 | Fails |
| 10. Light ML with MIO, 60 months | +0.01% | 0.98 | -0.06% | 3 of 5 | Fails |

**No candidate among the first ten.** A Sonnet reviewer rebuilt all ten from raw prices and found the same daily results, no
look-ahead and one real error: idea 9's benchmark ran before the basket held anything. The row above is corrected (first
scored at -0.27%, p 0.16). Other notes: the stock books return to fixed weights each day without paying for it, which flatters
them by about 0.3% a year; idea 8 used 225 names; idea 4 leaves out the cancelled meeting of 17-18 March 2020.

- **1.** At midpoint prices the box beats Treasuries by 0.34% a year; our measured fill costs more than that. August 2020 to
  December 2021 has no usable quotes (the SPX bids are all zero in 2021), so 67 months were scored. No filling of
  those months could give 5 positive years of 7.
- **4.** The 55 decision days averaged +0.13% over cash against +0.05% on other days, too few to matter.

## Slips

- While checking a file's format, three index closes dated 16 December 2026 were printed. Sealed data; not used.
- The Federal Reserve page for 2021-2023 also lists later meeting dates; only 2021-2023 was parsed.

# Batch 2: 100 ideas

The owner raised the limit on 2026-12-17: "Keep trying things, and make sure not to repeat work and stay within framework. Try 100
ideas". **Rules below were committed before any was scored.** The programs are the exact rules: `rules.py` `30f00336a878699e`, `eng.py`
`fb85523c1d570d62`, `optx.py` `9e5890ae0f54211b`, `book.py` `b3499ef274daae33`, `common.py` `510bf432faeefdc7` (first 16 characters of SHA-256).

- **Timing:** a signal known at one close is traded at the next close. Index options trade at the month's last close, on that
  close's quotes.
- **Stock rules (S, O, M):** top 300 names; buy the best fifth and sell the worst fifth, half of capital each, beta hedged with
  SPY, monthly unless stated weekly. 5 basis points a side, also on the daily return to fixed weights.
- **SPY timing (T, M08, M09):** hold SPY or cash; benchmark SPY at the same volatility. **Between markets (R):** against cash.
  Treasuries are built from yields, so they are approximations.
- **Index options (X):** 20 to 45 days, held to expiry, 0.683 of the half-spread plus 65 cents a contract. These sell some options
  inside spreads; they are not the closed cash-secured or flagged-cell tests.
- **Period:** from a rule's first trade to December 2023. Years above 0 must be at least 5 in 7, rounded up.
- **Bar:** Benjamini-Hochberg at 20% over all 119 tries. The best rule needs p of about 0.0017, so only a strong, steady edge can
  pass. Rules that come close are reported but are not candidates.
- **Checks before scoring:** every rule ran without its result being shown. With all data after June 2021 removed, all 100
  gave the same daily values before May 2021, so none uses later data.
- **Known limits:** S26 and S27 need open, high and low prices, missing for many delisted names. Signals needing a year of
  history start in 2018. Dealer gamma assumes customers buy puts and sell calls.

| Rule | What is traded | Who pays |
|---|---|---|
| S01 | Buy 12-month winners, sell losers, skipping the last month | slow reaction |
| S02 | Buy last month's losers, sell winners | hurried sellers |
| S03 | Buy stocks near their one-year high | anchored holders |
| S04 | Momentum of the part not explained by SPY | slow reaction |
| S05 | Buy calm stocks, sell volatile ones | buyers who cannot borrow |
| S06 | Buy low-beta, sell high-beta | buyers who cannot borrow |
| S07 | Sell stocks with the largest one-day jump last month | lottery buyers |
| S08 | Buy hard-to-trade stocks | holders who want liquidity |
| S09 | Buy stocks with a volume surge in the last week | attention spreads slowly |
| S10 | Buy stocks strong in the coming calendar month a year ago | repeating yearly flows |
| S11 | Sell stocks with lottery-like daily returns (positive skew) | lottery buyers |
| S12 | Buy stocks that fall most when SPY falls | holders who fear crashes |
| S13 | Sell stocks that rise when VIX rises | buyers of insurance |
| S14 | Momentum that came in small steady steps | slow reaction |
| S15 | Buy stocks whose momentum is speeding up | slow reaction |
| S16 | Buy stocks that move least with the market | buyers who ignore diversification |
| S17 | Buy two-year losers, sell two-year winners | overreaction |
| S18 | Follow last month's oil move into oil-sensitive stocks | slow spread of news |
| S19 | Follow last month's yield move into rate-sensitive stocks | slow spread of news |
| S20 | Follow last month's dollar move into dollar-sensitive stocks | slow spread of news |
| S21 | Buy stocks that lagged their ten closest peers last month | slow spread of news |
| S22 | Buy last week's losers, sell winners, weekly | hurried sellers |
| S23 | Buy stocks that lagged their ten closest peers last week, weekly | hurried sellers |
| S24 | Buy stocks that react late to SPY | holders who want liquidity |
| S25 | Buy stocks whose volatility is falling | risk-limited funds return late |
| S26 | Sell stocks bid up overnight last month | morning retail buyers |
| S27 | Sell stocks that closed near their daily highs last week, weekly | hurried buyers |
| S28 | Sell stocks whose trading value is large against their own year | overexcited buyers |
| O01 | Sell stocks whose options are dear against realized volatility | option buyers chasing a story |
| O02 | Buy stocks whose longer options are dearer than near ones | holders who fear near-term news |
| O03 | Sell stocks with heavy option trading against share trading | traders who short through options |
| O04 | Sell stocks whose open interest grew most last month | attention buyers |
| O05 | Buy stocks whose open interest leans to calls | informed call buyers |
| O06 | Buy stocks with wide option spreads | holders who want liquidity |
| O07 | Sell stocks whose implied volatility is itself unstable | buyers of uncertainty |
| O08 | Follow the week's move where dealers are short gamma, fade it elsewhere, weekly | dealers forced to hedge |
| O09 | Sell stocks with most volume in options expiring within a week | lottery buyers |
| O10 | Buy stocks with the dearest wings on both sides | buyers of tail insurance |
| O11 | Buy stocks with unusual call volume this week, weekly | informed call buyers |
| O12 | Buy stocks whose implied volatility is high for its own year | frightened sellers |
| T01 | Hold SPY above its 200-day average | late trend followers |
| T02 | Hold SPY after a positive year | late trend followers |
| T03 | Size SPY by the inverse of last month's variance, at most 1.5 | risk-limited funds |
| T04 | Hold SPY when VIX is above its one-year median | frightened sellers |
| T05 | Hold SPY when VVIX is above its one-year median | buyers of tail insurance |
| T06 | Hold SPY when SKEW is below its one-year median | calm before others hedge |
| T07 | Hold SPY when VIX exceeds realized volatility by more than its one-year median | buyers of insurance |
| T08 | Hold SPY while 10-year yields exceed 3-month yields | lenders paid for growth risk |
| T09 | Hold SPY when real yields fell over three months | slow repricing |
| T10 | Hold SPY when expected inflation rose over three months | slow repricing |
| T11 | Hold SPY when the dollar fell over three months | slow repricing |
| T12 | Hold SPY when oil fell over three months | slow repricing |
| T13 | Hold SPY while the Fed's balance sheet grew over 13 weeks | the Fed, buying regardless of price |
| T14 | Hold SPY when money parked at the Fed fell over a month | cash returning to markets |
| T15 | Hold SPY when news-based policy uncertainty is above its one-year median | frightened sellers |
| T16 | Hold SPY when the commercial-paper spread is below its one-year median | easy credit |
| T17 | Hold SPY on the last session of a month and the first three of the next | payday investing |
| T18 | Skip SPY from Friday's close to Monday's | traders avoiding weekend risk |
| T19 | Hold SPY on the session before a market holiday | short sellers closing early |
| T20 | Hold SPY in monthly option-expiration week | dealers unwinding hedges |
| T21 | Hold SPY for five sessions after a fall of 1.5% or more | hurried sellers |
| T22 | Hold SPY when its five-session return is negative | hurried sellers |
| T23 | Hold SPY when over half of stocks are above their 200-day average | late trend followers |
| T24 | Hold SPY when stocks move together less than their one-year median | diversified holders |
| T25 | Hold SPY when stock returns are unusually alike in size | calm markets |
| T26 | Hold SPY from November to April | summer absence |
| T27 | Hold SPY when put volume is high against calls for the year | frightened hedgers |
| T28 | Hold SPY when dealers are long gamma in SPY options | dealers damping moves |
| T29 | Hold SPY when Nasdaq volatility is cheap against VIX for the year | calm growth investors |
| T30 | Hold SPY when stocks and Treasuries have moved apart over three months | funds holding both with borrowing |
| R01 | QQQ against SPY, in the direction of the past year | late trend followers |
| R02 | IWM against SPY, opposite to the past month | hurried sellers |
| R03 | IWM over SPY from 15 December to 31 January | tax sellers of small stocks |
| R04 | IWM over QQQ after yields rose for a month, the reverse after a fall | slow repricing |
| R05 | 10-year Treasury in the direction of its past year | late trend followers |
| R06 | 10-year Treasury when the curve is steeper than its one-year median | lenders paid for term risk |
| R07 | 10-year against 2-year Treasuries, equal rate risk, past quarter's direction | late trend followers |
| R08 | SPY and 10-year Treasuries at equal risk | buyers who cannot borrow |
| R09 | Expected inflation in the direction of its past quarter | slow repricing |
| R10 | QQQ against SPY, opposite to the past five sessions, weekly | hurried sellers |
| X01 | Sell the dear put, buy the cheap call on SPY, hedged daily | buyers of crash insurance |
| X02 | Hold SPY and sell a call above it each month | buyers of cheap upside |
| X03 | Sell near SPY straddles, buy 90-day ones, hedged daily | buyers of short-dated options |
| X04 | Buy SPY straddles when VIX is above VIX3M, hedged daily | sellers slow to raise prices in a panic |
| X05 | Buy SPY butterflies around today's price | payers for wide ranges |
| X06 | Buy one SPY call and sell two further out, hedged daily | lottery buyers |
| X07 | Buy the cheaper and sell the dearer of QQQ and SPY straddles, hedged daily | one-sided hedgers |
| X08 | The same for IWM and SPY | one-sided hedgers |
| X09 | Buy SPY strangles when VIX is in its lowest fifth of the year, hedged daily | complacent option sellers |
| X10 | Hold SPY with a put spread paid for by selling a call | buyers of cheap upside |
| M01 | Twenty closest stock pairs, trade gaps beyond two deviations until they close | hurried sellers |
| M02 | Fade stretched returns left after removing 15 common factors, weekly | hurried sellers |
| M03 | Buy the strongest groups of related stocks, sell the weakest | slow reaction |
| M04 | Ridge regression on all monthly stock signals, refitted on earlier months only | a blend |
| M05 | Equal-weight average of all monthly stock signals, nothing fitted | a blend |
| M06 | Long-only lowest-variance basket, at most about 2% a stock | buyers who cannot borrow |
| M07 | MIO: 30 strong stocks, beta at most 1, no two closely related | slow reaction |
| M08 | Hold SPY in the calm state of a two-state volatility model, refitted monthly | risk-limited funds |
| M09 | Hold SPY when a logistic model on ten market signals is above its average | a blend |
| M10 | MIO: 25 longs and 25 shorts from the M05 average, trading less when the gain is small | a blend |
