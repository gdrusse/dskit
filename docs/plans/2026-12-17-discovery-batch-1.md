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

# Batch 3: 500 ideas

Owner, 2026-12-17: no correction for the number of ideas, and "try 500 more". **Committed before any was scored.** Programs:
`rules3.py` `4c19d1a7e5eea839`, `rules.py` `4fe6fad9d9d6fecf`, `eng.py` `fb85523c1d570d62`, `optx.py` `373a4747a43a80ca`.

- **Method, costs and benchmarks:** as batch 2. QQQ, IWM and Treasury timing is compared with the same market at the same volatility. IWM
  has no dividend data, on either side.
- **A lead:** gain above 0 with p of 0.10 or less, positive at double cost, at least 5 good years in 7 (rounded up), and positive
  without its best 3 months.
- **Expected from luck:** about 25 of 500 worthless rules would have a gain with p of 0.10 or less. Fewer would pass the other checks.
- **Not 500 separate ideas.** Measured before scoring, the 500 move together so much that they act like about 18 unrelated ones,
  so passes will come in groups. They are 68 new signals and 22 market states, crossed with markets, speeds and peer comparisons. Two weekly
  versions (G05, G17) track their batch 2 originals closely.
- **Checks before scoring:** no pair moves together above 0.99, and no rule matches a batch 2 rule that closely. 499 gave the same values with later data removed; J23 differs only because its
  90-day trades must expire inside the data.

| Rule | What is traded | Who pays |
|---|---|---|
| A001 | Hold SPY when VIX1Y less VIX is below its one-year median | sellers in fear |
| A002 | Hold QQQ when VIX1Y less VIX is below its one-year median | sellers in fear |
| A003 | Hold IWM when VIX1Y less VIX is below its one-year median | sellers in fear |
| A004 | Hold 10-year Treasury when VIX1Y less VIX is above its one-year median | sellers in fear |
| A005 | Hold SPY when VIX1Y less VIX is below its level a month ago | sellers in fear |
| A006 | Hold QQQ when VIX1Y less VIX is below its level a month ago | sellers in fear |
| A007 | Hold IWM when VIX1Y less VIX is below its level a month ago | sellers in fear |
| A008 | Hold 10-year Treasury when VIX1Y less VIX is above its level a month ago | sellers in fear |
| A009 | Hold SPY when VIX9D less VIX is above its one-year median | sellers in fear |
| A010 | Hold QQQ when VIX9D less VIX is above its one-year median | sellers in fear |
| A011 | Hold IWM when VIX9D less VIX is above its one-year median | sellers in fear |
| A012 | Hold 10-year Treasury when VIX9D less VIX is below its one-year median | sellers in fear |
| A013 | Hold SPY when VIX9D less VIX is above its level a month ago | sellers in fear |
| A014 | Hold QQQ when VIX9D less VIX is above its level a month ago | sellers in fear |
| A015 | Hold IWM when VIX9D less VIX is above its level a month ago | sellers in fear |
| A016 | Hold 10-year Treasury when VIX9D less VIX is below its level a month ago | sellers in fear |
| A017 | Hold SPY when VVIX against VIX is below its one-year median | sellers in fear |
| A018 | Hold QQQ when VVIX against VIX is below its one-year median | sellers in fear |
| A019 | Hold IWM when VVIX against VIX is below its one-year median | sellers in fear |
| A020 | Hold 10-year Treasury when VVIX against VIX is above its one-year median | sellers in fear |
| A021 | Hold SPY when VVIX against VIX is below its level a month ago | sellers in fear |
| A022 | Hold QQQ when VVIX against VIX is below its level a month ago | sellers in fear |
| A023 | Hold IWM when VVIX against VIX is below its level a month ago | sellers in fear |
| A024 | Hold 10-year Treasury when VVIX against VIX is above its level a month ago | sellers in fear |
| A025 | Hold QQQ when VIX is above its one-year median | sellers in fear |
| A026 | Hold IWM when VIX is above its one-year median | sellers in fear |
| A027 | Hold 10-year Treasury when VIX is below its one-year median | sellers in fear |
| A028 | Hold SPY when VIX is above its level a month ago | sellers in fear |
| A029 | Hold QQQ when VIX is above its level a month ago | sellers in fear |
| A030 | Hold IWM when VIX is above its level a month ago | sellers in fear |
| A031 | Hold 10-year Treasury when VIX is below its level a month ago | sellers in fear |
| A032 | Hold QQQ when VVIX is above its one-year median | sellers in fear |
| A033 | Hold IWM when VVIX is above its one-year median | sellers in fear |
| A034 | Hold 10-year Treasury when VVIX is below its one-year median | sellers in fear |
| A035 | Hold SPY when VVIX is above its level a month ago | sellers in fear |
| A036 | Hold QQQ when VVIX is above its level a month ago | sellers in fear |
| A037 | Hold IWM when VVIX is above its level a month ago | sellers in fear |
| A038 | Hold 10-year Treasury when VVIX is below its level a month ago | sellers in fear |
| A039 | Hold QQQ when SKEW is below its one-year median | calm before others hedge |
| A040 | Hold IWM when SKEW is below its one-year median | calm before others hedge |
| A041 | Hold 10-year Treasury when SKEW is above its one-year median | calm before others hedge |
| A042 | Hold SPY when SKEW is below its level a month ago | calm before others hedge |
| A043 | Hold QQQ when SKEW is below its level a month ago | calm before others hedge |
| A044 | Hold IWM when SKEW is below its level a month ago | calm before others hedge |
| A045 | Hold 10-year Treasury when SKEW is above its level a month ago | calm before others hedge |
| A046 | Hold SPY when oil volatility is above its one-year median | sellers in fear |
| A047 | Hold QQQ when oil volatility is above its one-year median | sellers in fear |
| A048 | Hold IWM when oil volatility is above its one-year median | sellers in fear |
| A049 | Hold 10-year Treasury when oil volatility is below its one-year median | sellers in fear |
| A050 | Hold SPY when oil volatility is above its level a month ago | sellers in fear |
| A051 | Hold QQQ when oil volatility is above its level a month ago | sellers in fear |
| A052 | Hold IWM when oil volatility is above its level a month ago | sellers in fear |
| A053 | Hold 10-year Treasury when oil volatility is below its level a month ago | sellers in fear |
| A054 | Hold SPY when gold volatility is above its one-year median | sellers in fear |
| A055 | Hold QQQ when gold volatility is above its one-year median | sellers in fear |
| A056 | Hold IWM when gold volatility is above its one-year median | sellers in fear |
| A057 | Hold 10-year Treasury when gold volatility is below its one-year median | sellers in fear |
| A058 | Hold SPY when gold volatility is above its level a month ago | sellers in fear |
| A059 | Hold QQQ when gold volatility is above its level a month ago | sellers in fear |
| A060 | Hold IWM when gold volatility is above its level a month ago | sellers in fear |
| A061 | Hold 10-year Treasury when gold volatility is below its level a month ago | sellers in fear |
| A062 | Hold SPY when Treasury volatility is above its one-year median | sellers in fear |
| A063 | Hold QQQ when Treasury volatility is above its one-year median | sellers in fear |
| A064 | Hold IWM when Treasury volatility is above its one-year median | sellers in fear |
| A065 | Hold 10-year Treasury when Treasury volatility is below its one-year median | sellers in fear |
| A066 | Hold SPY when Treasury volatility is above its level a month ago | sellers in fear |
| A067 | Hold QQQ when Treasury volatility is above its level a month ago | sellers in fear |
| A068 | Hold IWM when Treasury volatility is above its level a month ago | sellers in fear |
| A069 | Hold 10-year Treasury when Treasury volatility is below its level a month ago | sellers in fear |
| A070 | Hold SPY when small-stock volatility against VIX is above its one-year median | sellers in fear |
| A071 | Hold QQQ when small-stock volatility against VIX is above its one-year median | sellers in fear |
| A072 | Hold IWM when small-stock volatility against VIX is above its one-year median | sellers in fear |
| A073 | Hold 10-year Treasury when small-stock volatility against VIX is below its one-year median | sellers in fear |
| A074 | Hold SPY when small-stock volatility against VIX is above its level a month ago | sellers in fear |
| A075 | Hold QQQ when small-stock volatility against VIX is above its level a month ago | sellers in fear |
| A076 | Hold IWM when small-stock volatility against VIX is above its level a month ago | sellers in fear |
| A077 | Hold 10-year Treasury when small-stock volatility against VIX is below its level a month ago | sellers in fear |
| A078 | Hold QQQ when Nasdaq volatility against VIX is below its one-year median | calm growth investors |
| A079 | Hold IWM when Nasdaq volatility against VIX is below its one-year median | calm growth investors |
| A080 | Hold 10-year Treasury when Nasdaq volatility against VIX is above its one-year median | calm growth investors |
| A081 | Hold SPY when Nasdaq volatility against VIX is below its level a month ago | calm growth investors |
| A082 | Hold QQQ when Nasdaq volatility against VIX is below its level a month ago | calm growth investors |
| A083 | Hold IWM when Nasdaq volatility against VIX is below its level a month ago | calm growth investors |
| A084 | Hold 10-year Treasury when Nasdaq volatility against VIX is above its level a month ago | calm growth investors |
| A085 | Hold SPY when emerging-market volatility against VIX is above its one-year median | sellers in fear |
| A086 | Hold QQQ when emerging-market volatility against VIX is above its one-year median | sellers in fear |
| A087 | Hold IWM when emerging-market volatility against VIX is above its one-year median | sellers in fear |
| A088 | Hold 10-year Treasury when emerging-market volatility against VIX is below its one-year median | sellers in fear |
| A089 | Hold SPY when emerging-market volatility against VIX is above its level a month ago | sellers in fear |
| A090 | Hold QQQ when emerging-market volatility against VIX is above its level a month ago | sellers in fear |
| A091 | Hold IWM when emerging-market volatility against VIX is above its level a month ago | sellers in fear |
| A092 | Hold 10-year Treasury when emerging-market volatility against VIX is below its level a month ago | sellers in fear |
| A093 | Hold SPY when single-stock volatility against VIX is below its one-year median | dispersion traders |
| A094 | Hold QQQ when single-stock volatility against VIX is below its one-year median | dispersion traders |
| A095 | Hold IWM when single-stock volatility against VIX is below its one-year median | dispersion traders |
| A096 | Hold 10-year Treasury when single-stock volatility against VIX is above its one-year median | dispersion traders |
| A097 | Hold SPY when single-stock volatility against VIX is below its level a month ago | dispersion traders |
| A098 | Hold QQQ when single-stock volatility against VIX is below its level a month ago | dispersion traders |
| A099 | Hold IWM when single-stock volatility against VIX is below its level a month ago | dispersion traders |
| A100 | Hold 10-year Treasury when single-stock volatility against VIX is above its level a month ago | dispersion traders |
| A101 | Hold SPY when 2-year yield is below its one-year median | slow repricing of easier money |
| A102 | Hold QQQ when 2-year yield is below its one-year median | slow repricing of easier money |
| A103 | Hold IWM when 2-year yield is below its one-year median | slow repricing of easier money |
| A104 | Hold 10-year Treasury when 2-year yield is above its one-year median | slow repricing of easier money |
| A105 | Hold SPY when 2-year yield is below its level a month ago | slow repricing of easier money |
| A106 | Hold QQQ when 2-year yield is below its level a month ago | slow repricing of easier money |
| A107 | Hold IWM when 2-year yield is below its level a month ago | slow repricing of easier money |
| A108 | Hold 10-year Treasury when 2-year yield is above its level a month ago | slow repricing of easier money |
| A109 | Hold SPY when 10-year yield is below its one-year median | slow repricing of easier money |
| A110 | Hold QQQ when 10-year yield is below its one-year median | slow repricing of easier money |
| A111 | Hold IWM when 10-year yield is below its one-year median | slow repricing of easier money |
| A112 | Hold 10-year Treasury when 10-year yield is above its one-year median | slow repricing of easier money |
| A113 | Hold SPY when 10-year yield is below its level a month ago | slow repricing of easier money |
| A114 | Hold QQQ when 10-year yield is below its level a month ago | slow repricing of easier money |
| A115 | Hold IWM when 10-year yield is below its level a month ago | slow repricing of easier money |
| A116 | Hold 10-year Treasury when 10-year yield is above its level a month ago | slow repricing of easier money |
| A117 | Hold SPY when 10-year real yield is below its one-year median | slow repricing of easier money |
| A118 | Hold QQQ when 10-year real yield is below its one-year median | slow repricing of easier money |
| A119 | Hold IWM when 10-year real yield is below its one-year median | slow repricing of easier money |
| A120 | Hold 10-year Treasury when 10-year real yield is above its one-year median | slow repricing of easier money |
| A121 | Hold SPY when 10-year real yield is below its level a month ago | slow repricing of easier money |
| A122 | Hold QQQ when 10-year real yield is below its level a month ago | slow repricing of easier money |
| A123 | Hold IWM when 10-year real yield is below its level a month ago | slow repricing of easier money |
| A124 | Hold 10-year Treasury when 10-year real yield is above its level a month ago | slow repricing of easier money |
| A125 | Hold SPY when 10-year less 2-year yield is above its one-year median | slow repricing of growth |
| A126 | Hold QQQ when 10-year less 2-year yield is above its one-year median | slow repricing of growth |
| A127 | Hold IWM when 10-year less 2-year yield is above its one-year median | slow repricing of growth |
| A128 | Hold 10-year Treasury when 10-year less 2-year yield is below its one-year median | slow repricing of growth |
| A129 | Hold SPY when 10-year less 2-year yield is above its level a month ago | slow repricing of growth |
| A130 | Hold QQQ when 10-year less 2-year yield is above its level a month ago | slow repricing of growth |
| A131 | Hold IWM when 10-year less 2-year yield is above its level a month ago | slow repricing of growth |
| A132 | Hold 10-year Treasury when 10-year less 2-year yield is below its level a month ago | slow repricing of growth |
| A133 | Hold SPY when 2-5-10 year curve bend is above its one-year median | slow repricing of growth |
| A134 | Hold QQQ when 2-5-10 year curve bend is above its one-year median | slow repricing of growth |
| A135 | Hold IWM when 2-5-10 year curve bend is above its one-year median | slow repricing of growth |
| A136 | Hold 10-year Treasury when 2-5-10 year curve bend is below its one-year median | slow repricing of growth |
| A137 | Hold SPY when 2-5-10 year curve bend is above its level a month ago | slow repricing of growth |
| A138 | Hold QQQ when 2-5-10 year curve bend is above its level a month ago | slow repricing of growth |
| A139 | Hold IWM when 2-5-10 year curve bend is above its level a month ago | slow repricing of growth |
| A140 | Hold 10-year Treasury when 2-5-10 year curve bend is below its level a month ago | slow repricing of growth |
| A141 | Hold SPY when 10-year expected inflation is above its one-year median | slow repricing of growth |
| A142 | Hold QQQ when 10-year expected inflation is above its one-year median | slow repricing of growth |
| A143 | Hold IWM when 10-year expected inflation is above its one-year median | slow repricing of growth |
| A144 | Hold 10-year Treasury when 10-year expected inflation is below its one-year median | slow repricing of growth |
| A145 | Hold SPY when 10-year expected inflation is above its level a month ago | slow repricing of growth |
| A146 | Hold QQQ when 10-year expected inflation is above its level a month ago | slow repricing of growth |
| A147 | Hold IWM when 10-year expected inflation is above its level a month ago | slow repricing of growth |
| A148 | Hold 10-year Treasury when 10-year expected inflation is below its level a month ago | slow repricing of growth |
| A149 | Hold SPY when financial paper spread is below its one-year median | lenders under stress |
| A150 | Hold QQQ when financial paper spread is below its one-year median | lenders under stress |
| A151 | Hold IWM when financial paper spread is below its one-year median | lenders under stress |
| A152 | Hold 10-year Treasury when financial paper spread is above its one-year median | lenders under stress |
| A153 | Hold SPY when financial paper spread is below its level a month ago | lenders under stress |
| A154 | Hold QQQ when financial paper spread is below its level a month ago | lenders under stress |
| A155 | Hold IWM when financial paper spread is below its level a month ago | lenders under stress |
| A156 | Hold 10-year Treasury when financial paper spread is above its level a month ago | lenders under stress |
| A157 | Hold SPY when the dollar is below its one-year median | slow repricing of easier money |
| A158 | Hold QQQ when the dollar is below its one-year median | slow repricing of easier money |
| A159 | Hold IWM when the dollar is below its one-year median | slow repricing of easier money |
| A160 | Hold 10-year Treasury when the dollar is above its one-year median | slow repricing of easier money |
| A161 | Hold SPY when the dollar is below its level a month ago | slow repricing of easier money |
| A162 | Hold QQQ when the dollar is below its level a month ago | slow repricing of easier money |
| A163 | Hold IWM when the dollar is below its level a month ago | slow repricing of easier money |
| A164 | Hold 10-year Treasury when the dollar is above its level a month ago | slow repricing of easier money |
| A165 | Hold SPY when oil is above its one-year median | slow repricing of growth |
| A166 | Hold QQQ when oil is above its one-year median | slow repricing of growth |
| A167 | Hold IWM when oil is above its one-year median | slow repricing of growth |
| A168 | Hold 10-year Treasury when oil is below its one-year median | slow repricing of growth |
| A169 | Hold SPY when oil is above its level a month ago | slow repricing of growth |
| A170 | Hold QQQ when oil is above its level a month ago | slow repricing of growth |
| A171 | Hold IWM when oil is above its level a month ago | slow repricing of growth |
| A172 | Hold 10-year Treasury when oil is below its level a month ago | slow repricing of growth |
| A173 | Hold QQQ when policy uncertainty is above its one-year median | sellers in fear |
| A174 | Hold IWM when policy uncertainty is above its one-year median | sellers in fear |
| A175 | Hold 10-year Treasury when policy uncertainty is below its one-year median | sellers in fear |
| A176 | Hold SPY when policy uncertainty is above its level a month ago | sellers in fear |
| A177 | Hold QQQ when policy uncertainty is above its level a month ago | sellers in fear |
| A178 | Hold IWM when policy uncertainty is above its level a month ago | sellers in fear |
| A179 | Hold 10-year Treasury when policy uncertainty is below its level a month ago | sellers in fear |
| B01 | Own the side hurt by bad news in VIX1Y less VIX, sell the side that hedges it | buyers of insurance |
| B02 | Follow last month's change in VIX1Y less VIX into the stocks that react to it | slow spread of news |
| B03 | Own the side hurt by bad news in VIX9D less VIX, sell the side that hedges it | buyers of insurance |
| B04 | Follow last month's change in VIX9D less VIX into the stocks that react to it | slow spread of news |
| B05 | Own the side hurt by bad news in VVIX against VIX, sell the side that hedges it | buyers of insurance |
| B06 | Follow last month's change in VVIX against VIX into the stocks that react to it | slow spread of news |
| B07 | Follow last month's change in VIX into the stocks that react to it | slow spread of news |
| B08 | Own the side hurt by bad news in VVIX, sell the side that hedges it | buyers of insurance |
| B09 | Follow last month's change in VVIX into the stocks that react to it | slow spread of news |
| B10 | Own the side hurt by bad news in SKEW, sell the side that hedges it | buyers of insurance |
| B11 | Follow last month's change in SKEW into the stocks that react to it | slow spread of news |
| B12 | Own the side hurt by bad news in oil volatility, sell the side that hedges it | buyers of insurance |
| B13 | Follow last month's change in oil volatility into the stocks that react to it | slow spread of news |
| B14 | Own the side hurt by bad news in gold volatility, sell the side that hedges it | buyers of insurance |
| B15 | Follow last month's change in gold volatility into the stocks that react to it | slow spread of news |
| B16 | Own the side hurt by bad news in Treasury volatility, sell the side that hedges it | buyers of insurance |
| B17 | Follow last month's change in Treasury volatility into the stocks that react to it | slow spread of news |
| B18 | Own the side hurt by bad news in small-stock volatility against VIX, sell the side that hedges it | buyers of insurance |
| B19 | Follow last month's change in small-stock volatility against VIX into the stocks that react to it | slow spread of news |
| B20 | Own the side hurt by bad news in Nasdaq volatility against VIX, sell the side that hedges it | buyers of insurance |
| B21 | Follow last month's change in Nasdaq volatility against VIX into the stocks that react to it | slow spread of news |
| B22 | Own the side hurt by bad news in emerging-market volatility against VIX, sell the side that hedges it | buyers of insurance |
| B23 | Follow last month's change in emerging-market volatility against VIX into the stocks that react to it | slow spread of news |
| B24 | Own the side hurt by bad news in single-stock volatility against VIX, sell the side that hedges it | buyers of insurance |
| B25 | Follow last month's change in single-stock volatility against VIX into the stocks that react to it | slow spread of news |
| B26 | Own the side hurt by bad news in 2-year yield, sell the side that hedges it | buyers of insurance |
| B27 | Follow last month's change in 2-year yield into the stocks that react to it | slow spread of news |
| B28 | Own the side hurt by bad news in 10-year yield, sell the side that hedges it | buyers of insurance |
| B29 | Own the side hurt by bad news in 10-year real yield, sell the side that hedges it | buyers of insurance |
| B30 | Follow last month's change in 10-year real yield into the stocks that react to it | slow spread of news |
| B31 | Own the side hurt by bad news in 10-year less 2-year yield, sell the side that hedges it | buyers of insurance |
| B32 | Follow last month's change in 10-year less 2-year yield into the stocks that react to it | slow spread of news |
| B33 | Own the side hurt by bad news in 2-5-10 year curve bend, sell the side that hedges it | buyers of insurance |
| B34 | Follow last month's change in 2-5-10 year curve bend into the stocks that react to it | slow spread of news |
| B35 | Own the side hurt by bad news in 10-year expected inflation, sell the side that hedges it | buyers of insurance |
| B36 | Follow last month's change in 10-year expected inflation into the stocks that react to it | slow spread of news |
| B37 | Own the side hurt by bad news in financial paper spread, sell the side that hedges it | buyers of insurance |
| B38 | Follow last month's change in financial paper spread into the stocks that react to it | slow spread of news |
| B39 | Own the side hurt by bad news in the dollar, sell the side that hedges it | buyers of insurance |
| B40 | Follow last month's change in the dollar into the stocks that react to it | slow spread of news |
| B41 | Own the side hurt by bad news in oil, sell the side that hedges it | buyers of insurance |
| B42 | Follow last month's change in oil into the stocks that react to it | slow spread of news |
| B43 | Own the side hurt by bad news in policy uncertainty, sell the side that hedges it | buyers of insurance |
| B44 | Follow last month's change in policy uncertainty into the stocks that react to it | slow spread of news |
| C01 | Buy low, sell high: two-month return | hurried sellers |
| D01 | Buy low, sell high, weekly: two-month return | hurried sellers |
| E01 | Buy low, sell high, against related stocks: two-month return | hurried sellers |
| C02 | Buy high, sell low: three-month return, skipping a month | slow reaction |
| D02 | Buy high, sell low, weekly: three-month return, skipping a month | slow reaction |
| E02 | Buy high, sell low, against related stocks: three-month return, skipping a month | slow reaction |
| C03 | Buy high, sell low: six-month return, skipping a month | slow reaction |
| D03 | Buy high, sell low, weekly: six-month return, skipping a month | slow reaction |
| E03 | Buy high, sell low, against related stocks: six-month return, skipping a month | slow reaction |
| C04 | Buy high, sell low: nine-month return, skipping a month | slow reaction |
| D04 | Buy high, sell low, weekly: nine-month return, skipping a month | slow reaction |
| E04 | Buy high, sell low, against related stocks: nine-month return, skipping a month | slow reaction |
| C05 | Buy high, sell low: return from twelve to seven months ago | slow reaction |
| D05 | Buy high, sell low, weekly: return from twelve to seven months ago | slow reaction |
| E05 | Buy high, sell low, against related stocks: return from twelve to seven months ago | slow reaction |
| C06 | Buy low, sell high: two-week return | hurried sellers |
| D06 | Buy low, sell high, weekly: two-week return | hurried sellers |
| E06 | Buy low, sell high, against related stocks: two-week return | hurried sellers |
| C07 | Buy low, sell high: two-day return | hurried sellers |
| D07 | Buy low, sell high, weekly: two-day return | hurried sellers |
| E07 | Buy low, sell high, against related stocks: two-day return | hurried sellers |
| C08 | Buy low, sell high: distance above the 50-day average | hurried sellers |
| D08 | Buy low, sell high, weekly: distance above the 50-day average | hurried sellers |
| E08 | Buy low, sell high, against related stocks: distance above the 50-day average | hurried sellers |
| C09 | Buy high, sell low: distance above the 200-day average | slow reaction |
| D09 | Buy high, sell low, weekly: distance above the 200-day average | slow reaction |
| E09 | Buy high, sell low, against related stocks: distance above the 200-day average | slow reaction |
| C10 | Buy high, sell low: 20-day against 100-day average | slow reaction |
| D10 | Buy high, sell low, weekly: 20-day against 100-day average | slow reaction |
| E10 | Buy high, sell low, against related stocks: 20-day against 100-day average | slow reaction |
| C11 | Buy high, sell low: distance above the one-year low | anchored holders |
| D11 | Buy high, sell low, weekly: distance above the one-year low | anchored holders |
| E11 | Buy high, sell low, against related stocks: distance above the one-year low | anchored holders |
| C12 | Buy high, sell low: distance below the three-month high | hurried sellers |
| D12 | Buy high, sell low, weekly: distance below the three-month high | hurried sellers |
| E12 | Buy high, sell low, against related stocks: distance below the three-month high | hurried sellers |
| C13 | Buy low, sell high: average of the five best days in three months | lottery buyers |
| D13 | Buy low, sell high, weekly: average of the five best days in three months | lottery buyers |
| E13 | Buy low, sell high, against related stocks: average of the five best days in three months | lottery buyers |
| C14 | Buy low, sell high: worst day last month | hurried sellers |
| D14 | Buy low, sell high, weekly: worst day last month | hurried sellers |
| E14 | Buy low, sell high, against related stocks: worst day last month | hurried sellers |
| C15 | Buy low, sell high: fat tails of daily returns | lottery buyers |
| D15 | Buy low, sell high, weekly: fat tails of daily returns | lottery buyers |
| E15 | Buy low, sell high, against related stocks: fat tails of daily returns | lottery buyers |
| C16 | Buy low, sell high: upside against downside volatility | lottery buyers |
| D16 | Buy low, sell high, weekly: upside against downside volatility | lottery buyers |
| E16 | Buy low, sell high, against related stocks: upside against downside volatility | lottery buyers |
| C17 | Buy low, sell high: one-week against three-month volatility | hurried sellers |
| D17 | Buy low, sell high, weekly: one-week against three-month volatility | hurried sellers |
| E17 | Buy low, sell high, against related stocks: one-week against three-month volatility | hurried sellers |
| C18 | Buy high, sell low: day-to-day return persistence | slow reaction |
| D18 | Buy high, sell low, weekly: day-to-day return persistence | slow reaction |
| E18 | Buy high, sell low, against related stocks: day-to-day return persistence | slow reaction |
| C19 | Buy high, sell low: one-year return against volatility | slow reaction |
| D19 | Buy high, sell low, weekly: one-year return against volatility | slow reaction |
| E19 | Buy high, sell low, against related stocks: one-year return against volatility | slow reaction |
| C20 | Buy high, sell low: three-month return against volatility | slow reaction |
| D20 | Buy high, sell low, weekly: three-month return against volatility | slow reaction |
| E20 | Buy high, sell low, against related stocks: three-month return against volatility | slow reaction |
| C21 | Buy high, sell low: three-month low-to-high range against volatility | slow reaction |
| D21 | Buy high, sell low, weekly: three-month low-to-high range against volatility | slow reaction |
| E21 | Buy high, sell low, against related stocks: three-month low-to-high range against volatility | slow reaction |
| C22 | Buy low, sell high: share of volatility that comes overnight | morning retail buyers |
| D22 | Buy low, sell high, weekly: share of volatility that comes overnight | morning retail buyers |
| E22 | Buy low, sell high, against related stocks: share of volatility that comes overnight | morning retail buyers |
| C23 | Buy high, sell low: daytime return last month | patient institutions |
| D23 | Buy high, sell low, weekly: daytime return last month | patient institutions |
| E23 | Buy high, sell low, against related stocks: daytime return last month | patient institutions |
| C24 | Buy high, sell low: daily high-low range against close-to-close moves | holders who want liquidity |
| D24 | Buy high, sell low, weekly: daily high-low range against close-to-close moves | holders who want liquidity |
| E24 | Buy high, sell low, against related stocks: daily high-low range against close-to-close moves | holders who want liquidity |
| C25 | Buy low, sell high: moves with SPY in its extreme weeks | buyers of insurance |
| D25 | Buy low, sell high, weekly: moves with SPY in its extreme weeks | buyers of insurance |
| E25 | Buy low, sell high, against related stocks: moves with SPY in its extreme weeks | buyers of insurance |
| C26 | Buy low, sell high: rise in the link with SPY over three months | buyers who ignore diversification |
| D26 | Buy low, sell high, weekly: rise in the link with SPY over three months | buyers who ignore diversification |
| E26 | Buy low, sell high, against related stocks: rise in the link with SPY over three months | buyers who ignore diversification |
| C27 | Buy low, sell high: rise in beta over three months | buyers who cannot borrow |
| D27 | Buy low, sell high, weekly: rise in beta over three months | buyers who cannot borrow |
| E27 | Buy low, sell high, against related stocks: rise in beta over three months | buyers who cannot borrow |
| C28 | Buy low, sell high: last month's return not explained by SPY | hurried sellers |
| D28 | Buy low, sell high, weekly: last month's return not explained by SPY | hurried sellers |
| E28 | Buy low, sell high, against related stocks: last month's return not explained by SPY | hurried sellers |
| C29 | Buy low, sell high: last quarter's return not explained by SPY | hurried sellers |
| D29 | Buy low, sell high, weekly: last quarter's return not explained by SPY | hurried sellers |
| E29 | Buy low, sell high, against related stocks: last quarter's return not explained by SPY | hurried sellers |
| C30 | Buy low, sell high: volatility not explained by SPY | lottery buyers |
| D30 | Buy low, sell high, weekly: volatility not explained by SPY | lottery buyers |
| E30 | Buy low, sell high, against related stocks: volatility not explained by SPY | lottery buyers |
| C31 | Buy low, sell high: largest unexplained daily jump last quarter | lottery buyers |
| D31 | Buy low, sell high, weekly: largest unexplained daily jump last quarter | lottery buyers |
| E31 | Buy low, sell high, against related stocks: largest unexplained daily jump last quarter | lottery buyers |
| C32 | Buy low, sell high: unevenness of trading value | overexcited buyers |
| D32 | Buy low, sell high, weekly: unevenness of trading value | overexcited buyers |
| E32 | Buy low, sell high, against related stocks: unevenness of trading value | overexcited buyers |
| C33 | Buy low, sell high: growth of trading value over six months | overexcited buyers |
| D33 | Buy low, sell high, weekly: growth of trading value over six months | overexcited buyers |
| E33 | Buy low, sell high, against related stocks: growth of trading value over six months | overexcited buyers |
| C34 | Buy high, sell low: link between volume and returns | slow reaction |
| D34 | Buy high, sell low, weekly: link between volume and returns | slow reaction |
| E34 | Buy high, sell low, against related stocks: link between volume and returns | slow reaction |
| C35 | Buy high, sell low: returns on heavy-volume days | informed large traders |
| D35 | Buy high, sell low, weekly: returns on heavy-volume days | informed large traders |
| E35 | Buy high, sell low, against related stocks: returns on heavy-volume days | informed large traders |
| C36 | Buy low, sell high: returns on light-volume days | hurried sellers |
| D36 | Buy low, sell high, weekly: returns on light-volume days | hurried sellers |
| E36 | Buy low, sell high, against related stocks: returns on light-volume days | hurried sellers |
| C37 | Buy high, sell low: share of volume traded on rising days | large buyers working slowly |
| D37 | Buy high, sell low, weekly: share of volume traded on rising days | large buyers working slowly |
| E37 | Buy high, sell low, against related stocks: share of volume traded on rising days | large buyers working slowly |
| C38 | Buy high, sell low: change in trading difficulty | holders who want liquidity |
| D38 | Buy high, sell low, weekly: change in trading difficulty | holders who want liquidity |
| E38 | Buy high, sell low, against related stocks: change in trading difficulty | holders who want liquidity |
| C39 | Buy low, sell high: share of rising days last month | hurried sellers |
| D39 | Buy low, sell high, weekly: share of rising days last month | hurried sellers |
| E39 | Buy low, sell high, against related stocks: share of rising days last month | hurried sellers |
| C40 | Buy high, sell low: share of rising weeks last year | slow reaction |
| D40 | Buy high, sell low, weekly: share of rising weeks last year | slow reaction |
| E40 | Buy high, sell low, against related stocks: share of rising weeks last year | slow reaction |
| C41 | Buy high, sell low: same calendar month in each of the last two years | repeating yearly flows |
| D41 | Buy high, sell low, weekly: same calendar month in each of the last two years | repeating yearly flows |
| E41 | Buy high, sell low, against related stocks: same calendar month in each of the last two years | repeating yearly flows |
| C42 | Buy high, sell low: drop from the two-year high | overreaction |
| D42 | Buy high, sell low, weekly: drop from the two-year high | overreaction |
| E42 | Buy high, sell low, against related stocks: drop from the two-year high | overreaction |
| C43 | Buy low, sell high: average jump size, overnight | morning retail buyers |
| D43 | Buy low, sell high, weekly: average jump size, overnight | morning retail buyers |
| E43 | Buy low, sell high, against related stocks: average jump size, overnight | morning retail buyers |
| C44 | Buy high, sell low: return in the first half of last month against the second | hurried sellers |
| D44 | Buy high, sell low, weekly: return in the first half of last month against the second | hurried sellers |
| E44 | Buy high, sell low, against related stocks: return in the first half of last month against the second | hurried sellers |
| C45 | Buy high, sell low: volatility of weekly against daily returns | slow reaction |
| D45 | Buy high, sell low, weekly: volatility of weekly against daily returns | slow reaction |
| E45 | Buy high, sell low, against related stocks: volatility of weekly against daily returns | slow reaction |
| F01 | S01 of batch 2, measured against related stocks | slow reaction |
| G01 | S01 of batch 2, traded weekly | slow reaction |
| F02 | S02 of batch 2, measured against related stocks | hurried sellers |
| G02 | S02 of batch 2, traded weekly | hurried sellers |
| F03 | S03 of batch 2, measured against related stocks | anchored holders |
| G03 | S03 of batch 2, traded weekly | anchored holders |
| F04 | S04 of batch 2, measured against related stocks | slow reaction |
| G04 | S04 of batch 2, traded weekly | slow reaction |
| F05 | S05 of batch 2, measured against related stocks | buyers who cannot borrow |
| G05 | S05 of batch 2, traded weekly | buyers who cannot borrow |
| F06 | S06 of batch 2, measured against related stocks | buyers who cannot borrow |
| G06 | S06 of batch 2, traded weekly | buyers who cannot borrow |
| F07 | S07 of batch 2, measured against related stocks | lottery buyers |
| G07 | S07 of batch 2, traded weekly | lottery buyers |
| F08 | S08 of batch 2, measured against related stocks | holders who want liquidity |
| G08 | S08 of batch 2, traded weekly | holders who want liquidity |
| F09 | S09 of batch 2, measured against related stocks | attention spreads slowly |
| G09 | S09 of batch 2, traded weekly | attention spreads slowly |
| F10 | S10 of batch 2, measured against related stocks | repeating yearly flows |
| G10 | S10 of batch 2, traded weekly | repeating yearly flows |
| F11 | S11 of batch 2, measured against related stocks | lottery buyers |
| G11 | S11 of batch 2, traded weekly | lottery buyers |
| F12 | S12 of batch 2, measured against related stocks | holders who fear crashes |
| G12 | S12 of batch 2, traded weekly | holders who fear crashes |
| F13 | S13 of batch 2, measured against related stocks | buyers of insurance |
| G13 | S13 of batch 2, traded weekly | buyers of insurance |
| F14 | S14 of batch 2, measured against related stocks | slow reaction |
| G14 | S14 of batch 2, traded weekly | slow reaction |
| F15 | S15 of batch 2, measured against related stocks | slow reaction |
| G15 | S15 of batch 2, traded weekly | slow reaction |
| F16 | S16 of batch 2, measured against related stocks | buyers who ignore diversification |
| F17 | S17 of batch 2, measured against related stocks | overreaction |
| G17 | S17 of batch 2, traded weekly | overreaction |
| F18 | S18 of batch 2, measured against related stocks | slow spread of news |
| G18 | S18 of batch 2, traded weekly | slow spread of news |
| F19 | S19 of batch 2, measured against related stocks | slow spread of news |
| G19 | S19 of batch 2, traded weekly | slow spread of news |
| F20 | S20 of batch 2, measured against related stocks | slow spread of news |
| G20 | S20 of batch 2, traded weekly | slow spread of news |
| F21 | S24 of batch 2, measured against related stocks | holders who want liquidity |
| G21 | S24 of batch 2, traded weekly | holders who want liquidity |
| F22 | S25 of batch 2, measured against related stocks | risk-limited funds return late |
| G22 | S25 of batch 2, traded weekly | risk-limited funds return late |
| F23 | S26 of batch 2, measured against related stocks | morning retail buyers |
| G23 | S26 of batch 2, traded weekly | morning retail buyers |
| F24 | S28 of batch 2, measured against related stocks | overexcited buyers |
| G24 | S28 of batch 2, traded weekly | overexcited buyers |
| F25 | O01 of batch 2, measured against related stocks | option buyers chasing a story |
| G25 | O01 of batch 2, traded weekly | option buyers chasing a story |
| F26 | O02 of batch 2, measured against related stocks | holders who fear near-term news |
| G26 | O02 of batch 2, traded weekly | holders who fear near-term news |
| F27 | O03 of batch 2, measured against related stocks | traders who short through options |
| G27 | O03 of batch 2, traded weekly | traders who short through options |
| F28 | O04 of batch 2, measured against related stocks | attention buyers |
| G28 | O04 of batch 2, traded weekly | attention buyers |
| F29 | O05 of batch 2, measured against related stocks | informed call buyers |
| G29 | O05 of batch 2, traded weekly | informed call buyers |
| F30 | O06 of batch 2, measured against related stocks | holders who want liquidity |
| G30 | O06 of batch 2, traded weekly | holders who want liquidity |
| F31 | O07 of batch 2, measured against related stocks | buyers of uncertainty |
| G31 | O07 of batch 2, traded weekly | buyers of uncertainty |
| F32 | O09 of batch 2, measured against related stocks | lottery buyers |
| G32 | O09 of batch 2, traded weekly | lottery buyers |
| F33 | O10 of batch 2, measured against related stocks | buyers of tail insurance |
| G33 | O10 of batch 2, traded weekly | buyers of tail insurance |
| F34 | O12 of batch 2, measured against related stocks | frightened sellers |
| G34 | O12 of batch 2, traded weekly | frightened sellers |
| H01 | Buy low, sell high: change in near-against-far volatility | sellers in fear |
| I01 | Buy low, sell high, weekly: change in near-against-far volatility | sellers in fear |
| H02 | Buy low, sell high: call-wing volatility against the middle | lottery buyers |
| I02 | Buy low, sell high, weekly: call-wing volatility against the middle | lottery buyers |
| H03 | Buy low, sell high: change in put-wing volatility against the middle | informed option traders |
| I03 | Buy low, sell high, weekly: change in put-wing volatility against the middle | informed option traders |
| H04 | Buy high, sell low: change in call-wing volatility against the middle | informed option traders |
| I04 | Buy high, sell low, weekly: change in call-wing volatility against the middle | informed option traders |
| H05 | Buy low, sell high: how strongly implied volatility follows VIX | buyers of insurance |
| I05 | Buy low, sell high, weekly: how strongly implied volatility follows VIX | buyers of insurance |
| H06 | Buy low, sell high: implied volatility against three-month realized | option buyers chasing a story |
| I06 | Buy low, sell high, weekly: implied volatility against three-month realized | option buyers chasing a story |
| H07 | Buy low, sell high: change in implied less realized volatility | option buyers chasing a story |
| I07 | Buy low, sell high, weekly: change in implied less realized volatility | option buyers chasing a story |
| H08 | Buy low, sell high: growth of option volume | attention buyers |
| I08 | Buy low, sell high, weekly: growth of option volume | attention buyers |
| H09 | Buy low, sell high: option volume against open interest | attention buyers |
| I09 | Buy low, sell high, weekly: option volume against open interest | attention buyers |
| H10 | Buy high, sell low: change in the call share of volume | informed option traders |
| I10 | Buy high, sell low, weekly: change in the call share of volume | informed option traders |
| H11 | Buy high, sell low: change in the call share of open interest | informed option traders |
| I11 | Buy high, sell low, weekly: change in the call share of open interest | informed option traders |
| H12 | Buy low, sell high: change in the share of volume expiring within a week | lottery buyers |
| I12 | Buy low, sell high, weekly: change in the share of volume expiring within a week | lottery buyers |
| H13 | Buy low, sell high: dealer gamma against trading value | dealers damping moves |
| I13 | Buy low, sell high, weekly: dealer gamma against trading value | dealers damping moves |
| H14 | Buy low, sell high: change in dealer gamma against trading value | dealers forced to hedge |
| I14 | Buy low, sell high, weekly: change in dealer gamma against trading value | dealers forced to hedge |
| H15 | Buy high, sell low: change in option spreads | holders who want liquidity |
| I15 | Buy high, sell low, weekly: change in option spreads | holders who want liquidity |
| H16 | Buy high, sell low: implied volatility change not explained by the return | sellers in fear |
| I16 | Buy high, sell low, weekly: implied volatility change not explained by the return | sellers in fear |
| H17 | Buy low, sell high: open interest against trading value | traders who short through options |
| I17 | Buy low, sell high, weekly: open interest against trading value | traders who short through options |
| H18 | Buy low, sell high: instability of the wing slope | buyers of uncertainty |
| I18 | Buy low, sell high, weekly: instability of the wing slope | buyers of uncertainty |
| H19 | Buy low, sell high: near volatility above far volatility | buyers of event risk |
| I19 | Buy low, sell high, weekly: near volatility above far volatility | buyers of event risk |
| H20 | Buy high, sell low: call volume against put volume | informed option traders |
| I20 | Buy high, sell low, weekly: call volume against put volume | informed option traders |
| H21 | Buy low, sell high: far volatility against three-month realized | option buyers chasing a story |
| I21 | Buy low, sell high, weekly: far volatility against three-month realized | option buyers chasing a story |
| H22 | Buy low, sell high: stability of implied less realized volatility | option buyers chasing a story |
| I22 | Buy low, sell high, weekly: stability of implied less realized volatility | option buyers chasing a story |
| J01 | Sell the dear put, buy the cheap call, QQQ, hedged daily | buyers of crash insurance |
| J02 | Sell the dear put, buy the cheap call, IWM, hedged daily | buyers of crash insurance |
| J03 | Sell near straddles, buy 90-day ones, QQQ, hedged daily | buyers of short-dated options |
| J04 | Sell near straddles, buy 90-day ones, IWM, hedged daily | buyers of short-dated options |
| J05 | Butterfly around today's price, QQQ, hedged daily | payers for wide ranges |
| J06 | Butterfly around today's price, IWM, hedged daily | payers for wide ranges |
| J07 | Buy one call and sell two further out, QQQ, hedged daily | lottery buyers |
| J08 | Buy one call and sell two further out, IWM, hedged daily | lottery buyers |
| J09 | Sell far puts, buy nearer ones at equal count, SPY, hedged daily | buyers of crash insurance |
| J10 | Sell far puts, buy nearer ones at equal count, QQQ, hedged daily | buyers of crash insurance |
| J11 | Sell far puts, buy nearer ones at equal count, IWM, hedged daily | buyers of crash insurance |
| J12 | Sell 25-delta puts near, buy them at 90 days, SPY, hedged daily | buyers of short-dated insurance |
| J13 | Sell 25-delta puts near, buy them at 90 days, QQQ, hedged daily | buyers of short-dated insurance |
| J14 | Sell 25-delta puts near, buy them at 90 days, IWM, hedged daily | buyers of short-dated insurance |
| J15 | Sell 25-delta calls near, buy them at 90 days, SPY, hedged daily | lottery buyers |
| J16 | Sell 25-delta calls near, buy them at 90 days, QQQ, hedged daily | lottery buyers |
| J17 | Sell 25-delta calls near, buy them at 90 days, IWM, hedged daily | lottery buyers |
| J18 | Buy straddles, sell wider strangles, SPY, hedged daily | buyers of tail insurance |
| J19 | Buy straddles, sell wider strangles, QQQ, hedged daily | buyers of tail insurance |
| J20 | Buy straddles, sell wider strangles, IWM, hedged daily | buyers of tail insurance |
| J21 | Hold QQQ and sell a call above it each month | buyers of cheap upside |
| J22 | Hold IWM and sell a call above it each month | buyers of cheap upside |
| J23 | Sell the dear 90-day put, buy the cheap 90-day call, SPY, hedged daily | buyers of crash insurance |
| K01 | Hold QQQ on the last session of a month and the first three of the next | payday investing |
| K02 | Hold QQQ except from Friday's close to Monday's | traders avoiding weekend risk |
| K03 | Hold QQQ on the session before a market holiday | short sellers closing early |
| K04 | Hold QQQ from November to April | summer absence |
| K05 | Hold IWM on the last session of a month and the first three of the next | payday investing |
| K06 | Hold IWM except from Friday's close to Monday's | traders avoiding weekend risk |
| K07 | Hold IWM on the session before a market holiday | short sellers closing early |
| K08 | Hold IWM from November to April | summer absence |

# Results of batches 2 and 3

**Batch 2 (100): one lead, R01** (QQQ against SPY, +0.71% a month, p 0.011, 5 of 6 years), under the owner's rule without the
correction. None passed the corrected rule used first. The owner also keeps R05 and S09. Most of R01's gain came in 2020 and 2022.

**Batch 3 (500): six leads; luck alone gives about 21.** Seven passed as scored. In 4,000 runs that flipped whole months at random,
97% had seven or more. 59 rules lost with p of 0.10 or less. The batch as a whole shows no sign of an edge.

| Lead | % a month | p | Good years | Depends on |
|---|---|---|---|---|
| A172: 10-year Treasury when oil is below its level a month ago | +0.32 | 0.006 | 6/7 | spread over the years |
| A144: 10-year Treasury when expected inflation is below its one-year median | +0.30 | 0.016 | 6/7 | spread; no position in 2021 |
| A168: 10-year Treasury when oil is below its one-year median | +0.34 | 0.031 | 5/6 | 2022 gave half |
| A089: SPY when emerging-market volatility against VIX is up on the month | +0.51 | 0.056 | 5/7 | 2020 and 2022 |
| A127: IWM when the 10-year less 2-year yield is above its one-year median | +0.90 | 0.069 | 4/5 | 2020, and being out in 2022 |
| A126: QQQ on the same signal | +0.80 | 0.090 | 4/5 | the same; lost 17% in 2023 |

- **J02 struck out** (IWM: sell the put, buy the call; +0.14%, p 0.035). Its hedge is short IWM and the program charged no
  dividends, because the data has none. At 1.3% a year the gain is +0.09% a month, t 1.33, which is not a lead.
- **Overlap:** A172, A144 and A168 move together (monthly correlation 0.30 to 0.65), as do A126 and A127 (0.77). So there are about three ideas.
- **Reviews (Sonnet):** batch 2's engine, rules and five best results were checked; batch 3's seven were rebuilt from raw files and
  matched every day to within 0.006%. The other 493 rules were not rebuilt.
- **Fixed after the first batch 2 scoring, before batch 3 was scored:** T06 sat idle on missing SKEW days (now -0.85%, p 0.024); S14 bought
  steady losers (now +0.24%, p 0.48); the last hedge sale was charged twice in hedged option rules. No verdict changed.
- **Universe:** the top 300 are ranked among stocks with option data, so it held 254 names in 2017. Option signals cover fewer.
- **Evidence:** `/home/russell/data/dskit/runs/discovery-batch-1/v20261217`.

## Batch 2, every rule

| Rule | % a month | p | Good years | Rule | % a month | p | Good years |
|---|---|---|---|---|---|---|---|
| S01 | +0.17 | 0.679 | 3/6 | S02 | -0.13 | 0.621 | 4/7 |
| S03 | +0.12 | 0.791 | 3/6 | S04 | +0.34 | 0.261 | 4/6 |
| S05 | -0.14 | 0.759 | 4/7 | S06 | +0.03 | 0.937 | 4/7 |
| S07 | -0.16 | 0.641 | 3/7 | S08 | -0.13 | 0.652 | 2/7 |
| S09 | +0.33 | 0.113 | 5/7 | S10 | -0.20 | 0.442 | 2/6 |
| S11 | -0.05 | 0.795 | 4/7 | S12 | +0.01 | 0.979 | 3/6 |
| S13 | +0.05 | 0.894 | 3/7 | S14 | +0.24 | 0.476 | 4/7 |
| S15 | -0.43 | 0.089 | 1/7 | S16 | +0.05 | 0.853 | 3/7 |
| S17 | +0.25 | 0.600 | 4/5 | S18 | +0.21 | 0.534 | 4/7 |
| S19 | +0.46 | 0.195 | 5/7 | S20 | +0.19 | 0.411 | 4/7 |
| S21 | -0.16 | 0.359 | 2/7 | S22 | +0.01 | 0.980 | 3/7 |
| S23 | -0.16 | 0.385 | 2/7 | S24 | -0.15 | 0.469 | 3/7 |
| S25 | -0.50 | 0.011 | 0/7 | S26 | -0.04 | 0.849 | 4/7 |
| S27 | -0.17 | 0.513 | 4/7 | S28 | -0.30 | 0.202 | 2/7 |
| O01 | -0.26 | 0.199 | 2/7 | O02 | -0.05 | 0.858 | 4/7 |
| O03 | -0.17 | 0.549 | 3/7 | O04 | -0.45 | 0.024 | 0/7 |
| O05 | -0.12 | 0.537 | 2/7 | O06 | -0.04 | 0.807 | 3/7 |
| O07 | -0.10 | 0.652 | 3/7 | O08 | -0.20 | 0.407 | 3/7 |
| O09 | -0.49 | 0.187 | 1/7 | O10 | +0.16 | 0.287 | 5/7 |
| O11 | -0.37 | 0.080 | 2/7 | O12 | +0.05 | 0.843 | 5/7 |
| T01 | +0.00 | 0.992 | 4/7 | T02 | -0.09 | 0.760 | 2/6 |
| T03 | +0.26 | 0.324 | 5/7 | T04 | -0.41 | 0.164 | 2/6 |
| T05 | -0.46 | 0.199 | 2/6 | T06 | -0.85 | 0.024 | 1/7 |
| T07 | -0.16 | 0.633 | 2/7 | T08 | -0.18 | 0.450 | 3/7 |
| T09 | +0.12 | 0.711 | 4/7 | T10 | +0.04 | 0.875 | 4/7 |
| T11 | -0.34 | 0.280 | 3/7 | T12 | -0.25 | 0.342 | 2/7 |
| T13 | -0.20 | 0.512 | 3/7 | T14 | -0.45 | 0.088 | 2/7 |
| T15 | +0.01 | 0.967 | 4/6 | T16 | +0.17 | 0.551 | 4/6 |
| T17 | -0.14 | 0.603 | 3/7 | T18 | -0.11 | 0.656 | 3/7 |
| T19 | -0.03 | 0.720 | 2/7 | T20 | -0.68 | 0.005 | 0/7 |
| T21 | -0.52 | 0.127 | 2/7 | T22 | -0.06 | 0.817 | 3/7 |
| T23 | -0.20 | 0.512 | 4/7 | T24 | -0.14 | 0.617 | 3/7 |
| T25 | -0.15 | 0.637 | 3/7 | T26 | -0.19 | 0.504 | 3/7 |
| T27 | -0.16 | 0.691 | 3/7 | T28 | -0.30 | 0.157 | 1/7 |
| T29 | +0.41 | 0.207 | 4/6 | T30 | -0.13 | 0.628 | 3/7 |
| R01 | +0.71 | 0.011 | 5/6 | R02 | -0.52 | 0.140 | 3/7 |
| R03 | +0.02 | 0.899 | 3/7 | R04 | +0.22 | 0.652 | 5/7 |
| R05 | +0.44 | 0.106 | 4/6 | R06 | -0.14 | 0.421 | 3/6 |
| R07 | -0.07 | 0.627 | 3/7 | R08 | -0.24 | 0.364 | 2/7 |
| R09 | -0.18 | 0.203 | 3/7 | R10 | +0.14 | 0.605 | 5/7 |
| X01 | -0.03 | 0.737 | 4/7 | X02 | -0.34 | 0.013 | 0/7 |
| X03 | -0.07 | 0.259 | 4/7 | X04 | +0.17 | 0.345 | 3/6 |
| X05 | -0.06 | 0.074 | 2/7 | X06 | +0.01 | 0.841 | 4/7 |
| X07 | -0.12 | 0.167 | 1/6 | X08 | -0.22 | 0.125 | 2/6 |
| X09 | -0.08 | 0.000 | 0/7 | X10 | -0.07 | 0.553 | 1/7 |
| M01 | +0.03 | 0.612 | 3/6 | M02 | -0.05 | 0.729 | 2/6 |
| M03 | -0.04 | 0.917 | 2/6 | M04 | +0.06 | 0.878 | 2/5 |
| M05 | +0.09 | 0.753 | 4/7 | M06 | -0.41 | 0.052 | 2/6 |
| M07 | -0.16 | 0.718 | 3/6 | M08 | -0.15 | 0.570 | 2/6 |
| M09 | -0.46 | 0.251 | 1/6 | M10 | -0.04 | 0.887 | 3/7 |

## Batch 3, every rule

| Rule | % a month | p | Good years | Rule | % a month | p | Good years |
|---|---|---|---|---|---|---|---|
| A001 | -0.32 | 0.291 | 1/7 | A002 | -0.51 | 0.225 | 2/7 |
| A003 | +0.05 | 0.890 | 4/7 | A004 | -0.06 | 0.622 | 2/7 |
| A005 | -0.55 | 0.058 | 2/7 | A006 | -0.71 | 0.059 | 2/7 |
| A007 | -0.38 | 0.285 | 4/7 | A008 | -0.06 | 0.673 | 3/7 |
| A009 | -0.30 | 0.284 | 1/7 | A010 | -0.27 | 0.483 | 2/7 |
| A011 | -0.19 | 0.586 | 3/7 | A012 | -0.11 | 0.402 | 2/7 |
| A013 | -1.12 | 0.000 | 0/7 | A014 | -1.41 | 0.000 | 0/7 |
| A015 | -1.14 | 0.001 | 0/7 | A016 | -0.01 | 0.928 | 3/7 |
| A017 | -0.45 | 0.099 | 2/7 | A018 | -0.71 | 0.044 | 2/7 |
| A019 | -0.33 | 0.358 | 3/7 | A020 | -0.04 | 0.746 | 1/7 |
| A021 | -0.71 | 0.018 | 1/7 | A022 | -0.80 | 0.043 | 1/7 |
| A023 | -0.74 | 0.052 | 2/7 | A024 | -0.06 | 0.667 | 3/7 |
| A025 | -0.67 | 0.089 | 1/7 | A026 | -0.12 | 0.743 | 3/7 |
| A027 | -0.04 | 0.781 | 1/7 | A028 | -0.55 | 0.042 | 2/7 |
| A029 | -0.72 | 0.048 | 2/7 | A030 | -0.50 | 0.171 | 4/7 |
| A031 | -0.10 | 0.466 | 2/7 | A032 | -0.40 | 0.332 | 3/7 |
| A033 | -0.35 | 0.408 | 3/7 | A034 | -0.05 | 0.660 | 3/7 |
| A035 | -0.42 | 0.159 | 2/7 | A036 | -0.64 | 0.079 | 2/7 |
| A037 | -0.44 | 0.301 | 3/7 | A038 | +0.08 | 0.542 | 4/7 |
| A039 | -1.09 | 0.021 | 1/7 | A040 | -0.66 | 0.117 | 2/7 |
| A041 | -0.19 | 0.228 | 2/7 | A042 | -0.53 | 0.059 | 1/7 |
| A043 | -0.78 | 0.032 | 1/7 | A044 | -0.51 | 0.181 | 2/7 |
| A045 | -0.04 | 0.753 | 3/7 | A046 | -0.51 | 0.092 | 1/7 |
| A047 | -0.88 | 0.024 | 1/7 | A048 | -0.24 | 0.505 | 2/7 |
| A049 | +0.02 | 0.842 | 3/7 | A050 | -0.27 | 0.358 | 3/7 |
| A051 | -0.52 | 0.194 | 3/7 | A052 | -0.26 | 0.492 | 2/7 |
| A053 | -0.11 | 0.415 | 4/7 | A054 | -0.17 | 0.623 | 2/7 |
| A055 | -0.21 | 0.627 | 2/7 | A056 | -0.01 | 0.983 | 2/7 |
| A057 | -0.04 | 0.767 | 4/7 | A058 | +0.00 | 0.996 | 3/7 |
| A059 | -0.05 | 0.902 | 4/7 | A060 | +0.18 | 0.653 | 5/7 |
| A061 | -0.02 | 0.844 | 4/7 | A062 | -0.48 | 0.036 | 0/7 |
| A063 | -0.64 | 0.038 | 0/7 | A064 | -0.49 | 0.166 | 1/7 |
| A065 | -0.04 | 0.724 | 2/7 | A066 | -0.49 | 0.091 | 2/7 |
| A067 | -0.69 | 0.061 | 2/7 | A068 | -0.64 | 0.101 | 1/7 |
| A069 | -0.12 | 0.370 | 3/7 | A070 | +0.28 | 0.333 | 5/7 |
| A071 | +0.26 | 0.480 | 5/7 | A072 | +0.16 | 0.700 | 3/7 |
| A073 | -0.03 | 0.797 | 4/7 | A074 | +0.12 | 0.699 | 3/7 |
| A075 | +0.01 | 0.970 | 5/7 | A076 | +0.38 | 0.367 | 4/7 |
| A077 | -0.06 | 0.668 | 3/7 | A078 | +0.42 | 0.313 | 6/7 |
| A079 | +0.60 | 0.117 | 5/7 | A080 | -0.14 | 0.347 | 3/7 |
| A081 | -0.30 | 0.364 | 2/7 | A082 | -0.21 | 0.617 | 2/7 |
| A083 | -0.06 | 0.873 | 3/7 | A084 | -0.12 | 0.395 | 1/7 |
| A085 | +0.19 | 0.482 | 4/7 | A086 | +0.18 | 0.635 | 3/7 |
| A087 | -0.03 | 0.941 | 2/7 | A088 | -0.03 | 0.809 | 4/7 |
| A089 | +0.51 | 0.056 | 5/7 | A090 | +0.56 | 0.093 | 3/7 |
| A091 | +0.60 | 0.112 | 4/7 | A092 | +0.08 | 0.524 | 6/7 |
| A093 | -0.13 | 0.698 | 3/7 | A094 | -0.17 | 0.687 | 3/7 |
| A095 | +0.35 | 0.436 | 4/7 | A096 | -0.23 | 0.089 | 1/7 |
| A097 | -0.50 | 0.136 | 2/7 | A098 | -0.62 | 0.160 | 1/7 |
| A099 | -0.29 | 0.513 | 2/7 | A100 | -0.24 | 0.057 | 1/7 |
| A101 | -0.12 | 0.767 | 3/6 | A102 | +0.05 | 0.920 | 3/6 |
| A103 | +0.37 | 0.441 | 4/6 | A104 | -0.11 | 0.393 | 2/7 |
| A105 | +0.21 | 0.505 | 4/7 | A106 | +0.27 | 0.478 | 3/7 |
| A107 | +0.64 | 0.107 | 5/7 | A108 | -0.12 | 0.372 | 2/7 |
| A109 | -0.14 | 0.697 | 3/7 | A110 | -0.06 | 0.884 | 3/7 |
| A111 | +0.06 | 0.898 | 4/7 | A112 | -0.18 | 0.149 | 3/7 |
| A113 | -0.17 | 0.580 | 2/7 | A114 | -0.44 | 0.244 | 2/7 |
| A115 | -0.09 | 0.824 | 3/7 | A116 | -0.04 | 0.763 | 4/7 |
| A117 | +0.06 | 0.870 | 3/6 | A118 | +0.08 | 0.845 | 4/6 |
| A119 | +0.17 | 0.726 | 4/6 | A120 | -0.03 | 0.782 | 4/7 |
| A121 | -0.21 | 0.533 | 3/7 | A122 | -0.40 | 0.311 | 2/7 |
| A123 | -0.15 | 0.730 | 5/7 | A124 | +0.08 | 0.577 | 5/7 |
| A125 | +0.60 | 0.119 | 4/5 | A126 | +0.80 | 0.090 | 4/5 |
| A127 | +0.90 | 0.069 | 4/5 | A128 | -0.17 | 0.168 | 1/7 |
| A129 | -0.21 | 0.460 | 2/7 | A130 | -0.13 | 0.682 | 2/7 |
| A131 | -0.21 | 0.566 | 3/7 | A132 | -0.03 | 0.782 | 3/7 |
| A133 | -0.80 | 0.078 | 2/7 | A134 | -0.83 | 0.086 | 3/7 |
| A135 | -0.85 | 0.138 | 2/7 | A136 | +0.00 | 0.992 | 4/7 |
| A137 | -0.53 | 0.211 | 2/7 | A138 | -0.58 | 0.197 | 3/7 |
| A139 | -0.59 | 0.229 | 3/7 | A140 | +0.03 | 0.809 | 4/7 |
| A141 | -0.26 | 0.393 | 3/7 | A142 | -0.56 | 0.143 | 3/7 |
| A143 | -0.21 | 0.602 | 3/7 | A144 | +0.30 | 0.016 | 6/7 |
| A145 | +0.06 | 0.843 | 4/7 | A146 | -0.02 | 0.958 | 4/7 |
| A147 | +0.05 | 0.891 | 3/7 | A148 | +0.11 | 0.385 | 3/7 |
| A149 | +0.08 | 0.800 | 5/7 | A150 | +0.23 | 0.533 | 4/7 |
| A151 | -0.05 | 0.896 | 3/7 | A152 | -0.18 | 0.170 | 0/7 |
| A153 | -0.13 | 0.670 | 3/7 | A154 | -0.04 | 0.921 | 3/7 |
| A155 | -0.11 | 0.785 | 3/7 | A156 | -0.13 | 0.318 | 3/7 |
| A157 | +0.29 | 0.298 | 6/7 | A158 | +0.38 | 0.288 | 5/7 |
| A159 | +0.32 | 0.401 | 5/7 | A160 | +0.12 | 0.313 | 5/6 |
| A161 | -0.13 | 0.612 | 4/7 | A162 | -0.19 | 0.531 | 3/7 |
| A163 | +0.06 | 0.871 | 4/7 | A164 | +0.11 | 0.330 | 7/7 |
| A165 | -0.12 | 0.713 | 3/7 | A166 | -0.41 | 0.292 | 4/7 |
| A167 | -0.11 | 0.800 | 3/7 | A168 | +0.34 | 0.031 | 5/6 |
| A169 | +0.23 | 0.420 | 5/7 | A170 | +0.18 | 0.588 | 5/7 |
| A171 | +0.19 | 0.652 | 4/7 | A172 | +0.32 | 0.006 | 6/7 |
| A173 | -0.15 | 0.729 | 4/7 | A174 | +0.15 | 0.744 | 4/7 |
| A175 | -0.03 | 0.801 | 2/7 | A176 | +0.12 | 0.699 | 1/7 |
| A177 | +0.04 | 0.920 | 2/7 | A178 | +0.24 | 0.524 | 3/7 |
| A179 | -0.05 | 0.699 | 2/7 | B01 | +0.03 | 0.946 | 3/7 |
| B02 | +0.14 | 0.702 | 4/7 | B03 | +0.04 | 0.906 | 4/7 |
| B04 | -0.26 | 0.418 | 4/7 | B05 | -0.17 | 0.649 | 3/7 |
| B06 | -0.27 | 0.460 | 2/7 | B07 | -0.10 | 0.798 | 4/7 |
| B08 | +0.18 | 0.642 | 3/7 | B09 | +0.47 | 0.188 | 5/7 |
| B10 | -0.09 | 0.717 | 2/7 | B11 | -0.41 | 0.127 | 1/7 |
| B12 | +0.18 | 0.557 | 5/7 | B13 | +0.03 | 0.917 | 3/7 |
| B14 | +0.17 | 0.596 | 4/7 | B15 | -0.17 | 0.581 | 4/7 |
| B16 | +0.02 | 0.947 | 3/7 | B17 | +0.03 | 0.941 | 4/7 |
| B18 | -0.14 | 0.692 | 4/7 | B19 | -0.12 | 0.743 | 3/7 |
| B20 | -0.07 | 0.844 | 4/7 | B21 | +0.19 | 0.605 | 3/7 |
| B22 | -0.18 | 0.481 | 3/7 | B23 | -0.42 | 0.088 | 2/7 |
| B24 | -0.16 | 0.572 | 4/7 | B25 | -0.16 | 0.573 | 3/7 |
| B26 | -0.04 | 0.878 | 2/7 | B27 | -0.10 | 0.710 | 3/7 |
| B28 | +0.22 | 0.329 | 4/7 | B29 | +0.15 | 0.569 | 4/7 |
| B30 | -0.16 | 0.561 | 2/7 | B31 | -0.17 | 0.532 | 4/7 |
| B32 | -0.34 | 0.226 | 1/7 | B33 | -0.41 | 0.111 | 1/7 |
| B34 | -0.03 | 0.912 | 4/7 | B35 | -0.03 | 0.920 | 3/7 |
| B36 | -0.22 | 0.464 | 4/7 | B37 | -0.47 | 0.104 | 2/7 |
| B38 | +0.43 | 0.103 | 6/7 | B39 | -0.53 | 0.066 | 2/7 |
| B40 | -0.35 | 0.212 | 2/7 | B41 | +0.07 | 0.822 | 4/7 |
| B42 | +0.17 | 0.560 | 3/7 | B43 | -0.37 | 0.142 | 3/7 |
| B44 | -0.35 | 0.184 | 1/7 | C01 | -0.13 | 0.634 | 2/7 |
| D01 | +0.19 | 0.463 | 5/7 | E01 | +0.01 | 0.944 | 3/6 |
| C02 | +0.29 | 0.402 | 3/7 | D02 | +0.16 | 0.649 | 3/7 |
| E02 | +0.17 | 0.427 | 3/6 | C03 | +0.41 | 0.227 | 5/7 |
| D03 | +0.30 | 0.377 | 5/7 | E03 | +0.46 | 0.029 | 4/6 |
| C04 | +0.46 | 0.253 | 5/7 | D04 | +0.32 | 0.390 | 5/7 |
| E04 | +0.31 | 0.204 | 4/6 | C05 | -0.04 | 0.913 | 3/6 |
| D05 | +0.07 | 0.852 | 4/6 | E05 | -0.21 | 0.310 | 1/6 |
| C06 | -0.31 | 0.312 | 3/7 | D06 | +0.03 | 0.923 | 5/7 |
| E06 | -0.11 | 0.524 | 2/6 | C07 | -0.04 | 0.871 | 4/7 |
| D07 | +0.24 | 0.531 | 3/7 | E07 | -0.07 | 0.671 | 2/6 |
| C08 | -0.27 | 0.338 | 3/7 | D08 | +0.07 | 0.778 | 4/7 |
| E08 | -0.03 | 0.849 | 3/6 | C09 | +0.22 | 0.559 | 4/7 |
| D09 | +0.07 | 0.854 | 2/7 | E09 | +0.15 | 0.513 | 3/6 |
| C10 | +0.17 | 0.605 | 4/7 | D10 | -0.19 | 0.546 | 1/7 |
| E10 | +0.09 | 0.705 | 3/6 | C11 | +0.28 | 0.392 | 3/6 |
| D11 | -0.04 | 0.902 | 2/6 | E11 | +0.16 | 0.485 | 3/6 |
| C12 | -0.23 | 0.560 | 2/7 | D12 | -0.00 | 0.992 | 4/7 |
| E12 | +0.08 | 0.751 | 5/6 | C13 | -0.03 | 0.937 | 4/7 |
| D13 | -0.04 | 0.928 | 4/7 | E13 | -0.18 | 0.572 | 3/6 |
| C14 | +0.13 | 0.722 | 4/7 | D14 | +0.20 | 0.590 | 5/7 |
| E14 | +0.08 | 0.761 | 3/6 | C15 | -0.12 | 0.486 | 3/7 |
| D15 | -0.14 | 0.372 | 2/7 | E15 | -0.15 | 0.210 | 2/6 |
| C16 | -0.13 | 0.605 | 4/7 | D16 | +0.11 | 0.637 | 5/7 |
| E16 | +0.14 | 0.431 | 3/6 | C17 | -0.44 | 0.041 | 1/7 |
| D17 | -0.70 | 0.000 | 0/7 | E17 | -0.41 | 0.015 | 1/6 |
| C18 | -0.19 | 0.306 | 3/7 | D18 | -0.04 | 0.809 | 2/7 |
| E18 | -0.10 | 0.510 | 1/6 | C19 | +0.12 | 0.725 | 3/6 |
| D19 | +0.11 | 0.769 | 3/6 | E19 | +0.09 | 0.683 | 3/6 |
| C20 | -0.04 | 0.875 | 4/7 | D20 | -0.51 | 0.063 | 1/7 |
| E20 | -0.15 | 0.424 | 2/6 | C21 | +0.26 | 0.204 | 5/7 |
| D21 | +0.04 | 0.831 | 4/7 | E21 | +0.18 | 0.266 | 3/6 |
| C22 | -0.20 | 0.259 | 1/7 | D22 | -0.11 | 0.579 | 2/7 |
| E22 | -0.09 | 0.559 | 2/6 | C23 | -0.01 | 0.950 | 3/7 |
| D23 | -0.42 | 0.089 | 1/7 | E23 | -0.02 | 0.925 | 3/6 |
| C24 | -0.12 | 0.534 | 2/7 | D24 | -0.15 | 0.491 | 2/7 |
| E24 | -0.17 | 0.274 | 3/6 | C25 | -0.31 | 0.196 | 3/7 |
| D25 | -0.31 | 0.192 | 2/7 | E25 | -0.19 | 0.246 | 1/6 |
| C26 | +0.26 | 0.270 | 3/7 | D26 | +0.17 | 0.492 | 3/7 |
| E26 | -0.06 | 0.651 | 2/6 | C27 | +0.26 | 0.408 | 5/7 |
| D27 | +0.33 | 0.285 | 6/7 | E27 | +0.08 | 0.641 | 4/6 |
| C28 | -0.14 | 0.564 | 3/7 | D28 | +0.16 | 0.567 | 5/7 |
| E28 | -0.16 | 0.383 | 3/6 | C29 | -0.18 | 0.585 | 2/7 |
| D29 | +0.20 | 0.497 | 5/7 | E29 | -0.02 | 0.924 | 3/6 |
| C30 | -0.18 | 0.678 | 4/7 | D30 | -0.20 | 0.645 | 3/7 |
| E30 | -0.24 | 0.448 | 3/6 | C31 | -0.12 | 0.758 | 4/7 |
| D31 | -0.06 | 0.880 | 4/7 | E31 | -0.25 | 0.342 | 2/6 |
| C32 | -0.17 | 0.502 | 3/7 | D32 | -0.18 | 0.492 | 2/7 |
| E32 | -0.18 | 0.303 | 1/6 | C33 | -0.21 | 0.284 | 2/7 |
| D33 | -0.17 | 0.349 | 2/7 | E33 | -0.15 | 0.280 | 3/6 |
| C34 | -0.25 | 0.294 | 1/7 | D34 | -0.47 | 0.033 | 1/7 |
| E34 | -0.17 | 0.279 | 2/6 | C35 | -0.08 | 0.707 | 2/7 |
| D35 | -0.46 | 0.043 | 1/7 | E35 | -0.02 | 0.912 | 2/6 |
| C36 | -0.28 | 0.245 | 3/7 | D36 | -0.25 | 0.239 | 1/7 |
| E36 | -0.21 | 0.194 | 2/6 | C37 | +0.04 | 0.858 | 4/7 |
| D37 | -0.45 | 0.049 | 1/7 | E37 | -0.13 | 0.303 | 2/6 |
| C38 | -0.28 | 0.275 | 3/7 | D38 | -0.21 | 0.422 | 1/7 |
| E38 | -0.22 | 0.166 | 2/6 | C39 | -0.05 | 0.794 | 3/7 |
| D39 | +0.04 | 0.874 | 3/7 | E39 | -0.01 | 0.941 | 4/6 |
| C40 | +0.27 | 0.447 | 4/7 | D40 | +0.03 | 0.927 | 3/7 |
| E40 | +0.07 | 0.742 | 3/6 | C41 | -0.48 | 0.126 | 0/5 |
| D41 | -0.32 | 0.341 | 2/5 | E41 | -0.36 | 0.055 | 0/5 |
| C42 | -0.26 | 0.632 | 1/5 | D42 | -0.13 | 0.796 | 2/5 |
| E42 | +0.00 | 0.999 | 3/5 | C43 | -0.17 | 0.452 | 3/7 |
| D43 | -0.09 | 0.693 | 4/7 | E43 | -0.23 | 0.208 | 1/6 |
| C44 | -0.45 | 0.131 | 2/7 | D44 | -0.26 | 0.351 | 2/7 |
| E44 | -0.19 | 0.326 | 2/6 | C45 | -0.20 | 0.331 | 2/7 |
| D45 | -0.25 | 0.170 | 2/7 | E45 | -0.07 | 0.580 | 1/6 |
| F01 | +0.14 | 0.563 | 4/6 | G01 | +0.28 | 0.503 | 3/6 |
| F02 | -0.20 | 0.283 | 2/6 | G02 | +0.11 | 0.704 | 4/7 |
| F03 | +0.00 | 0.999 | 3/6 | G03 | -0.07 | 0.871 | 3/6 |
| F04 | +0.15 | 0.457 | 4/6 | G04 | +0.17 | 0.590 | 2/7 |
| F05 | -0.19 | 0.566 | 3/6 | G05 | -0.11 | 0.809 | 4/7 |
| F06 | +0.08 | 0.788 | 4/6 | G06 | +0.02 | 0.954 | 5/7 |
| F07 | -0.20 | 0.401 | 2/6 | G07 | -0.09 | 0.802 | 4/7 |
| F08 | -0.15 | 0.565 | 2/6 | G08 | -0.10 | 0.717 | 2/7 |
| F09 | +0.17 | 0.355 | 5/6 | G09 | -0.07 | 0.698 | 4/7 |
| F10 | -0.18 | 0.186 | 2/6 | G10 | -0.38 | 0.221 | 1/6 |
| F11 | -0.09 | 0.559 | 3/6 | G11 | -0.17 | 0.374 | 2/7 |
| F12 | +0.03 | 0.878 | 3/6 | G12 | -0.04 | 0.916 | 4/7 |
| F13 | -0.10 | 0.680 | 2/6 | G13 | -0.06 | 0.885 | 3/7 |
| F14 | -0.02 | 0.918 | 2/6 | G14 | +0.00 | 0.992 | 2/7 |
| F15 | -0.34 | 0.044 | 1/6 | G15 | -0.60 | 0.024 | 0/7 |
| F16 | +0.25 | 0.273 | 4/6 | F17 | +0.03 | 0.931 | 4/5 |
| G17 | +0.06 | 0.902 | 3/5 | F18 | +0.16 | 0.427 | 4/6 |
| G18 | +0.35 | 0.316 | 5/7 | F19 | +0.29 | 0.171 | 4/6 |
| G19 | +0.04 | 0.918 | 3/7 | F20 | +0.10 | 0.491 | 4/6 |
| G20 | +0.02 | 0.930 | 4/7 | F21 | -0.19 | 0.265 | 2/6 |
| G21 | -0.10 | 0.554 | 3/7 | F22 | -0.25 | 0.089 | 1/6 |
| G22 | -0.60 | 0.001 | 0/7 | F23 | -0.03 | 0.817 | 3/6 |
| G23 | -0.07 | 0.780 | 4/7 | F24 | -0.23 | 0.148 | 1/6 |
| G24 | -0.32 | 0.161 | 2/7 | F25 | -0.22 | 0.222 | 3/6 |
| G25 | -0.19 | 0.398 | 2/7 | F26 | +0.00 | 0.994 | 2/6 |
| G26 | -0.32 | 0.226 | 2/7 | F27 | -0.12 | 0.530 | 3/6 |
| G27 | -0.12 | 0.661 | 4/7 | F28 | -0.26 | 0.164 | 2/6 |
| G28 | -0.42 | 0.035 | 1/7 | F29 | +0.05 | 0.756 | 4/6 |
| G29 | -0.11 | 0.591 | 2/7 | F30 | -0.16 | 0.207 | 3/6 |
| G30 | -0.13 | 0.500 | 2/7 | F31 | -0.07 | 0.621 | 2/6 |
| G31 | -0.17 | 0.448 | 2/7 | F32 | -0.33 | 0.171 | 3/6 |
| G32 | -0.56 | 0.118 | 2/7 | F33 | +0.09 | 0.543 | 4/6 |
| G33 | +0.09 | 0.588 | 5/7 | F34 | +0.03 | 0.836 | 3/6 |
| G34 | +0.15 | 0.522 | 4/7 | H01 | +0.06 | 0.819 | 5/7 |
| I01 | -0.28 | 0.213 | 2/7 | H02 | -0.70 | 0.015 | 1/7 |
| I02 | -0.71 | 0.013 | 1/7 | H03 | -0.07 | 0.671 | 3/7 |
| I03 | -0.25 | 0.170 | 1/7 | H04 | +0.15 | 0.351 | 6/7 |
| I04 | -0.11 | 0.525 | 3/7 | H05 | -0.04 | 0.889 | 3/7 |
| I05 | -0.12 | 0.658 | 2/7 | H06 | -0.62 | 0.004 | 0/7 |
| I06 | -0.66 | 0.004 | 0/7 | H07 | +0.16 | 0.410 | 4/7 |
| I07 | +0.08 | 0.682 | 4/7 | H08 | -0.33 | 0.117 | 1/7 |
| I08 | -0.26 | 0.245 | 2/7 | H09 | -0.57 | 0.089 | 1/7 |
| I09 | -0.65 | 0.049 | 1/7 | H10 | -0.12 | 0.540 | 2/7 |
| I10 | -0.11 | 0.477 | 2/7 | H11 | +0.16 | 0.312 | 3/7 |
| I11 | -0.03 | 0.856 | 4/7 | H12 | -0.27 | 0.056 | 1/7 |
| I12 | -0.42 | 0.026 | 1/7 | H13 | -0.03 | 0.909 | 5/7 |
| I13 | +0.19 | 0.445 | 5/7 | H14 | +0.16 | 0.504 | 5/7 |
| I14 | +0.08 | 0.636 | 5/7 | H15 | -0.07 | 0.630 | 1/7 |
| I15 | -0.38 | 0.002 | 1/7 | H16 | +0.08 | 0.745 | 4/7 |
| I16 | -0.42 | 0.133 | 1/7 | H17 | +0.31 | 0.117 | 4/7 |
| I17 | +0.18 | 0.430 | 3/7 | H18 | -0.28 | 0.299 | 3/7 |
| I18 | -0.27 | 0.314 | 4/7 | H19 | -0.08 | 0.757 | 4/7 |
| I19 | -0.34 | 0.216 | 2/7 | H20 | -0.33 | 0.117 | 2/7 |
| I20 | -0.23 | 0.261 | 3/7 | H21 | -0.56 | 0.052 | 3/7 |
| I21 | -0.76 | 0.017 | 1/7 | H22 | -0.04 | 0.845 | 5/7 |
| I22 | +0.03 | 0.887 | 4/7 | J01 | -0.03 | 0.797 | 4/7 |
| J02 | +0.14 | 0.035 | 6/7 | J03 | -0.09 | 0.458 | 3/7 |
| J04 | +0.01 | 0.864 | 2/7 | J05 | -0.05 | 0.336 | 2/7 |
| J06 | -0.11 | 0.023 | 0/7 | J07 | +0.02 | 0.814 | 5/7 |
| J08 | -0.17 | 0.069 | 1/7 | J09 | +0.04 | 0.406 | 4/7 |
| J10 | -0.01 | 0.810 | 2/7 | J11 | -0.07 | 0.110 | 2/7 |
| J12 | -0.07 | 0.026 | 3/7 | J13 | -0.06 | 0.068 | 2/7 |
| J14 | +0.01 | 0.780 | 2/7 | J15 | +0.02 | 0.515 | 3/7 |
| J16 | +0.08 | 0.044 | 3/7 | J17 | +0.07 | 0.129 | 3/7 |
| J18 | +0.01 | 0.932 | 4/7 | J19 | +0.09 | 0.410 | 6/7 |
| J20 | -0.01 | 0.957 | 4/7 | J21 | -0.35 | 0.050 | 2/7 |
| J22 | -0.11 | 0.647 | 3/7 | J23 | +0.02 | 0.929 | 3/7 |
| K01 | -0.25 | 0.449 | 3/7 | K02 | -0.25 | 0.377 | 3/7 |
| K03 | -0.11 | 0.322 | 2/7 | K04 | -0.30 | 0.398 | 3/7 |
| K05 | -0.12 | 0.759 | 4/7 | K06 | -0.15 | 0.665 | 3/7 |
| K07 | +0.06 | 0.596 | 4/7 | K08 | -0.07 | 0.831 | 3/7 |

# Follow-ups, 2026-12-18

Three follow-ups the owner asked for, run one at a time. Each part is committed before it is scored.

## Follow-up 1: one ridge blend of the 22 market states (fixed before scoring)

Program `ml1.py`, SHA-256 `428ab003221d5df816caf9e3d0a9e105f07abfb1c5700aa1b72f2ca4b7afadf3`. It imports `rules3.py` `4c19d1a7e5eea839` unchanged. Years 2017-2023 only.

- **Inputs:** the 22 states of `rules3.py` (`ST`), as known at each close, already lagged there. A day with any state missing is
  not used to fit and gets no forecast (cash that day). Nothing is filled.
- **Target:** the market's return over cash summed over the 21 sessions a position set at that close would earn (sessions t+2 to t+22).
- **Model:** ridge regression on states standardized with the fitting rows' own mean and deviation. Refitted at each month's last
  close on all earlier days whose 21-session window has already ended (expanding window, at least 252 rows, so trading starts in April 2018).
- **Penalty:** chosen at each refit inside the fitting rows only. Fit on the first 70% by date, with rows whose window reaches the
  last 30% dropped; take the penalty with the smallest squared error on the last 30%, from 0.01, 0.1, 1, 10, 100 times the row
  count; a tie keeps the larger. Then refit on all rows. No test-period result enters the choice.
- **Positions, updated daily from the last refit:** *sign*: long 1 if the forecast is above 0, short 1 if below. *Clip*: the forecast divided by
  the root mean square of that refit's fitted values, held between -1 and 1.
- **Scoring:** `fund_t` and `evaluate` of batch 3, unchanged: traded at the next close, 1 basis point a round trip, benchmark the
  same market at the same volatility, lead rule as batch 3 (p of 0.10 or less two-sided with a gain, positive at double cost,
  5 good years in 7 rounded up, positive without the best 3 months).
- **Eight variants, eight tries:** L01 and L02 10-year Treasury (sign, clip); L03 and L04 SPY; L05 and L06 QQQ; L07 and L08 IWM.
  Luck alone gives about 0.4 of 8 with a gain at p of 0.10 or less. The eight are not independent.
- **Seen before scoring:** positions only (70 refits, first forecast 2018-04-02, 34 to 66 sign changes per market). No return of any variant.
- **Checks after scoring:** data cut at 2021-06-30 must give the same daily values before May 2021; a Sonnet agent rebuilds any lead.

### Follow-up 1 results: no lead

Scored once, after commit `168953f3`. 69 months from April 2018, six years, so 5 good years are needed.

| Variant | % a month | t | p | At double cost | Good years | Without best 3 | Verdict |
|---|---|---|---|---|---|---|---|
| L01 10-year Treasury, sign | +0.04 | 0.10 | 0.920 | +0.03 | 3/6 | -0.32 | Fails |
| L02 10-year Treasury, clip | +0.02 | 0.06 | 0.948 | +0.01 | 2/6 | -0.24 | Fails |
| L03 SPY, sign | -0.25 | -0.37 | 0.716 | -0.25 | 2/6 | -0.86 | Fails |
| L04 SPY, clip | -0.20 | -0.38 | 0.709 | -0.21 | 3/6 | -0.69 | Fails |
| L05 QQQ, sign | +0.08 | 0.09 | 0.934 | +0.07 | 2/6 | -0.96 | Fails |
| L06 QQQ, clip | +0.12 | 0.17 | 0.864 | +0.11 | 4/6 | -0.60 | Fails |
| L07 IWM, sign | -1.13 | -1.07 | 0.297 | -1.14 | 2/6 | -2.01 | Fails |
| L08 IWM, clip | -0.36 | -0.44 | 0.665 | -0.37 | 2/6 | -1.08 | Fails |

- **The blend does not time any of the four markets.** Every variant lost in 2019 and gained in 2022; nothing else is steady.
- **Look-ahead check:** with data cut at 2021-06-30, all eight give identical daily values before May 2021 (largest difference 0).
- **Recomputed** from the daily rows: the same means and t. No lead, so no rebuild was ordered. Tries added: 8.

## Follow-up 2: sizing the nine kept rules together (fixed before scoring)

Programs `nine.py` `5201419663fea3de` and `mio2.py` `d07895f98f6b4203` (SHA-256, first 16). Years 2017-2023 only.

- **Warning, fixed in advance:** the nine (A172, A144, A168, A089, A127, A126, R01, R05, S09) were picked with hindsight on these same
  years. Any combined figure is flattered by that choice and proves nothing. This compares two ways of sizing, no more.
- **Input:** each rule's daily gain over cash after its own costs, **before any benchmark** (the six timing rules rerun without the
  benchmark term; R01, R05 and S09 never had one). A benchmark cannot be held, so it does not belong in a weight.
- **Walk forward:** weights for a month are set at the last close before it, from each rule's last 252 sessions, and held all month.
  A rule enters once it has traded for 126 sessions. Scored January 2018 to December 2023, 72 months.
- **P1, equal risk:** weights in proportion to one over each rule's daily volatility, summing to 1. A rule idle for the whole
  lookback gets nothing.
- **P2, mixed-integer program (HiGHS through `scipy.optimize.milp`):** most expected gain (lookback mean times 21) less turnover cost.
  Weights sum to at most 1; each rule is held at 10% to 40% of capital or not at all (the integer part); at most 4 rules; with the
  new weights, none of the last 12 finished months would have lost more than 3%. Holding nothing is always allowed.
- **Turnover cost:** 10 basis points per unit of weight changed, charged to both, on top of each rule's own costs.
- **Score:** mean monthly gain over SPY at the same volatility (the book holds stock-market rules), p from 200,000 sign flips,
  two-sided; also given over cash and at double turnover cost. Two tries (P1, P2).
- **Optimizer search:** dskit ships the generic `PyomoSolve` doorway (needs a new subclass) and the DskitJuMP scenario wealth
  programs (whole option units under a CVaR cap, with no turnover term, holding limit or minimum size). Neither fits without
  new code, so this is a scratch program on the same solver idea 10 used.
- **Seen before scoring:** weights only (P1 holds 7.7 rules on average, P2 2.9). No return of either portfolio.

### Follow-up 2 results: neither sizing beats SPY at the same volatility

Scored once, after commit `86fe3ec2`. 72 months, six years. **The nine were picked with hindsight on these years, so every figure
here is flattered and proves nothing.**

| Portfolio | Over SPY at same volatility, % a month | t | p | Good years | Over cash, % a month | t | p | Volatility a year |
|---|---|---|---|---|---|---|---|---|
| P1 equal risk | +0.20 | 1.42 | 0.161 | 5/6 | +0.36 | 2.75 | 0.006 | 3.5% |
| P2 mixed-integer | +0.32 | 1.10 | 0.279 | 2/6 | +0.72 | 3.01 | 0.003 | 8.5% |

- **Neither is a lead** against the benchmark (p above 0.10). Over cash both look strong, which is what picking nine winners in
  hindsight produces; that column is not evidence.
- **The mixed-integer program adds risk, not skill.** It held 2.9 rules on average, mostly the stock-market ones (A089, A126), at
  2.5 times the volatility of equal risk. Its gain over the benchmark came in 2020 and 2022; four of six years were below it.
  Equal risk was steadier: 5 of 6 years, lower t against cash but higher against the benchmark.
- **At double turnover cost:** P1 +0.18, P2 +0.30 over the benchmark. Turnover was 0.19 and 0.26 of capital a month.
- **Recomputed** from the weight files and the nine rules' monthly rows: the same means, t and p. The weights obey every limit
  (10% to 40% or zero, at most 4 held, worst replayed month -3.0%). No independent rebuild by a second agent. Tries added: 2.

## Follow-up 3: one frozen test on 2016 and earlier (plan fixed before any earlier value is read)

The owner opened 2016 and earlier for this test only. Program `test3.py`, SHA-256 `c7bcba6646be3c778a448db32449d6601a244f19f7609f30dff27f30ec08652c`.

- **Rules:** A172, R01 and R05 exactly as coded in `rules3.py` and `rules.py`. `test3.py` is a standalone copy of the functions
  they use; only the dates and input files are arguments. On 2017-2023 it reproduces the stored daily rows of all three with a
  largest difference of 0.
- **Read so far from before 2017:** dates only (local yields and oil start 1999-01-04, local SPY and QQQ 1999-11-01). No value.
- **Sessions:** SPY's own trading days, as in the code. So no rule can start before SPY exists, although yields and oil go back further.
  Using another calendar would change the rules, so that older history stays unread.
- **Span per rule, ending 2016-12-30:** A172 and R05 from SPY's first session (expected 1993-01-29); R01 from QQQ's first session
  (expected 1999-03-10). As in discovery, scoring starts in the month of a rule's first trade: about March 1993 for A172, early 1994 for R05
  (a year of history first), spring 2000 for R01. If the downloads fail, all three use the local files from 1999-11-01 instead.
- **Prices:** closes adjusted for splits only, dividends per adjusted share. QQQ split 2 for 1 in March 2000; neither fund split in
  2017-2023, so this is the same definition as discovery.
- **Statistic:** mean monthly gain after costs over the rule's own benchmark (A172: the 10-year Treasury at the same volatility;
  R05 and R01: cash, since both are already returns over cash or long against short). p from 200,000 random sign flips of
  calendar months, one-sided toward a gain, the direction found in discovery.
- **Pass rule:** Holm at 0.05 across the three: the smallest p must be at most 0.0167, the next 0.025, the last 0.05, stopping at
  the first that fails. t, double cost and good years are given as description only.
- **Data:** FRED DGS10, DGS3MO and DCOILWTICO for 1993-01-01 to 2016-12-31, and Yahoo daily SPY and QQQ with dividends and splits up
  to 2016-12-31; nothing later is requested and no contact details are sent. Stored as `dskit:raw:frozen-test-pre2017-inputs:v20261218`.
  The downloads are the one source for the whole span; the local files are the cross-check.
- **Checks before the test, any failure stops it:** no duplicate or unordered dates; no gap between sessions over 7 calendar days;
  QQQ and SPY share every session from QQQ's start; FRED values equal the local files on every shared date from 1999; SPY and QQQ
  closes within 0.1% of the local split-adjusted closes on every shared date, with the same dividend dates and amounts within 1 cent.
- **One run.** All three results are reported whatever they are. No rerun with any change and no second look after a failure.
  A Sonnet agent then rebuilds each result from the raw files and the rule text.

### Follow-up 3: stopped at the data checks, no test run

After commit `494576e6` the data was downloaded and checked. Three of the fixed checks failed, so by the plan nothing was
scored. **No result of A172, R01 or R05 before 2017 has been computed or seen.** The one look is still unused.

- **Downloaded:** FRED DGS10, DGS3MO, DCOILWTICO for 1993-01-04 to 2016-12-30 (6,260 rows each); Yahoo SPY from 1993-01-29
  (6,026 sessions) and QQQ from 1999-03-10 (4,484 sessions), both to 2016-12-30. 1.3 MB in all. FRED needed three attempts.
- **Passed:** dates ordered with no duplicates; longest gap 7 days; QQQ and SPY share every session; all three FRED series equal
  the local files on all 4,695 shared dates; SPY and QQQ have the same sessions as the local files; SPY dividends match.
- **Failed, SPY closes:** 2 days of 4,320 differ by more than 0.1% (both in August 2015, by 0.10% and 0.11%).
- **Failed, QQQ closes:** 19 days differ by more than 0.1%, 8 by more than 0.5%, the largest 2.6% on 2000-01-05. Most are in 1999-2001 and 2007.
- **Failed, QQQ dividends:** Yahoo has two the local file lacks, 2010-06-25 (0.089, the same amount as the one a week earlier) and 2011-12-27 (0.049).
- **What this means:** the two price sources disagree and nothing here says which is right. A172 and R05 use SPY only for its
  trading days, which agree, and their yields and oil passed every check; only R01 needs the disputed prices.
- **For the owner:** (a) run A172 and R05 now and hold R01, keeping Holm across three; (b) name the price source for R01, or
  allow a third source to settle the 19 days; (c) leave all three until then. The plan and `test3.py` stay frozen as committed.

**Tries added by the follow-ups: 10** (L01 to L08, P1, P2). None is a lead. Programs and outputs: `followups/` under the evidence folder.

### Follow-up 3, owner's decision of 2026-12-18 (written before any run)

The owner chose: run A172 and R05 now, keep Holm across three, and settle QQQ's disputed days with a third free source before R01.

- **Part one, now:** A172 and R05 on 1993-2016 with `test3.py` unchanged (`c7bcba66…`), through the driver `run2.py`
  (SHA-256 `6fa675b36473998b96909835c875d81e5ad2b5300c9ebda85b847f3b7a49efb3`), which leaves R01 out. SPY supplies trading days only; its closes are not used by either rule.
- **Verdicts while R01 is pending:** a rule with p at most 0.0167 passes whatever R01 shows. If neither reaches 0.0167, both fail
  only if R01 also misses 0.0167; otherwise the final verdicts wait for R01.
- **Part two, R01:** a third source's QQQ history to 2016-12-31. On each of the 19 disputed days, the close whose returns into and
  out of that day agree with the third source within 0.1% is used. If the third source settles all 19, R01 runs once on the
  Yahoo series with those days corrected. If any day stays unsettled, R01 is not run and the owner is asked again.
- **QQQ dividends:** the two that only Yahoo lists (2010-06-25, 2011-12-27) are dropped, since the first repeats the payment of a
  week earlier and discovery used the local file's dividends.

### Follow-up 3, part one result: A172 and R05 both fail on 1993-2016

Run once after commit `7e95f2fb`. One-sided p from 200,000 sign flips of months.

| Rule | Months | % a month | t | p | Good years | At double cost | 2017-2023 |
|---|---|---|---|---|---|---|---|
| A172: 10-year Treasury when oil is below its level a month ago | 286 | -0.04 | -0.63 | 0.737 | 13/24 | -0.05 | +0.32 |
| R05: 10-year Treasury in the direction of its past year | 275 | +0.08 | 0.62 | 0.268 | 11/23 | +0.08 | +0.44 |

- **Verdict:** both p are above 0.05, so both fail under Holm whatever R01 shows. Neither is a lead any longer.
- **Rebuild (Sonnet):** from the raw files and the rule text, the same months, means, t and year counts; daily rows equal to
  1e-16 once the cost is dated on the trade day and cash uses the previous published yield. A literal reading of the text moves
  A172 to -0.038% and changes no verdict.
- **R01 not run.** Three free sources of QQQ history (Stooq, MarketWatch, Nasdaq) refused automated downloads, so the 19 disputed
  days are unsettled. By the plan R01 waits for the owner. It would now need p of 0.0167 or less.
- **Evidence:** `followups/test3_part1/` under the evidence folder.

### Follow-up 3, part two plan: R01 (written before any run)

The owner left the choice of price source to the lead ("Your call", 2026-12-19). No third source could be downloaded.

- **Source for the verdict:** the Yahoo download for the whole span from 1999-03-10, as the plan of `494576e6` named the
  downloads the one source. Chosen without running R01 on either source. The two Yahoo-only QQQ dividends stay dropped.
- **Shown beside it, not for the verdict:** the same run with the local file's closes and dividends on every date it has
  (from 1999-11-01). The 19 disputed days are 0.4% of sessions; if the two runs disagree on pass or fail, R01 is reported as unsettled.
- **Pass:** one-sided p of 0.0167 or less, since A172 and R05 failed. One run of each. Then a Sonnet rebuild.
- **Programs:** `test3.py` unchanged; `prep_r01.py` `93921386b99311b6`, `run_r01.py` `42c8c349355eadcf`.

### Follow-up 3, part two result: R01 fails; all three frozen tests failed

Run once on each source after commit `b32f5d38`. 201 months, April 2000 to December 2016.

| Source | % a month | t | p, one-sided | Good years | At double cost | 2017-2023 |
|---|---|---|---|---|---|---|
| Yahoo (for the verdict) | +0.02 | 0.07 | 0.471 | 9/17 | +0.02 | +0.71 |
| Local closes where it has them | +0.02 | 0.08 | 0.470 | 9/17 | +0.02 | |

- **Verdict:** fail (0.0167 needed). The two sources agree, so the 19 disputed days do not matter.
- **Rebuild (Sonnet):** from the input files and the rule text; every one of 4,484 daily values equal, the same months, mean and t.
- **Close of the frozen test:** A172, R05 and R01 all failed on years they had not seen. Their 2017-2023 gains do not carry
  over. S09 (volume surge) and the other batch 3 leads were not tested and stay unproven.
- **Evidence:** `followups/test3_part2/`.

# Study 2 (session `discovery-study-2`, from 2026-12-19)

The owner asked for a second, self-running study: ideas with a stated payer, Opus builders in workflows, loop until one idea is
finalized or six rounds pass. Evidence: `/home/russell/data/dskit/runs/discovery-study-2/v20261219`.

- **Split against luck:** rules are developed on 2017-2020 and then run once, frozen, on 2021-2023.
- **Sent to the frozen run:** gain above 0 at double cost and t of 1.0 or more on the development months; at most four a
  round, highest t first. **Finalized:** one-sided p of 0.05 or less on 2021-2023 (Holm across those sent), positive at
  double cost and without the best 3 months, rebuilt independently, with a plan for a further frozen test on other years.
- **Builders work blind:** they write the program and see positions and counts only. The lead scores, after this commit.
- Costs, timing, benchmarks and the monthly unit are those of batches 2 and 3 unless stated.

## Round 1: rules fixed on 2026-12-19, before scoring

Programs (SHA-256, first 16): `d1.py` `b330e0dc2737d6c2`, `t5.py` `4dd93d9849227700`, `e2.py` `bd57557fa47fd8c2`,
`p3_extract.py` `7015b00a255a4168`, `p3.py` `a52e91b35ace7c81`, `v4_extract.py` `8d640526fe2a46d1`, `v4.py` `cc19dff8a3435c5b`;
engine copy `eng.py` `74ab06eed751b19e`, `common.py` `b4f639b53976ef37`, `book.py` `b3499ef274daae33`. Full rule text:
`round1/RULES.md` `a25ccc5cae590721`. Eleven tries.

| Rule | What is traded | Who pays |
|---|---|---|
| D1a | Monthly: long stocks with an ex-dividend date in the coming month a year ago, short other dividend payers; total returns, beta hedged | income buyers bidding before the ex-date |
| D1b | Long each such stock from 10 sessions to 1 session before last year's ex-date plus 364 days, hedged | the same |
| T5a | 10-year Treasury for the last 5 sessions of each month, against the same Treasury at the same volatility | index bond funds lengthening at month end |
| T5b | The same with the 30-year | the same |
| E2a | Long each stock from 6 sessions before to 5 after its expected report day, hedged | holders shedding risk before a report |
| E2b | The same from 11 sessions to 1 session before | the same |
| P3a | Weekly: long stocks whose calls are dearest against puts at the same strike, short the reverse, hedged | constrained or informed traders using options first |
| P3b | The same monthly | the same |
| P3c | Weekly, on the week's change in that gap | the same |
| V4a | After each monthly expiration: buy the fifth of stock option pairs cheapest against one-year realized volatility, sell the dearest fifth, equal premium, held to expiry | option buyers chasing a story |
| V4b | The same, cheapness against the stock's own 75 to 150 day options | holders who fear near-term news |

- **E2 report days** are read from option prices (no announcement dates are held): a fall of more than 10% in at-the-money
  volatility that is the largest within 30 sessions either side. Only 47% of predicted days have a detected day within 5
  sessions the next year, so the windows are noisy.
- **V4 changed before scoring:** the 598-stock option table holds only out-of-the-money options, so no call and put share a
  strike. V4 trades the call and the put nearest the price instead (strikes a median 1.1% apart). Chosen from the data layout,
  no result seen. Median cost 3.2% of premium a side. V4b has names for only 29 of 46 cycles.
- **P3** has about 130 names a session (Theta roots that are also in the stock table), about 26 a side. It is near H02-H04 and
  O05 of batch 3, so 2021-2023 is not fully fresh for it.
- **Checks before scoring:** every program ran blind; with data cut at 2019-06-30 all eleven give identical positions before
  May 2019. The engine tables hold 2021-2023 rows that a development run loads and discards; no 2024 row exists in them.

### Round 1, four checks on P3a fixed before running (after its first score was seen)

P3a's first development score was strong, and its book uses price returns: a stock about to pay a dividend has cheap calls
against puts, lands in the short fifth, and its ex-date fall would be booked as a gain. Program `p3_diag.py` `3dd44d968b7ed40e`, 2017-2020.
**P3aT:** P3a on names with a dividend field, scored on total returns. **P3aL / P3aS:** its long fifth and its short fifth alone,
each hedged with SPY. **P3aD:** the signal delayed one more session. Four more tries. Borrow fees are still not charged.

### Round 1 development results (2017-2020), scored after commits `cab4a725` and `21b16cd4`

| Rule | % a month | t | p | At double cost | Good years | Verdict |
|---|---|---|---|---|---|---|
| D1a dividend month | -0.05 | -0.47 | 0.648 | -0.14 | 0/3 | Fails |
| D1b dividend run-up | -0.29 | -0.60 | 0.554 | -0.63 | 1/4 | Fails |
| T5a 10-year at month end | +0.16 | 1.66 | 0.103 | +0.15 | 3/4 | To the frozen run |
| T5b 30-year at month end | +0.24 | 1.02 | 0.308 | +0.23 | 2/4 | Passes the bar; not sent (same idea as T5a, lower t) |
| E2a earnings weeks | +0.07 | 0.12 | 0.905 | -0.25 | 2/3 | Fails |
| E2b earnings run-up | -0.10 | -0.12 | 0.926 | -0.42 | 1/3 | Fails |
| P3a call-put gap, weekly | +0.80 | 3.18 | 0.002 | +0.60 | 3/4 | **Struck out: dividend artifact** |
| P3b the same monthly | +0.54 | 2.50 | 0.015 | +0.43 | 3/4 | Struck out with P3a (same book) |
| P3c weekly change | +0.63 | 2.04 | 0.046 | +0.33 | 4/4 | Struck out with P3a (same book) |
| V4a straddles, cheap against realized | -0.11 | -1.19 | 0.242 | -0.30 | 1/4 | Fails |
| V4b straddles, cheap against long-dated | -0.07 | -0.64 | 0.560 | -0.17 | 1/4 | Fails |
| P3aT P3a on total returns | +0.39 | 1.58 | 0.122 | +0.19 | 3/4 | To the frozen run |
| P3aL its long fifth alone | +0.29 | 1.23 | 0.228 | +0.16 | 3/4 | Description of P3aT |
| P3aS its short fifth alone | +0.10 | 0.43 | 0.674 | +0.03 | 3/4 | Description of P3aT |
| P3aD signal one session later | +0.22 | 0.88 | 0.390 | +0.02 | 3/4 | Description of P3aT |

- **P3a was half artifact.** The engine's stock books use price returns. The gap is low when a dividend is near, so the short
  fifth held stocks about to go ex-dividend and booked their fall as a gain: 0.38% of capital a month in dividends the shorts
  never paid. On total returns the gain is +0.39%, not +0.80%. Most of what is left sits in the long fifth and fades within a day.
  The same flaw touches every earlier stock book that shorted on an option signal; none of those was a lead.
- **V4:** the cheap fifth did beat the dear fifth before costs (+12.2% against +8.4% of premium a cycle), but costs were 4.6% of
  premium a side.
- **Fifteen tries; two pass the bar to the frozen run.** Luck alone would pass about 2 of 15 worthless rules at this bar.
- **Rebuild (Sonnet), from raw files and the rule text:** T5a equal to 5e-7 on every day, same mean and t. P3aT correlation
  0.99999, +0.3925% against +0.3913%; the stored book takes beta at the trade close, the text said the signal close (+0.40%, t 1.61 as written).
- Borrow fees are not charged; the stock universe is the 655 names of `daily-closes`, of which about 130 have a gap each session.

### Round 1 frozen run: plan fixed before any 2021-2023 result is seen

Program `frozen1.py` `d61af0f97661f8c7`; `d1.py`, `p3.py`, `t5.py` and the engine unchanged, run with `HI=2023-12-31`. The gap table was
extended to 2021-2023 with `p3_extract.py` unchanged (extraction only).
- **Sent: P3aT and T5a,** one per idea. T5b, P3b and P3c are not sent, a choice made now, before any frozen result.
- **Statistic:** mean monthly gain over the benchmark after costs on the 36 months of 2021-2023; p one-sided from 200,000 sign
  flips. **Holm across two:** the smaller p must be 0.025 or less, then the other 0.05 or less. Also needed: positive at double
  cost and without the best 3 months. T5a's same-volatility constant is taken over 2017-2023, as the program does.
- **One run, reported whatever it shows.** 2021-2023 is fresh for T5a. P3aT is near H02-H04 and O05, so not fully fresh.
- **If one passes:** it is a candidate only; the further test would be one frozen run on 2016 and earlier or 2024-2025, which only the owner can open.

### Round 1 frozen result: both fail; nothing finalized

Run once after commit `e0c758a8`. 36 months, 2021-2023, one-sided p.

| Rule | % a month | t | p | At double cost | Without best 3 | By year | 2017-2020 |
|---|---|---|---|---|---|---|---|
| P3aT call-put gap, total returns | -1.48 | -3.63 | 0.9996 | -1.68 | -1.88 | -30.3, -18.3, -4.7 | +0.39 |
| T5a 10-year at month end | +0.33 | 1.69 | 0.0503 | +0.32 | +0.16 | +2.4, +10.3, -0.7 | +0.16 |

- **Verdict:** Holm needs the smaller p at 0.025 or less. T5a's 0.0503 misses, so both fail. Luck alone passes 0.05 of a round.
- **T5a made no money in 2021-2023.** Its gain is over a benchmark that fell: the 10-year lost 0.72% a month over cash, and the last
  five sessions of the month lost 0.15% a month over cash (t -0.98; 2017-2020: +0.25%, t 2.5). Description only, after the run.
- **P3aT reversed,** worst in 2021: the short fifth holds stocks whose puts are dear, which are the hard-to-borrow names that were
  squeezed that year. The loss is as large as a real effect would be, in the wrong direction; the idea is closed.
- **Round 1 totals:** 15 development tries, 2 frozen runs, 0 finalized. Evidence: `round1/` under the study folder.

## Round 2: rules fixed on 2026-12-19, before scoring

Ideas from an Opus scout (ten proposed, four taken, by its ranking); builders worked blind. Full rule text `round2/RULES.md`.
Programs (SHA-256, first 16): `w1.py` `a5397e3716deacb8`, `w1_extract.py` `cd9e2e20b83879b7`, `x1.py` `e5e152610f9d023d`, `x1_extract.py` `3fb178d13e85e7f0`, `c1.py` `78acd6063f9cb70b`, `c1_extract.py` `000fef264101d907`, `RULES.md` `2db87f6d9535c412`. Six tries.

| Rule | What is traded | Who pays |
|---|---|---|
| W1a | Before each weekend or holiday: sell a one-week SPY straddle, hedged with shares at entry, buy it back at the next close | holders of short-dated options, who pay decay for days the market is shut |
| W1b | The same on SPY, QQQ and IWM, a third each | the same |
| F1a | The same sale on SPY from the close before each scheduled Fed decision to that day's close (31 events) | hedgers who hold protection into the decision |
| X1a | Day before an ex-dividend date: buy shares, sell deep in-the-money calls that should be exercised; keep the dividend on the share not assigned. SPY and QQQ | call holders who fail to exercise |
| X1b | The same on single stocks (133 names) | the same |
| C1a | Monthly: sell SPY straddles, buy straddles on the 25 most traded stocks, equal vega, held to expiry | institutions buying index insurance; overwriters selling stock calls |

- **X1's share not assigned** = open interest on the ex-date / (open interest the day before + that day's volume). The builder
  confirmed on the data that open interest dated a day is the count at the previous day's end (the fall shows on the ex-date
  row in 28 of 28 ETF events). Median share: 0.4% for the ETFs, 4% for stocks; the calls' quotes are a median 1.6% and 4.3% of their value wide.
- **Units:** the stock table's closes carry later splits; Theta strikes do not. X1b and C1a convert with the store's own price
  (a change of units, not a fill). V4 of round 1 is unaffected: its option table is in the same units as the closes (6 of 15,926 differ).
- **Thin data:** Theta open interest is missing for about half of 2017-2018 rows, so X1b is thinner then. W1 drops one weekend
  (a session missing from the chain). C1a uses the nearest strike with quotes at most 30% wide, which on 2020-03-23 is far from the money for 5 names.
- **Sells options:** W1, F1 and C1 each sell options, like the closed selling tests, but hedged around a named effect.
- **Checks before scoring:** all ran blind; cut at 2019-06-30, trades before May 2019 are identical.

### Round 2 development results (2017-2020): none passes the bar; no frozen run

Scored once after commit `a61ee985`.

| Rule | % a month | t | p | At double cost | Good years | Verdict |
|---|---|---|---|---|---|---|
| W1a weekend straddle sale, SPY | -0.06 | -0.76 | 0.471 | -0.14 | 2/4 | Fails |
| W1b the same, three ETFs | -0.10 | -1.18 | 0.257 | -0.23 | 1/4 | Fails |
| F1a Fed-day straddle sale | +0.01 | 0.98 | 0.341 | +0.00 | 4/4 | Fails the bar (t under 1.0); too small to matter |
| X1a unexercised calls, SPY and QQQ | -0.02 | -3.69 | 0.000 | -0.03 | 0/4 | Fails |
| X1b unexercised calls, stocks | -3.27 | -11.73 | 0.000 | -6.62 | 0/4 | Fails |
| C1a index against 25 stocks | -0.15 | -0.76 | 0.491 | -0.23 | 1/4 | Fails |

- **W1:** no weekend effect even before costs: +0.2 basis points of capital a weekend on SPY against +0.01 on weekdays.
- **X1b: corrected 2026-12-19.** The first note here said the trade earned about 1% a month before option costs. That was a
  wrong sum. Per contract, before option costs, the gain is 0.8 basis points of the stock bought; after them -38. A mean 23% of
  calls were not assigned, but those are the calls with more time value left, so little dividend is captured. No selection
  looked at in development (cheap quotes, past non-assignment of the name, volume, days left) was positive after costs. Closed.
- **V4 looked at again in development:** buying every stock option pair made +7% of premium a cycle after costs, all of it from
  March 2020 (the median cycle lost 7.6%); cheap beat dear only where quotes are widest. Closed.
- **C1a:** lost 6.2% in 2020; flat to down otherwise.
- **Round 2 totals:** 6 tries, 0 sent to the frozen run. Running total for study 2: 21 tries, 2 frozen runs, 0 finalized.

## Round 3: rules fixed on 2026-12-19, before scoring

Three Opus scouts (intraday files; carry and costs avoided; ML and MIO) each judged that nothing in their lens is likely to
pass, and why: ETF option costs are small (about 1% of premium), but a 36-month frozen run needs a Sharpe ratio near 1.3 a
year and plain risk premia run 0.3 to 0.9. The two best were taken anyway. Full text `round3/RULES.md` `b33eae68120252c9`.
Programs: `m1.py` `4a0337b03044133b`, `m1_extract.py` `e31f745d38f0a991`, `i1.py` `ee9f97df138b118d`, `i1_extract.py` `05af8da2ccbc48ed`. Four tries.

| Rule | What is traded | Who pays |
|---|---|---|
| M1a | Monthly: a ridge forecast of each ETF's next-month volatility (SPY, QQQ, IWM) against the option-implied one decides to sell or buy 30-day straddles; whole contracts chosen by a mixed-integer program under three crash-loss limits, $100,000; hedged daily, held to expiry | buyers of index protection when it is dear |
| M1b | The same with logged inputs | the same |
| M1s | The same program told to always sell | the same; the closed selling idea in hedged form, as the comparison |
| I1a | Each session before an SPXW expiration: sell the at-the-money S&P straddle, no hedge, cash-settled next day, no exit cost | buyers of one-day index protection |

- **M1a's forecast is poor as written:** raw inputs blow up in March 2020. Out of sample its correlation with realized
  volatility is 0.44 against 0.72 for implied volatility alone. **M1b was added before any scoring** for that reason
  (correlation 0.64). Neither beats implied volatility as a forecast, so the forecast is not expected to add much.
- **I1a data:** SPXW quotes in the store are unreliable from August 2020 (asks zero on 28% to 73% of rows) and all zero in
  2021, as batch 1 found. Entries from 2020-08-01 to 2021-12-31 are excluded, decided before scoring. A frozen run would
  therefore have 24 months (2022-2023) only. 569 trades in development.
- **Checks before scoring:** both ran blind; cut at 2019-06-30, trades before May 2019 are identical.

### Round 3 development results (2017-2020): none passes the bar; no frozen run

Scored once after commit `1de154db`.

| Rule | % a month | t | p | At double cost | Good years | Verdict |
|---|---|---|---|---|---|---|
| M1a forecast decides, whole contracts by MIO | +0.12 | 0.54 | 0.823 | +0.09 | 1/3 | Fails (all of it from 2020) |
| M1b the same, logged inputs | -0.25 | -1.87 | 0.059 | -0.28 | 0/3 | Fails |
| M1s always sell, same limits | -0.03 | -0.17 | 0.902 | -0.06 | 1/3 | Fails |
| I1a one-day S&P straddle sale | -0.18 | -1.03 | 0.324 | -0.30 | 2/4 | Fails |

- **I1a:** the premium collected was 0.98 of the move paid out. There was no one-day premium to sell in 2017-2020.
- **M1:** the better forecast (M1b) did worse than the worse one, and neither beat always selling by a margin that means anything.
  The optimizer did its job (whole contracts, crash-loss limit binding in most months); the forecast gave it nothing to size.
- **Round 3 totals:** 4 tries, 0 sent to the frozen run. Study 2 so far: 25 tries, 2 frozen runs, 0 finalized.

## Round 4: rules fixed on 2026-12-19, before scoring

**Not a new idea: a pattern in the earlier 620.** Four related stock rules lost in nearly every year of 2017-2023 (S25 falling
volatility 0/7, C17 calm week 1/7, H06 cheap options against realized 0/7, O04 against open-interest growth 0/7) and S09
(volume surge) gained. Reversed, all say the same thing: stocks whose volatility, option pricing or trading has just risen
against their own recent past did better. Named payer: investors slow to notice a stock that has become active (the
high-volume return premium of the literature). **The components were picked from full 2017-2023 results, so no part of
2017-2023 is fresh for this rule; a pass here can only nominate it for a test on other years.**

Program `round4/k1.py` `a8f7ab5f03cdd10d` (written by the lead; it holds the full rule text). Total returns, so dividends are
charged to shorts. Top 300 names with a dividend field; long the top fifth, short the bottom fifth, beta hedged, 5 basis points a side.

| Rule | Signal | Traded |
|---|---|---|
| K1 | mean of three standardized measures: 22-day against 66-day volatility; 5-day against 63-day volatility; 5-day against 60-day trading value | monthly |
| K2 | the same | weekly |
| K3 | those three plus implied against 66-day realized volatility and 21-day growth of open interest | monthly, about 50 names |
| K1L | K1's long fifth alone, hedged | monthly |

- **Order of work:** development score on 2017-2020; if it passes the bar, an independent rebuild, then one run on 2021-2023
  reported as not fresh. Checks before scoring: blind runs; cut at 2019-06-30, positions before May 2019 identical.

### Round 4 development results (2017-2020), scored after commit `1383cd33`

| Rule | % a month | t | p | At double cost | Good years | Verdict |
|---|---|---|---|---|---|---|
| K1 three price and volume measures, monthly | +0.13 | 0.48 | 0.635 | +0.03 | 3/4 | Fails |
| K2 the same weekly | -0.05 | -0.24 | 0.810 | -0.31 | 2/4 | Fails |
| K3 five measures, monthly | +0.36 | 1.32 | 0.195 | +0.27 | 4/4 | Passes the bar; to the 2021-2023 run |
| K1L K1's long fifth | +0.18 | 1.01 | 0.329 | +0.13 | 3/4 | Passes the bar; not sent (K1 itself fails) |

- **Much weaker than the earlier losses suggested.** Picked with hindsight and still only t 1.3: with dividends charged and
  the universe cut to names with a dividend field, most of the old pattern is gone.

### Round 4 run on 2021-2023: plan fixed before any result is seen

`k1.py` unchanged (`a8f7ab5f03cdd10d`), `HI=2023-12-31`, after the independent rebuild of K3 on 2017-2020. **Sent: K3 only.**
Mean monthly gain after costs on the 36 months of 2021-2023, one-sided p from 200,000 sign flips; pass at 0.05 or less with a gain
at double cost and without the best 3 months. **Not fresh:** K3's components were chosen knowing their 2017-2023 results, so a
pass would only nominate K3 for one frozen test on years never seen (2024-2025, or stocks before 2017 if such data is added),
which is the owner's decision. Scored by `frozen4.py` `617002c465f9b914`.

### Round 4 run on 2021-2023 (run once, 2026-12-19): K3 passes every numeric bar, on years that were not fresh

| Rule | % a month | t | One-sided p | At double cost | Without best 3 months | By year (%) | Verdict |
|---|---|---|---|---|---|---|---|
| K3 | +1.13 | 2.22 | 0.013 | +1.03 | +0.51 | +13.5, +20.1, +7.1 | Passes (one rule sent, so the limit is 0.05) |

- **Independent rebuild (Sonnet, own code from the rule text and raw tables):** daily results match on 2017-2020 (correlation
  0.99999997, +0.360% a month both ways) and on 2021-2023 (0.99999995, +1.129% both ways, largest daily gap 0.002%). Same
  names on all rebalance dates. The lead recomputed both comparisons from the daily rows.
- **How fragile:** January 2021 alone gave +12.5% (a 1.7% holding in GameStop). Without that month +0.80% a month, t 1.99.
  The median month is +0.96%; 23 of 36 months gained. Ten names carry 71% of the gain before costs. In 2022 the gain came
  from the short side (+19.4%) and the hedge; the long side lost 5.6%.
- **Data:** all 11 held one-day moves beyond 40% in 2021-2023 are real moves on the surrounding closes, not split errors.
  Names that later stopped trading are in the table (84 of 669). The universe needs a dividend field over the whole run,
  which is a mild look ahead (537 of 669 names).
- **Why this is not proof.** The five measures were chosen because their single rules lost or gained in nearly every year
  of 2017-2023 among 620 tried. The 2021-2023 years are therefore part of how K3 was picked. Development alone gave t 1.3.
  Luck count for study 2: three rules sent to a run on 2021-2023, 0.15 passes expected by luck, one found; that count
  understates luck for K3 because of the hindsight selection.
- **Who pays (written reason):** investors and market makers who are slow to price a stock that has just become active.
  Rising volatility, dearer options, growing open interest and heavier trading mark stocks that new buyers are noticing;
  the literature calls it the high-volume return premium. A rival reading is plain risk: the long side holds the wildest
  names (GameStop, AMC), and the hedge removes market risk only.
- **Not done:** no ML and no MIO in K3; it is a simple sorted book. Borrow fees on shorts are not charged (data absent).

### Plan for the one further frozen test of K3 (fixed now; needs the owner's yes to open the years)

- **Rule:** `round4/k1.py` `a8f7ab5f03cdd10d`, variant K3, unchanged, with one repair fixed now: the dividend field is
  required up to each rebalance date only (no whole-run filter).
- **Years:** 2024-01 to the last full month on disk, never looked at by any study here. Inputs must first be built for those
  years by the same feature programs and pass the usual data checks before any score.
- **Pass:** mean monthly gain after costs above zero with one-sided p at 0.05 or less (200,000 sign flips), positive at
  double cost and without the best 3 months, and positive with any single name removed from the whole run.
- **One run.** A fail closes K3. A pass makes it a candidate for a small paper book, still not proof.

**Study 2 totals at this stop:** 4 rounds, 29 tries, 3 rules run on 2021-2023, 1 pass (K3, not fresh).

## Round 5: ML and MIO on K3, rules fixed on 2026-12-20 before scoring (the owner's instruction that day)

Full text `round5/RULES.md` `7872c1083f085984`. Programs (two Opus builders, blind; `k6.py` by the lead): `k4.py`
`1c700260de3c2159`, `k5.py` `cefb500f9c676a84`, `k6.py` `175c9e8797c877a0`. Universe, measures, total returns and costs are
K3's, imported unchanged. Five tries. **Nothing built on K3 is fresh on 2021-2023.**

| Rule | What changes against K3 |
|---|---|
| K4a | Ridge regression weights the five measures: fitted each month end on past 21-session hedged returns only, first fit after 12 months (first position June 2018) |
| K4b | Boosted trees (LightGBM, 200 trees of depth 3, never tuned) on the same rows |
| K5a | Book by mixed-integer program: up to 40 names a side, each 0.5% to 2% with a lower cap for volatile names, beta within 0.01, at most half the book traded a month |
| K5b | Comparison without an optimizer: K3's fifths weighted by 1/volatility |
| K6 | The K5a program on the K4a signal |

- **Checks before scoring:** blind runs; cut at 2019-06-30, positions before May 2019 identical for all five (K5a needed its
  inputs rounded to 10 digits to make the solver repeatable). All 42 programs solved to within 0.1% in under 2 seconds.
- **Seen before scoring (forecast checks, allowed):** the ridge's rank correlation with next-month hedged returns out of
  sample is 0.03, 0.00, 0.06 by year (2018-2020); the trees' 0.00, 0.00, 0.01; K3's plain average -0.01, 0.03, 0.03. Small.
- **Comparison rule:** K4 and K6 start in June 2018, so K3 is reported on the same months beside them.

### Round 5 development results (2017-2020), scored after commit `0d269711`

| Rule | % a month | t | At double cost | Good years | Months | Verdict |
|---|---|---|---|---|---|---|
| K4a ridge weighting | +0.56 | 1.64 | +0.47 | 2/3 | 31 | Passes the bar; 2020 gave +18.9% of it, 2018 -2.0%, 2019 +0.3% |
| K4b boosted trees | +0.10 | 0.49 | -0.00 | 1/3 | 31 | Fails |
| K5a mixed-integer book | +0.08 | 0.57 | +0.04 | 2/4 | 43 | Fails |
| K5b inverse-volatility fifths | +0.36 | 1.36 | +0.26 | 3/4 | 43 | Passes the bar; the same as K3 (+0.36, t 1.32) |
| K6 mixed-integer book on the ridge signal | -0.15 | -0.73 | -0.20 | 0/3 | 31 | Fails |

- **Same months (June 2018 on):** K3 +0.33 (t 0.97), K5b +0.35, K5a +0.18, K4a +0.56. The ridge is ahead of K3 only through 2020.
- **The mixed-integer book hurt.** Its turnover limit bound every month, so it held stale names (122 name-months on K3's
  opposite side) and cut the gain to a quarter. Costs fell (turnover 6.9 a year against 19) but K3's costs were already small.
- **Round 5 totals:** 5 tries; K4a and K5b go to one run on 2021-2023 after an independent rebuild. Study 2: 34 tries.

### Round 5 run on 2021-2023: plan fixed before any result is seen

`k4.py`, `k5.py` unchanged, `HI=2023-12-31`, scored by `round5/frozen5.py` `a2724832679d5031`. **Sent: K4a, K5b.** Same pass rule as round 4, Holm
across the two. Also reported: each rule's gain over K3 on the same months, since only that says the ML or the weighting adds
anything. **Not fresh**, as for K3; a pass only adds the rule to K3's further frozen test.

### Round 5 run on 2021-2023 (run once, 2026-12-20; not fresh for either rule)

| Rule | % a month | t | One-sided p | Holm limit | At double cost | Without best 3 | By year (%) | Over K3, same months | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| K4a ridge weighting | +0.30 | 0.70 | 0.246 | 0.05 | +0.21 | -0.13 | +0.2, +5.0, +5.7 | -0.83 (t -1.66) | Fails |
| K5b inverse-volatility fifths | +0.75 | 2.28 | 0.014 | 0.025 | +0.65 | +0.40 | +5.7, +14.4, +6.8 | -0.38 (t -1.49) | Passes |

- **Independent rebuild (Sonnet, own code) on 2017-2020:** both rules match the stored daily rows exactly (largest gap
  1e-17) with the same names and weights on every rebalance date, once beta follows the engine's convention; with the
  reviewer's first reading of beta the gap is 0.007% a day at most and the means agree (+0.558 and +0.357). The lead recomputed both.
  Two engine quirks found, neither a look ahead: beta's four rolling means each use their own valid days, and SPY's
  first-session return is 0 instead of missing.
- **Rebuild on 2021-2023: not done.** The reviewer's run on those years was stopped by the permission check (its first brief
  capped dates at 2020). K5b's 2021-2023 figures above are therefore from the lead's program only until the owner allows that run.
- **Reading:** no ML or MIO version of K3 holds up. The ridge's development edge was 2020 alone. K5b is K3 with less
  weight in the wildest names: steadier (median month +0.67%), without the GameStop month, and behind K3 by 0.38% a month.
  K5b is added to K3's planned further frozen test as a second variant (Holm across the two).
- **Study 2 totals:** 5 rounds, 34 tries, 5 rules run on 2021-2023 (0.25 passes expected by luck), 2 passes: K3 and K5b,
  which are one idea and not fresh.

### Round 5 rebuild on 2021-2023: matches (2026-12-20, after the owner's yes to the read)

- The reviewer's own run was stopped twice by the permission check, so the lead ran the reviewer's independent script
  (`round5/rebuild/code/r5_rebuild_long.py`: the reviewer's file plus one guard for a month end where no name has all five
  measures) to 2023-12-31. The reviewer did not see 2021-2023.
- **K5b:** daily rows identical to the stored run (largest gap 1e-17 over 753 sessions): +0.749% a month, t 2.28; without
  January 2021 +0.63%, t 2.01; by year +5.7, +14.4, +6.8.
- **K4a:** identical too: +0.302% a month, t 0.70. Its fail stands.

# Study 3 (session `statarb-study-3`, lead Claude Fable 5.2, from 2026-12-20)

The owner asked for a third self-running study: about 100 statistical-arbitrage ideas (relative-value books), with
mixed-integer optimization and graph methods as modeling tools, a simpler method welcome if it wins. It runs beside study 2.
Evidence: `/home/russell/data/dskit/runs/statarb-study-3/v20261220`.

- **Split against luck:** developed on 2017-2020. A rule is sent on only if its gain is above 0 at double cost with t of 1.0
  or more on the development months. Each rule sent is run once, unchanged, on 2021-2023: one-sided p by sign flips on
  months, Holm across all sent in the round, positive at double cost and without its best 3 months.
- **2021-2023 is not fresh:** the 620 earlier rules and study 2 saw those years. A pass is a candidate that needs an
  independent rebuild, a written payer and a planned further frozen test on years never seen.
- **Builders work blind** (Opus; positions and counts only). The lead scores, after the commit that fixes the rules.
- **Not repeated:** M01-M03, M07, M10, S21, S23, the E series, R01, R02, R10, X07, X08, C1a, P3, V4 and the K series.
- **Data limits found:** only SPY, QQQ and IWM are held as funds (IWM without dividends), there is no sector file and no
  share-class pair, so sector-fund and fund-against-fund ideas beyond QQQ and SPY cannot be tested here.
- Engine: study 2's, copied unchanged (`eng.py` `74ab06eed751b19e`, `common.py` `b4f639b53976ef37`, `book.py`
  `b3499ef274daae33`, `d1_study2.py` `b330e0dc2737d6c2`). Stock books use total returns under a causal dividend rule (a name
  is usable only if its dividend field is non-null on every row of the trailing 252 sessions), hedged with SPY by beta.
  Costs: stocks 5 bp a side, funds 0.5 bp. Borrow fees are not charged.

## Round 1: rules fixed on 2026-12-20, before scoring

Programs (SHA-256, first 16): `pairs.py` `cd8eec60b0282253`, `baskets.py` `0eb832e3cf1af16d`, `gmom.py` `6b6520fcff9fb69d`,
`gother.py` `1656cd9832ad0e8d`, `events.py` `b66d1e3220251b9b`, `etf.py` `f475f5972fc9e7b3`. Full rule text: `round1/RULES.md`
`f238cf8fd7109ca7`; each builder's stated readings of it are in the workflow result kept beside it. Twenty-four tries.

| Rule | What is traded | Who pays |
|---|---|---|
| Q01 | Matched pairs with a mean-reverting spread (residual correlation 0.5 or more, ADF t of -3.4 or less, half-life 3 to 30 sessions), entered beyond 2 sd only when option volatility and volume are both quiet | sellers of one leg who need cash, not news |
| Q02 | The same with the volume filter only | the same |
| Q03 | The same with no filter (the baseline) | the same |
| Q04 | Daily mixed-integer book of the open spreads: at most 30 pairs, gross 100%, turnover 20% a day, cost in the objective | the same |
| Q05 | Pairs linked both by residual returns and by option-volatility changes net of VIX | the same; the link is confirmed by option traders |
| Q06 | Slow pairs cointegrated in two separate years, monthly, entered beyond 1.25 sd | slow rebalancers |
| Q07 | Each stock against its best five-stock copy (mixed-integer least absolute deviations), entered beyond 2 sd | sellers of one name against close substitutes |
| Q08 | Sparse mean-reverting four-stock baskets (Box-Tiao) inside graph communities | the same, inside a group |
| Q09 | A 20-stock mixed-integer copy of QQQ against QQQ, trading the 10-session tracking gap | fund flows pushing the index against its members |
| Q10 | Monthly: long stocks whose graph neighbours rose last month, short the reverse; partial-correlation graph (graphical lasso) | investors slow to read news of linked firms |
| Q11 | 12-1 momentum of the return left after hedging with graph neighbours | slow reaction to firm-specific news |
| Q12 | One-month momentum of graph communities | slow reaction to group news |
| Q13 | Mixed-integer 30 long, 30 short book on the Q10 signal: community neutral, no linked names on opposite sides | the same as Q10 |
| Q14 | Long peripheral stocks, short central ones (spanning-tree degree and eigenvector centrality) | holders crowded into central names |
| Q15 | 12-month momentum of principal components 2 to 10 | slow factor rotation |
| Q16 | Stocks whose volume neighbours drew unusual volume, on a co-volume graph | attention spilling to linked names late |
| Q17 | Short stocks whose option-volatility neighbours had a volatility shock they did not share | option traders pricing shared risk first |
| Q18 | Ridge on 11 graph-smoothed inputs (two-hop smoothing, no trained network) | none stated: a modeling test |
| Q19 | After a large report-day move, trade graph neighbours that have not yet reported, for 10 sessions | investors slow to carry earnings news across linked firms |
| Q20 | Monthly drift after report days read from option prices | slow reaction to earnings |
| Q21 | QQQ against SPY in shares, by which index has the dearer options against its realized volatility | option sellers demanding more for one index |
| Q22 | QQQ against SPY in shares, by relative put skew | buyers of crash protection |
| Q23 | Weekly residual reversal, only when an implied-correlation proxy is above its yearly median | liquidity takers when index risk dominates |
| Q24 | Equal-weight member basket against SPY after a wide gap between the index and the median stock | flows into the largest names |

- **Checks before scoring:** every program ran blind. With data cut at 2019-06-30 all 24 give identical positions before
  May 2019 (the lead's own comparison of the stored positions; Q18 holds nothing before June 2019, so its check is empty).
  No held position has a missing total return or beta. Program hashes recomputed by the lead.
- **Graph gaps:** the graphical lasso did not converge at 9 of 33 month ends, 5 of them in June to November 2020. Q10 to
  Q13, Q18 and Q19 are flat in the following months, so they have about 24 traded months (Q18 about 17).
- **Thin books:** the pair screens keep 3 to 12 pairs a month before 2020 and 23 to 31 after March 2020, never the 40 or 50
  allowed; Q06 holds nothing in 8 of 24 months; Q24 trades in 13 months. Q09's solver stops at its node limit with gaps of
  48% to 79%, so its copies are feasible, not proven best.
- **One reading differs between programs:** Q07 and Q08 require option data on the formation day (207 to 263 names), Q01
  to Q04 do not (about 250). Left as built; no result was seen when this was found.
- **Luck:** with 24 tries at the development bar, a few pass by chance alone; the frozen run and Holm are the guard.

### Round 1 development results (2017-2020), scored after commit `d47f4426`

Percent of capital a month over cash, after costs. The lead recomputed every row from the stored daily rows with its own
arithmetic; all 24 agree with the engine to the last digit shown. Months run from each rule's first position.

| Rule | % a month | t | At double cost | Without best 3 | Months | Verdict |
|---|---|---|---|---|---|---|
| Q01 quiet pairs, both filters | +0.00 | 0.00 | -0.01 | -0.02 | 32 | Fails |
| Q02 quiet pairs, volume filter | -0.00 | -0.07 | -0.02 | -0.03 | 32 | Fails |
| Q03 pairs baseline | +0.02 | 0.59 | -0.00 | -0.01 | 32 | Fails |
| Q04 mixed-integer pair book | +0.00 | 0.01 | -0.05 | -0.09 | 32 | Fails |
| Q05 option-linked pairs | -0.01 | -0.52 | -0.02 | -0.03 | 32 | Fails |
| Q06 slow stable pairs | +0.04 | 1.82 | +0.04 | +0.01 | 23 | Passes the bar; tiny: at most 12.5% of capital is ever held |
| Q07 five-stock copies | -0.13 | -1.71 | -0.25 | -0.21 | 32 | Fails |
| Q08 sparse baskets | -0.02 | -0.63 | -0.05 | -0.04 | 32 | Fails |
| Q09 QQQ copy against QQQ | -0.00 | -0.06 | -0.07 | -0.05 | 34 | Fails |
| Q10 neighbours' momentum | +0.06 | 0.17 | -0.02 | -0.38 | 32 | Fails |
| Q11 neighbour-hedged momentum | -0.00 | -0.02 | -0.08 | -0.19 | 32 | Fails |
| Q12 community momentum | +0.11 | 0.22 | +0.03 | -0.55 | 32 | Fails |
| Q13 mixed-integer neutral book | -0.15 | -0.51 | -0.23 | -0.48 | 32 | Fails |
| Q14 periphery against hubs | +0.21 | 0.86 | +0.17 | -0.13 | 32 | Fails; 2020 alone (+8.7%) |
| Q15 component momentum | +0.19 | 0.64 | +0.12 | -0.09 | 35 | Fails; 2020 alone (+7.4%) |
| Q16 volume spillover | -0.16 | -0.89 | -0.26 | -0.32 | 34 | Fails |
| Q17 volatility-shock spillover | +0.10 | 0.29 | -0.01 | -0.16 | 35 | Fails |
| Q18 graph-smoothed ridge | +0.40 | 0.75 | +0.33 | -0.33 | 19 | Fails; 2020 alone (+9.2%) |
| Q19 earnings news to neighbours | -0.19 | -1.63 | -0.25 | -0.32 | 32 | Fails |
| Q20 drift after report days | -0.66 | -2.90 | -0.76 | -0.85 | 36 | Fails; the sign is reversed (2020 -17.6%) |
| Q21 relative option premium | -0.15 | -0.84 | -0.15 | -0.31 | 37 | Fails |
| Q22 relative skew | +0.12 | 0.58 | +0.11 | -0.11 | 33 | Fails |
| Q23 gated weekly reversal | +0.27 | 0.66 | +0.08 | -0.33 | 38 | Fails; 2020 alone (+20.1%) |
| Q24 members against SPY | -0.11 | -1.01 | -0.13 | -0.21 | 36 | Fails |

- **One of 24 passes the bar: Q06.** Its book is very small (2 to 10 names, 1.25% a leg), so +0.04% a month of capital is
  about +0.9% a month on the money actually held; by year +0.6% and +0.3% of capital. It goes to an independent rebuild.
- **Pairs and baskets earn nothing after costs.** The five ordinary pair books sit within 0.02% of zero; the mixed-integer
  book and the "no news" filters add nothing; five-stock copies lose.
- **Graph signals are 2020 only.** Every graph rule with a positive mean owes it to 2020 and is negative without its best
  three months. The mixed-integer neutral book is worse than the plain fifths it was built on.
- **Q20's reversed sign** (stocks that jumped on a report fall back) is a new idea, not a pass; it may be tried once as its
  own rule in a later round.

### Round 1 run on 2021-2023: plan fixed before any result is seen

- **Independent rebuild of Q06 (Sonnet, own code, 2017-2020):** matches the builder exactly, 1,007 daily rows and 1,708
  position rows with a largest gap of 0. It followed the builder's stated readings of the rule, so it checks the program,
  not those readings. The lead ran the comparison.
- **Sent: Q06 only.** `pairs.py` unchanged, `HI=2023-12-31`, a fresh cache, scored once by `round1/lead/frozen1.py`
  `45bd385937a1aa4d` on January 2021 to December 2023 (36 months, flat months count as zero).
- **Pass rule:** one-sided p of 0.05 or less by sign flips on months (one rule sent, so Holm's limit is 0.05), positive at
  double cost and without its best 3 months. No other round 1 rule is run on those years.
- **Not fresh:** 2021-2023 was seen by the 620 earlier rules and study 2 (M01 traded closest pairs there). **Luck:** one
  rule sent gives 0.05 passes by chance.
- **Known before the run:** even a pass is too small to matter as it stands (at most 12.5% of capital held); it would
  be a lead for round 2's larger slow-pair books, not a product.

### Round 1 run on 2021-2023 (run once, 2026-12-20, after commit `4c36e854`): Q06 fails; nothing passes round 1

| Rule | % a month | t | One-sided p | Holm limit | At double cost | Without best 3 | By year (%) | Verdict |
|---|---|---|---|---|---|---|---|---|
| Q06 slow stable pairs | +0.02 | 0.94 | 0.179 | 0.05 | +0.01 | -0.01 | +0.1, +0.5, +0.0 | Fails |

- The run reproduced the stored 2017-2020 daily rows exactly before scoring the new years; 24 of 36 months held a position.
- **Reading:** slow pairs kept a positive sign in every year but the gain is too small and too thin to tell from luck.
- **Round 1 totals:** 24 tries, 1 run on 2021-2023 (0.05 passes expected by luck), 0 passes. Study 3 so far: 24 tries.

# Study 2, round 6 (the last): rules fixed on 2026-12-20, before scoring

Three Opus scouts (scheduled events; allocation across a few ETFs; what follows from K3's mechanism) again expected nothing
to pass. On every volatility target they measured, option-implied volatility beat the fitted models. The allocation ideas
were not built (3% at best; no bond, credit or gold ETF prices on disk). Full text `round6/RULES.md` `5fa40f77909c32ef`.
Programs (two Opus builders, blind): `ev1_extract.py` `7ef64c802be5cdb3`, `ev1.py` `f6f87b0bb045b127`, `p1.py` `3994f63612a4fe12`. Four tries.

| Rule | What is traded | Who pays | Fresh on 2021-2023 |
|---|---|---|---|
| EV1p | Sell the at-the-money straddle of a stock just before its earnings report, held to expiry, no hedge. Report dates are found from the option term structure (no download): 213 names, about 340 trades a year | buyers of short-dated stock options before a report | Yes |
| EV1m | The same with a logistic classifier timing the report and a mixed-integer program choosing whole contracts under two crash-loss limits ($1,000,000) | the same | Yes |
| P1a | Among the fifth of stocks with the largest volume surge: long the half a ridge model says will keep its volume, short the other half, hedged | investors slow to price lasting new attention | No (K3's payer) |
| P1p | The same book sorted on the surge alone | the same | No |

- **Choices fixed before scoring:** EV1 sells at the close after the signal (the study's shared rule), at that day's quotes.
- **Seen before scoring (allowed checks):** the hard earnings flag is right 71% to 85% of the time but catches only a third
  of reports (15% in 2020); the classifier's AUC is 0.81 to 0.91. EV1 costs a median 3.4% of premium a side (EV1m 5.1%).
- **Data gap found:** stock features are missing for about a third of names on 2019-08-27 to 08-30, so K3, its variants and
  P1 hold nothing in September 2019 (nothing was filled). Report-day detection finds too many reports in 2020.
- **Checks before scoring:** blind runs; cut at 2019-06-30, trades and positions before May 2019 identical for all four.

### Study 2, round 6 development results (2017-2020): all four fail; no run on 2021-2023

| Rule | % a month | t | At double cost | Good years | Verdict |
|---|---|---|---|---|---|
| EV1p sell straddles before earnings | -0.20 | -2.76 | -0.35 | 0/4 | Fails |
| EV1m the same with classifier and mixed-integer sizing | -0.20 | -0.94 | -0.61 | 1/3 | Fails |
| P1a lasting attention, ridge on volume | -0.30 | -1.05 | -0.41 | 1/3 | Fails |
| P1p the same sorted on the surge alone | +0.01 | 0.03 | -0.10 | 1/3 | Fails |

- **Order of events (a slip of mine):** the rules commit was made at 13:54:08 and the scores ran at 13:54:50, but the push
  of that commit had failed on a merge conflict with study 3's appended section and the scores ran before I saw it. The
  commit, the hashes and the programs are unchanged; it reached main after the scores.
- **EV1:** selling earnings straddles lost in every year: buyers of options before a report were not overpaying after costs.
- **P1:** the model forecasts which surges keep their volume (it does that well) but the stocks it picks did worse, so
  lasting attention is not what pays in K3. That leans toward the rival reading of K3: a premium for holding the wildest names.

## Study 2: close after six rounds (2026-12-20)

- **Counted:** 38 tries in 6 rounds; 5 rules run on 2021-2023 (0.25 passes expected by luck); 2 passes, K3 and K5b, one
  idea, picked with hindsight from the earlier 620 and so not fresh. Nothing is finalized under the study's own rule.
- **ML and MIO:** every version tried lost to its plain comparison or to nothing: ridge and trees on K3's measures, two
  mixed-integer stock books, a volatility forecast with mixed-integer option sizing, an earnings classifier with
  mixed-integer sizing, a volume-persistence ridge. Option-implied volatility beat each fitted volatility forecast.
- **What would be needed:** years never seen (2024 on, the owner's decision) for the one committed test of K3 and K5b;
  or new data (borrow fees, earnings dates, sector maps, bond and credit ETF prices); or a different question.

## Study 3 round 2: rules fixed on 2026-12-20, before scoring

Programs (SHA-256, first 16): `spairs.py` `e5ca43fd5fa71d33`, `sbask.py` `e7f4bf14988384f7`, `leadlag.py` `573dfe22804a64e9`,
`fundopt.py` `64638993b0c4a70b`, `mio2.py` `66ad2e905c3b5d55`. Full rule text: `round2/RULES.md` `b8c45201f45c29a1`; the
builders' stated readings are in `round2/builders_result.json`. Twenty-six tries. Stock books: total returns, SPY beta
hedge, 5 bp a side. Fund options: about 1% of premium a side, delta hedged daily.

| Rule | What is traded | Who pays |
|---|---|---|
| Y01 | Q06 widened: pairs cointegrated in two separate years at a looser test (t of -2.0), every passing pair, book scaled to full capital, monthly | slow rebalancers leaving month-long gaps |
| Y02 | Y01 held three months in three overlapping thirds | the same |
| Y03 | One-year pairs: looser test, hedge ratio stable across the two half years, 12 or more crossings, every pair | the same |
| Y04 | Mixed-integer pair book on Y03's candidates: up to 40 spreads, each name in at most two and on one side only | the same |
| Y05 | Pairs only along the spanning tree of the correlation graph, cointegration filtered | the same |
| Y06 | Distance pairs (Gatev) decided at month ends, 20-pair groups held six months | the same |
| Y07 | Pairs with a stable correlation in four quarters: fade last month's gap, no cointegration test | sellers of one leg |
| Y08 | Stock against its ten nearest neighbours: cointegrated level gap, held three months | slow correction against substitutes |
| Y09 | Stock against SPY plus its closest peer, three-asset spread, monthly | the same |
| Y10 | Residual s-score after ten principal components, monthly, with a reversion-speed filter | liquidity takers |
| Y11 | Level gap to the ten-neighbour basket, monthly fifths, about 80 names | the same |
| Y12 | Q20 reversed: fade stocks that jumped on a report day read from options | over-reaction to reports; sign chosen after Q20's result, so only 2021-2023 tests it |
| Y13 | Matched twins: short the one whose put wing got dearer than its price move explains | put buyers who know something first |
| Y14 | Long stocks whose overnight gains were most often sold in the day (published sign) | overnight noise buyers against daytime arbitrage |
| Y15 | After a leader's high-volume shock, fade neighbours that moved with it on no volume of their own | sympathy traders |
| Y16 | Weekly: followers trade on their lag-chosen leaders' last-week move | slow readers of linked news |
| Y17 | Weekly: heavily traded neighbours lead lightly traded ones | the same |
| Y18 | Weekly: short stocks whose neighbours' put skew rose while their own did not | option traders pricing shared risk first |
| Y19 | Weekly: followers trade on neighbours' overnight gaps | the same |
| Y20 | Sell the fund straddle (SPY, QQQ, IWM) with the richest premium against its norm, buy the poorest, vega matched | buyers of protection on one index |
| Y21 | Every month sell the SPY straddle, buy QQQ and IWM straddles, vega matched | S&P hedgers |
| Y22 | Sell the dearest put skew among the three funds, buy the cheapest, in options | crash-protection buyers |
| Y23 | Every month sell the SPY 25-delta put, buy QQQ and IWM puts, vega matched | S&P hedgers |
| Y24 | Fade last month's residual move only where option volatility did not move | liquidity takers, not news |
| Y25 | Mixed-integer book (cost in the objective, beta and group limits) on within-group 6-month momentum; plain fifths scored beside it as a reference | slow reaction; the signal (E03) was seen on 2017-2023 |
| Y26 | The same mixed-integer book on weekly residual reversal; plain weekly fifths as a reference | liquidity takers |

- **Checks before scoring:** every program ran blind; with data cut at 2019-06-30 all 26 (and both references) give the
  same positions before May 2019 (largest gap 1e-16; Y01 and Y02 start in May 2019, checked to June by the builder). No
  held position has a missing total return or beta. All mixed-integer solves ended optimal.
- **Books are fuller than round 1** (Y03 to Y07 hold 23 to 64 names on average) but still flat in some months: Y01 holds
  a position in 11 months, Y03 in 22 of 35.
- **Weekly books trade a lot:** Y16 to Y19 turn over 50 to 85 times capital a year, about 0.3% to 0.4% a month in costs.
- **Y14's sign** was set by the lead from the published paper, against the scout's reading, before any result.

### Study 3 round 2 development results (2017-2020), scored after commit `1f1a8a67`

Percent of capital a month over cash, after costs. The lead recomputed every row from the stored daily rows; all agree
with the engine.

| Rule | % a month | t | At double cost | Without best 3 | Months | Verdict |
|---|---|---|---|---|---|---|
| Y01 two-year pairs, widened | +0.17 | 0.65 | +0.12 | -0.18 | 20 | Fails |
| Y02 the same held three months | +0.14 | 0.76 | +0.11 | -0.11 | 20 | Fails |
| Y03 one-year stable pairs | +0.09 | 0.51 | +0.03 | -0.10 | 34 | Fails |
| Y04 mixed-integer pair book | +0.00 | 0.02 | -0.07 | -0.17 | 34 | Fails; worse than Y03, its plain twin |
| Y05 spanning-tree pairs | +0.24 | 1.96 | +0.17 | +0.11 | 34 | Passes the bar; by year +0.0, +1.8, +6.2 |
| Y06 distance pairs, six months | +0.13 | 0.80 | +0.08 | -0.09 | 34 | Fails |
| Y07 stable-correlation pairs | +0.18 | 0.93 | +0.11 | -0.08 | 32 | Fails |
| Y08 neighbour basket, three months | -0.02 | -0.21 | -0.07 | -0.12 | 35 | Fails |
| Y09 SPY plus closest peer | -0.03 | -0.13 | -0.12 | -0.18 | 35 | Fails |
| Y10 monthly s-score | +0.03 | 0.14 | -0.08 | -0.23 | 35 | Fails |
| Y11 basket level gap, fifths | -0.25 | -0.94 | -0.33 | -0.59 | 35 | Fails |
| Y12 report-jump reversal | +0.46 | 2.05 | +0.36 | +0.19 | 36 | Passes the bar, as known in advance (Q20 reversed); 2020 gave +14.6% |
| Y13 twin put-skew gap | -0.02 | -0.15 | -0.11 | -0.15 | 32 | Fails |
| Y14 overnight sold in the day | -0.11 | -0.40 | -0.21 | -0.39 | 32 | Fails |
| Y15 sympathy-move reversal | +0.80 | 1.79 | +0.73 | +0.22 | 32 | Passes the bar; by year +3.0, +2.9, +19.8 |
| Y16 lag-chosen leaders, weekly | -0.33 | -1.04 | -0.65 | -0.65 | 32 | Fails |
| Y17 big lead small, weekly | -0.48 | -1.20 | -0.81 | -0.87 | 32 | Fails |
| Y18 neighbours' put skew, weekly | -0.43 | -2.11 | -0.81 | -0.65 | 32 | Fails |
| Y19 neighbours' overnight gaps | -0.67 | -1.24 | -1.00 | -1.40 | 32 | Fails |
| Y20 relative straddle premium | -0.25 | -1.99 | -0.31 | -0.34 | 34 | Fails |
| Y21 sell SPY, buy QQQ and IWM straddles | -0.09 | -1.87 | -0.14 | -0.13 | 48 | Fails |
| Y22 fund skew spread in options | +0.11 | 1.85 | +0.08 | +0.04 | 35 | Passes the bar; by year +0.4, +0.1, +3.4 |
| Y23 sell SPY put, buy QQQ and IWM puts | -0.08 | -2.97 | -0.10 | -0.10 | 48 | Fails; negative in all four years |
| Y24 option-quiet reversal | -0.56 | -1.65 | -0.67 | -0.87 | 38 | Fails; 2020 -19.3% |
| Y25 mixed-integer momentum book | +0.29 | 0.77 | +0.22 | -0.18 | 36 | Fails; its plain twin made +0.37 (t 1.28) |
| Y26 mixed-integer weekly reversal | +0.39 | 0.80 | +0.07 | -0.18 | 36 | Fails; its plain twin made +0.25 (t 0.62, negative at double cost) |

- **Four of 26 pass the bar:** Y05, Y12, Y15, Y22. With 26 tries at this bar about four passes are expected from luck
  alone (a one-sided t of 1.0 is passed about 16% of the time), so the count by itself says nothing. Each of the four
  made most of its gain in 2020. They go to independent rebuilds, then one run on 2021-2023.
- **Wider pair books stay positive but weak** (Y01 to Y07 all at or above zero, t under 1 except Y05).
- **Mixed-integer books:** worse than the plain book twice (Y04, Y25), better once (Y26, where costs matter most).
- **Weekly lead-lag loses after costs** in every form (Y16 to Y19); gross it is near zero.
- **Fund options:** the S&P is not the dear index. Selling SPY straddles or puts against QQQ and IWM lost in every year
  (Y21, Y23). The reverse is a new idea for a later round, not a pass.

### Study 3 round 2 run on 2021-2023: plan fixed before any result is seen

- **Independent rebuilds (four Sonnet agents, own code, 2017-2020):** Y05, Y12 and Y15 match the builders exactly on all
  1,007 daily rows and every position row; Y22 matches to 4e-13 a day with the same 136 option legs. Each rebuild followed
  the builder's stated readings, so it checks the program, not those readings. The lead ran the comparisons.
- **Sent: Y05, Y12, Y15, Y22.** Programs unchanged on disk, `HI=2023-12-31`, caches keyed by the end date so no development
  cache is reused, scored once by `round2/lead/frozen2.py` `3d7d30702fa19444` on January 2021 to December 2023 (36 months,
  flat months as zero). `leadlag.py` holds a development-only check that the end date is 2020 or earlier; the scoring
  script relaxes that one literal in memory and changes nothing else.
- **Pass rule:** one-sided p by sign flips on months, Holm across the four (limits 0.0125, 0.0167, 0.025, 0.05 from the
  smallest p up), positive at double cost and without the best 3 months.
- **Not fresh:** 2021-2023 was seen by the 620 earlier rules and by study 2; Y12 leans on report-day rules run there (E2,
  EV1) and its sign was chosen in hindsight on 2017-2020. **Luck:** four rules sent give 0.2 passes by chance without
  Holm, 0.05 with it.
- **Who pays, if any passes:** Y05 slow rebalancers between close substitutes; Y12 traders who over-react to reports;
  Y15 traders who buy or sell a neighbour of a stock in the news on no volume of its own; Y22 buyers of crash protection
  on one index.

### Study 3 round 2 run on 2021-2023 (run once, 2026-12-20, after commit `eb4422b0`): all four fail

| Rule | % a month | t | One-sided p | Holm limit | At double cost | Without best 3 | By year (%) | Verdict |
|---|---|---|---|---|---|---|---|---|
| Y15 sympathy-move reversal | +0.23 | 0.98 | 0.185 | 0.0125 | +0.15 | -0.08 | -3.6, +12.3, -0.5 | Fails |
| Y22 fund skew spread in options | +0.02 | 0.34 | 0.370 | 0.0167 | -0.01 | -0.04 | +0.9, +0.9, -1.2 | Fails |
| Y12 report-jump reversal | +0.10 | 0.34 | 0.372 | 0.025 | -0.00 | -0.20 | +2.8, +2.0, -1.3 | Fails |
| Y05 spanning-tree pairs | +0.01 | 0.05 | 0.478 | 0.05 | -0.07 | -0.16 | -4.2, +2.3, +2.3 | Fails |

- Each run reproduced its stored 2017-2020 daily rows through October 2020 (largest gap 7e-18) before the new years were
  scored; the last weeks of 2020 differ only because positions no longer stop at the end of the data.
- **Reading:** the four development passes were what luck gives at that bar. Y15 is the only one with any sign of life
  (one good year, 2022), and it is negative without its best three months.
- **Round 2 totals:** 26 tries, 4 run on 2021-2023, 0 passes. **Study 3 so far:** 50 tries, 5 run on 2021-2023 (0.25
  passes expected by luck before Holm), 0 passes.

## Study 3 round 3: rules fixed on 2026-12-20, before scoring

Programs (SHA-256, first 16): `divg.py` `8a2bc3dfe28d761c`, `gnn.py` `f969202fc5333935`, `fundopt3.py` `e1ec89d2102bd4d7`,
`flowidx.py` `bfd8a1da38772f2c`, `shocks.py` `220487bb4b3a028f`, `expiry.py` `af9d12ea50982099`. Full rule text:
`round3/RULES.md` `7f52c51a791513ad`; the builders' stated readings are in `round3/builders_result.json`. Twenty-five
tries. Stock books: total returns, SPY beta hedge, 5 bp a side, borrow fees not charged. Fund options: about 1% of
premium a side, delta hedged daily.

| Rule | What is traded | Who pays |
|---|---|---|
| Z01 | Dividend yield against the stock's ten graph neighbours, monthly fifths | income buyers who ignore peers |
| Z02 | Composite of peer-relative yield, peer-relative dividend growth and a recent increase | the same |
| Z03 | Long stocks that raised their dividend in the last quarter, hedged with their graph neighbours | slow reaction to payout news |
| Z04 | Year-on-year dividend growth against graph neighbours, monthly fifths | the same |
| Z05 | Yield gap between a stock and its mixed-integer 5-name replicating basket | income buyers who ignore substitutes |
| Z06 | Dividend growth fifths, no graph (plain form of Z04) | slow reaction to payout news |
| Z07 | Two-layer graph network on the neighbour graph, eight features, refit monthly; ridge twin Z07t as a reference | whoever the features find; none claimed |
| Z08 | Mixed-integer best-subset regression: at most 3 of 16 own and neighbour features, monthly | the same |
| Z09 | Short stocks whose correlation with their neighbours rose most (crowding), long the fallers | crowded holders unwinding |
| Z10 | Graph attention network on the implied-volatility graph; ridge twin Z10t as a reference | none claimed |
| Z11 | Y23 reversed: buy the SPY 25-delta put, sell QQQ and IWM puts, vega matched | sign from hindsight; only 2021-2023 tests it |
| Z12 | Y20 reversed: buy the fund straddle with the richest premium against its norm, sell the poorest | sign from hindsight; only 2021-2023 tests it |
| Z13 | Buy the straddle of the fund whose dealers are shortest gamma against its norm, sell the longest | dealers forced to chase moves |
| Z14 | SPY risk reversal when index put skew is far from member put skew | index hedgers against single-stock sellers |
| Z15 | After an SPY volume shock, fade members that moved beyond their beta, five days | index-fund flow pushing members |
| Z16 | Mega caps against the rest, sign from the 3-month move of OEX against SPX | slow flows into concentration |
| Z17 | SPY against the 10-year Treasury in the last four sessions, against the month's move | month-end rebalancers |
| Z18 | Fade each stock's residual move on days SPY moved 1.5 of its own deviation or more | basket traders |
| Z19 | Follow large residual moves made on heavy volume, fade those on normal volume | news against noise |
| Z20 | Fade a large no-volume move when the ten neighbours did not move | liquidity takers |
| Z21 | 5-day residual reversal, volatility scaled, with a holding buffer, daily | liquidity takers |
| Z22 | Mixed-integer daily reversal book: cost in the objective, at most 60 names (Z21 is its plain form) | the same |
| Z23 | Fade a large residual move that option traders did not trade | noise, not news |
| Z24 | Expiry week: long stocks whose expiring options force hedgers to buy back shares | dealers unwinding hedges |
| Z25 | Expiry week: trade each stock toward its largest nearby open-interest strike | dealers pinning the close |

- **Checks before scoring:** every program ran blind; with data cut at 2019-06-30 all 25 and both references give the
  same positions before May 2019 (largest gap 0, the lead's own check). No held position has a missing total return.
- **Late starts:** the causal dividend rule gives an empty stock universe before 2018-01-02, so stock rules have about
  35 development months, the networks 29.
- **Thin books:** Z14 has 10 trades and Z13 has 42; both lose 12 months because the IWM option file has no rows on
  2019-08-29 (nothing filled). Z23 holds 5 names on average, 61% of its triggers in 2020.
- **Data doubt, Z24 and Z25:** open interest is null on a third to a half of rows on every date before 2018-12-14 and on
  almost none after (the lead's count; zero appears as a value only from 2018). Fixed now, before scoring: both are
  scored from the 2018-12-14 date on only; the lead sets the daily rows before 2018-12-17 to zero (cohorts last four
  days and do not overlap). Nothing is filled.
- **Mixed-integer solves:** Z05 stops at a fixed node count so that it repeats exactly; 388 of 2,223 solves stopped
  there with gaps up to 12%. Z08 and Z22 solved to optimality every time.
- **Slips by builders:** one grep printed a single OEX close from 1983 (closed data; the program never reads it); one
  empty stdin python call. No result was affected.

### Study 3 round 3 development results (2017-2020), scored after commit `b8b3e131`

Percent of capital a month over cash, after costs. The lead recomputed every row from the stored daily rows; all agree
with the engine (Z24 and Z25 are shown from 2018-12-14 on, as fixed before scoring).

| Rule | % a month | t | At double cost | Without best 3 | Months | Verdict |
|---|---|---|---|---|---|---|
| Z01 peer-relative yield | -0.15 | -0.86 | -0.20 | -0.33 | 35 | Fails |
| Z02 payout composite | +0.20 | 1.16 | +0.15 | +0.02 | 34 | Passes the bar; by year +4.9, +4.2, -2.2 |
| Z03 dividend raisers against neighbours | +0.01 | 0.08 | -0.05 | -0.11 | 35 | Fails |
| Z04 peer-relative dividend growth | +0.32 | 1.84 | +0.27 | +0.12 | 34 | Passes the bar; by year +0.7, +3.3, +6.9 |
| Z05 yield against mixed-integer twin basket | -0.09 | -0.95 | -0.13 | -0.18 | 35 | Fails |
| Z06 dividend growth fifths, no graph | +0.21 | 0.87 | +0.17 | -0.06 | 34 | Fails (t under 1) |
| Z07 graph network | +0.20 | 0.77 | +0.11 | -0.12 | 29 | Fails; its ridge twin made +1.02 (t 2.22), all of it in 2020 |
| Z08 mixed-integer best-subset regression | +0.48 | 1.35 | +0.40 | +0.08 | 29 | Passes the bar; by year -2.0, -1.0, +16.8 |
| Z09 rising comovement | -0.46 | -2.36 | -0.52 | -0.62 | 32 | Fails |
| Z10 graph attention network | +0.57 | 1.57 | +0.49 | +0.11 | 29 | Passes the bar; by year -1.4, -3.4, +21.4; its ridge twin made +0.91 (t 1.93) |
| Z11 buy SPY puts, sell QQQ and IWM puts | +0.05 | 1.77 | +0.03 | +0.01 | 48 | Passes the bar, as known in advance (Y23 reversed) |
| Z12 buy richest straddle, sell poorest | +0.14 | 1.17 | +0.09 | -0.02 | 34 | Passes the bar, as known in advance (Y20 reversed) |
| Z13 dealer-gamma straddles | -0.06 | -1.08 | -0.09 | -0.12 | 35 | Fails |
| Z14 index against member skew | -0.03 | -0.70 | -0.03 | -0.07 | 23 | Fails; 10 trades |
| Z15 fund-flow sympathy fade | +0.11 | 0.32 | +0.03 | -0.30 | 36 | Fails |
| Z16 mega caps against the rest | +0.25 | 1.16 | +0.20 | -0.04 | 35 | Passes the bar; by year +0.4, -1.3, +9.6 |
| Z17 month-end SPY against Treasury | +0.22 | 0.62 | +0.18 | -0.17 | 45 | Fails |
| Z18 basket-flow days | -0.06 | -0.12 | -0.34 | -0.66 | 36 | Fails |
| Z19 volume split of shocks | -0.10 | -0.54 | -0.24 | -0.30 | 36 | Fails |
| Z20 isolated no-volume shock | +0.05 | 0.94 | -0.01 | -0.02 | 33 | Fails |
| Z21 buffered 5-day reversal | +0.16 | 0.47 | -0.31 | -0.20 | 36 | Fails at double cost |
| Z22 mixed-integer daily reversal | +0.20 | 0.35 | -0.38 | -0.47 | 36 | Fails at double cost; no better than Z21, its plain form |
| Z23 option-silent shock reversal | +0.13 | 1.29 | +0.10 | -0.01 | 36 | Passes the bar; by year +0.5, -1.1, +5.1 |
| Z24 expiry hedge unwind | -0.14 | -0.92 | -0.23 | -0.29 | 25 | Fails |
| Z25 expiry pinning | -0.09 | -1.06 | -0.18 | -0.17 | 25 | Fails |

- **Eight clear the bar:** Z02, Z04, Z08, Z10, Z16, Z23, and Z11 and Z12 whose signs were chosen in hindsight. Five of
  the eight (Z08, Z10, Z16, Z23, Z12) made their gain in 2020 alone.
- **Networks lose to their ridge twins** again (Z07 +0.20 against +1.02; Z10 +0.57 against +0.91). The twins are
  references by the rules fixed before scoring and are not sent to 2021-2023; their gain is one year (2020: +35%, +32%).
- **Mixed-integer again adds nothing over the plain form** (Z22 against Z21; Z05 loses).
- **Next:** independent rebuilds of Z02, Z04, Z08, Z10, Z16, Z23 (Z11 and Z12 are checked as exact negations of round
  2's Y23 and Y20 positions under the accounting rebuilt for Y22), then one run each on 2021-2023.

### Study 3 round 3: rebuilds and the plan for the 2021-2023 run, fixed on 2026-12-20 before it

- **Rebuilds (Sonnet, own code, builder's program not read):** Z02, Z04, Z08, Z10, Z16 and Z23 each match the builder
  on all 1,007 development days and every position row (largest daily gap 5e-17, largest weight gap 4e-16), the two
  fitted ones (Z08 mixed-integer, Z10 network) included. Evidence: `round3/rebuild_<id>/`, `round3/lead/cmp_rebuilds.py`.
- **Z11 and Z12:** the lead checked their positions as the exact negation of round 2's Y23 and Y20 (141 and 132 legs,
  gap 0); the option accounting is the code rebuilt for Y22 in round 2.
- **Plan:** `round3/lead/frozen3.py` (`787dff3aac257ca2`) loads each unchanged program after a hash check with data to
  2023-12-31 and scores 2021-01 to 2023-12, once: Z02, Z04, Z08, Z10, Z11, Z12, Z16, Z23. One-sided sign-flip p on the
  36 months, Holm across the eight. A pass also needs a gain above zero at double cost and without its best 3 months.
- **Known before the run:** Z08's solves carry a 120-second limit that may bind as the training window grows after
  2020 (gaps are logged); the networks' development rows are checked to reproduce before the new months are read.
- **Luck count:** with these eight, study 3 has sent 13 rules to 2021-2023; about 0.65 would pass at 5% by luck before
  Holm. 2021-2023 was already seen by the 620 earlier rules and by study 2.

## Study 3 round 4: rules fixed on 2026-12-20, before scoring

Programs (SHA-256, first 16): `gbook4.py` `e224bddeb15666b3`, `gnn4.py` `f74a4a8fd46ca341`, `fundopt4a.py`
`f04ea4f8e1df7613`, `fundopt4b.py` `407b9b3210fac95a`, `cal4.py` `6ad8284ded5d5376`. Full rule text: `round4/RULES.md`
`ca92202ec15be64e` (chosen and written before round 3 was scored); the builders' stated readings are in
`round4/builders_result.json`. Twenty-five tries, the last of the study. Accounting as in round 3.

| Rule | What is traded | Who pays |
|---|---|---|
| W01 | Mixed-integer book on peer-relative yield: no two same-side names adjacent in the graph | income buyers who ignore peers |
| W02 | Monthly residual reversal only where the stock's neighbour set stayed the same | liquidity takers, not news |
| W03 | Long dividend payers whose neighbours raised and they have not yet | slow reaction to peers' payout news |
| W04 | Graph communities: long those with the highest median yield, short the lowest | income rotation |
| W05 | Stock-to-factor graph network (10 principal factors); ridge twin W05t as a reference | none claimed |
| W06 | Best rule list by full enumeration: one long and one short rule of at most two tercile flags | none claimed |
| W07 | Temporal graph network over three monthly graphs; ridge twin W07t as a reference | none claimed |
| W08 | Small graph network classifies shocks as continue or reverse; logistic twin W08t as a reference | news against noise |
| W09 | Weekly ridge on own and neighbour lagged features; message-passing twin W09t as a reference | slow readers of linked news |
| W10 | Mixed-integer sparse lead-lag: at most 3 leaders per follower, weekly book | the same |
| W11 | Y21 reversed: buy the SPY straddle, sell QQQ and IWM straddles | sign from hindsight; only 2021-2023 tests it |
| W12 | Sell the IWM 25-delta put, buy the QQQ put, vega matched, monthly | small-cap crash-protection buyers |
| W13 | Weekly: buy the SPY 25-delta put, sell QQQ and IWM puts | sign from hindsight (Y23 reversed) |
| W14 | Nasdaq implied correlation against S&P implied correlation, in QQQ and SPY straddles | index hedgers |
| W15 | Expiry week in all three funds: sell the monthly straddle, buy the next weekly | expiry-week option buyers |
| W16 | Roll day: buy the QQQ call, sell the SPY call at each monthly expiry, one week | covered-call funds rolling |
| W17 | Calendar spreads: front month richest against its norm sold, poorest bought | short-dated protection buyers |
| W18 | Mixed-integer volatility book in whole contracts across six straddles, with stress limits | the same |
| W19 | SPY and QQQ: long overnight, short in the day | daytime sellers; cost is the test |
| W20 | Fade last month's residual after three fund factors, monthly fifths | liquidity takers |
| W21 | Fade last month's residual winners in the first week of the month | month-end window dressers |
| W22 | Fade expiry-week moves in stocks with heavy expiring open interest (from 2018-12-14 on) | dealers unwinding hedges |
| W23 | Fade wide-range days that closed at the extreme | capitulating sellers and chasers |
| W24 | Fade the month's residual winners in its last four sessions | rebalancers |
| W25 | Short stocks for ten sessions after a large ex-dividend date | dividend capturers leaving |

- **Checks before scoring:** every program ran blind; with data cut at 2019-06-30 all 25 and the four references give
  the same positions before May 2019 (gap 0, the lead's own check). W09 starts 2019-05-13 and was checked through
  2019-06-21 (gap 0). No held position has a missing total return. Every mixed-integer solve ended optimal.
- **Thin books:** W03 is flat from August 2020; W04 holds two communities a side; W08 holds 10 names on average from
  April 2019; W14 has 23 trades; W22 has 25 cohorts.
- **W15** skips 17 of 144 fund-months where the strike does not exist at the weekly expiry, and uses SPY's Wednesday
  weekly in 41 trades (the text read literally).
- **W25** is short only against a SPY hedge; borrow fees are not charged.

### Study 3 round 4 development results (2017-2020), scored after commit `605cd48b`

Percent of capital a month over cash, after costs. The lead recomputed every row from the stored daily rows; all agree
with the engine.

| Rule | % a month | t | At double cost | Without best 3 | Months | Verdict |
|---|---|---|---|---|---|---|
| W01 mixed-integer independent-set yield book | -0.23 | -1.44 | -0.30 | -0.39 | 35 | Fails |
| W02 reversal where neighbours stayed | -0.42 | -1.02 | -0.52 | -0.73 | 32 | Fails |
| W03 neighbours raised, stock has not | -0.12 | -0.76 | -0.16 | -0.30 | 35 | Fails |
| W04 community yield rotation | -0.31 | -1.02 | -0.36 | -0.58 | 35 | Fails |
| W05 stock-to-factor network | +0.30 | 1.38 | +0.21 | +0.05 | 29 | Passes the bar; by year -1.4, -1.1, +11.1; ridge twin +0.86 (t 2.01) |
| W06 enumerated two-flag rule list | +0.54 | 1.62 | +0.47 | +0.15 | 29 | Passes the bar; by year +1.1, -5.4, +20.0 |
| W07 temporal graph network | +0.38 | 1.25 | +0.30 | -0.04 | 27 | Passes the bar; by year +0.4, -1.7, +11.7; ridge twin +0.92 (t 1.94) |
| W08 shock classifier network | +0.15 | 0.45 | +0.06 | -0.25 | 21 | Fails; logistic twin +0.39 (t 1.07) |
| W09 weekly ridge, own and neighbour lags | -0.18 | -0.22 | -0.50 | -1.07 | 20 | Fails; message-passing twin -1.26 |
| W10 mixed-integer sparse lead-lag | -0.15 | -0.45 | -0.43 | -0.42 | 32 | Fails |
| W11 buy SPY straddle, sell QQQ and IWM | -0.01 | -0.12 | -0.06 | -0.06 | 48 | Fails (costs: both directions of Y21 lose) |
| W12 sell IWM put, buy QQQ put | +0.07 | 1.33 | +0.05 | +0.00 | 48 | Passes the bar; by year +0.4, +0.9, -0.1, +2.1 |
| W13 weekly put-wing spread | -0.00 | -0.06 | -0.03 | -0.01 | 48 | Fails |
| W14 Nasdaq against S&P implied correlation | +0.07 | 1.16 | +0.02 | -0.02 | 24 | Passes the bar; 23 trades |
| W15 expiry-week calendar | -0.03 | -0.73 | -0.07 | -0.05 | 48 | Fails |
| W16 roll-day call spread | -0.01 | -0.68 | -0.04 | -0.03 | 48 | Fails |
| W17 calendar relative value | -0.04 | -0.63 | -0.15 | -0.09 | 35 | Fails |
| W18 mixed-integer whole-contract volatility book | -0.26 | -2.46 | -0.35 | -0.34 | 36 | Fails |
| W19 overnight against daytime, SPY and QQQ | +0.38 | 0.73 | +0.07 | -0.13 | 46 | Fails; by year +10.9, +11.7, -2.8, -2.5 |
| W20 fund-factor residual reversal | -0.23 | -0.88 | -0.33 | -0.47 | 35 | Fails |
| W21 turn-of-month reversal | -0.07 | -0.37 | -0.17 | -0.30 | 35 | Fails |
| W22 post-expiry unwind | +0.24 | 1.36 | +0.15 | +0.06 | 25 | Passes the bar; by year +0.3 (one month), +3.9, +1.8 |
| W23 capitulation into the close | +0.03 | 0.18 | -0.11 | -0.13 | 36 | Fails |
| W24 pre-month-end reversal | +0.07 | 0.65 | -0.02 | -0.02 | 36 | Fails at double cost |
| W25 post-ex-date short | +0.09 | 0.44 | -0.01 | -0.18 | 36 | Fails at double cost |

- **Six clear the bar:** W05, W06, W07 (all three on 2020 alone), W12, W14 and W22.
- **Every network again loses to its plain twin** (W05, W07, W08); the twins stay references and are not sent on.
- **Mixed-integer books:** W01, W10 and W18 all lose; W18 is the worst of the round.
- **Next:** independent rebuilds of the six, then one run each on 2021-2023. `engine/oi.parquet` has 36 dates in
  2021-2023 with 0.2% null open interest, so W22 can be run there.

### Study 3 round 4: rebuilds and the plan for the 2021-2023 run, fixed on 2026-12-20 before it

- **Rebuilds (Sonnet, own code, builder's program not read):** W06, W12 and W14 match the builder on all 1,007
  development days and every position (largest daily gap 5e-13). W22, W05 and W07 differed at first and match exactly
  (gap 0) once the rebuild takes the builder's stated reading, changed by the lead in a copy (`round4/lead/w22b`,
  `w05b`, `w07b`): W22, the dividend rule counts only rows that exist (the study's convention since round 2; the
  rebuilder also counted missing rows, which drops recent listings); W05, the order in which the layers are created;
  W07, initial weights drawn in single precision and then cast.
- **What that shows about the networks:** with every input equal, a different draw of the starting weights moves W05's
  development gain from +0.30% to +0.46% a month and changes about half the positions. The network rules are fragile.
- **Plan:** `round4/lead/frozen4.py` (`930778ca1efcb23f`) loads each unchanged program after a hash check with data to
  2023-12-31 and scores 2021-01 to 2023-12, once: W05, W06, W07, W12, W14, W22. One-sided sign-flip p on the 36 months,
  Holm across the six. A pass also needs a gain above zero at double cost and without its best 3 months.
- **Luck count:** with these six, study 3 has sent 19 rules to 2021-2023; about 0.95 would pass at 5% by luck before
  Holm. 2021-2023 was already seen by the 620 earlier rules and by study 2.

### Study 3 rounds 3 and 4 on 2021-2023: all fourteen fail (run once each, 2026-12-20)

Percent of capital a month over cash, after costs, 36 months. Development rows reproduced first (largest gap through
October 2020: 9e-19). The lead recomputed every row from the stored daily rows (`round4/lead/recheck_frozen.py`).

| Rule | % a month | t | p one-sided | At double cost | Without best 3 | By year | Verdict |
|---|---|---|---|---|---|---|---|
| Z23 option-silent shock reversal | +0.06 | 1.29 | 0.104 | +0.04 | +0.01 | +1.6, +0.2, +0.3 | Fails (Holm 0.83) |
| W12 sell IWM put, buy QQQ put | +0.04 | 1.12 | 0.134 | +0.02 | +0.01 | +0.6, +1.8, -0.9 | Fails (Holm 0.81) |
| Z11 buy SPY puts, sell QQQ and IWM | +0.01 | 0.68 | 0.250 | -0.00 | -0.01 | +0.6, +0.2, -0.4 | Fails |
| W22 post-expiry unwind | -0.08 | -0.52 | 0.69 | -0.17 | -0.21 | -2.0, +1.2, -2.1 | Fails |
| Z12 buy richest straddle, sell poorest | -0.09 | -0.87 | 0.81 | -0.13 | -0.18 | +0.2, -3.7, +0.3 | Fails |
| Z04 peer-relative dividend growth | -0.09 | -0.51 | 0.69 | -0.14 | -0.24 | -0.9, -1.7, -0.7 | Fails |
| W14 Nasdaq against S&P implied correlation | -0.11 | -1.66 | 0.95 | -0.14 | -0.16 | -1.2, -1.7, -1.0 | Fails |
| Z16 mega caps against the rest | -0.12 | -0.49 | 0.69 | -0.16 | -0.38 | -1.1, -8.5, +5.4 | Fails |
| Z02 payout composite | -0.21 | -1.56 | 0.94 | -0.27 | -0.36 | -3.4, -2.3, -1.9 | Fails |
| W05 stock-to-factor network | -0.35 | -1.15 | 0.87 | -0.44 | -0.69 | -1.0, -4.8, -7.0 | Fails |
| W07 temporal graph network | -0.36 | -1.20 | 0.88 | -0.44 | -0.65 | -7.8, -7.5, +2.1 | Fails |
| Z08 mixed-integer best-subset regression | -0.59 | -1.79 | 0.96 | -0.66 | -0.86 | -14.2, -4.5, -2.5 | Fails |
| W06 enumerated rule list | -0.81 | -1.81 | 0.96 | -0.89 | -1.23 | -13.5, -8.1, -7.7 | Fails |
| Z10 graph attention network | -0.82 | -2.20 | 0.98 | -0.90 | -1.19 | -17.7, -8.9, -2.9 | Fails |

- **W22** was refused twice by the storage guard on memory and run once it admitted the same declaration; no result
  existed before that run.
- **Every fitted model lost money out of sample** (Z08, Z10, W05, W06, W07: -0.35% to -0.82% a month). Their
  development gains were 2020 alone.
- **Z23 and W12** are the only two positive at double cost and without their best three months; neither is near
  significance, and each trades small (Z23 holds about 5 names; W12 earns 0.04% a month on capital).

## Study 3: closing count (100 tries, 2026-12-20)

- **Tried:** 100 rules in four rounds (24, 26, 25, 25), every one fixed in writing with its program hash before scoring,
  built blind, checked for look-ahead by cutting the data, and logged above with its losers.
- **Cleared the development bar (2017-2020):** 19. All 19 were independently rebuilt or checked to match, then run once
  on 2021-2023.
- **Passed 2021-2023:** 0 of 19. Luck alone would give about 0.95 passes at 5% before Holm; the lowest p was 0.104.
- **By method:** mixed-integer books (12 tries: Q07-Q09, Y04, Y25, Y26, Z05, Z08, Z22, W01, W10, W18) never beat their
  plain form after costs; graph networks (Z07, Z10, W05, W07, W08) lost to ridge or logistic twins on development and
  lost money on 2021-2023; pairs and cointegration earn about zero; fund-option relative value is too small to clear
  costs in either direction.
- **What is left standing:** nothing passes. Two small rules were positive in both periods without being significant
  (Z23, W12); a claim on either would need a frozen test on years never seen, and 2021-2023 has now been used by 720
  rules.
- **Data limits that bound the search:** three funds only, no sector or supply-chain file, no borrow fees, no earnings
  calendar, open interest clean only from December 2018, one missing IWM option day (2019-08-29).
- **Correction to "by method" above:** the mixed-integer line is too strong. Of the 12 mixed-integer tries, none
  passed: 11 failed the development bar and Z08 cleared it and then lost on 2021-2023. Against a plain twin, Y26 was
  ahead on development (+0.39 against +0.25, both under t 1) and Y04, Y25 and Z22 were level or behind.

# Study 4 (session `methods-review-7d`, lead Claude Fable 5.2, from 2026-12-21)

The owner read the seven-day review of 2026-12-21 (758 logged rules, no proven lead) and asked to pursue all four leads in
parallel, Opus workflows, on a loop. Evidence: `/home/russell/data/dskit/runs/discovery-study-4/v20261221`
(`dskit:runs:discovery-study-4:v20261221`). Nothing below is scored yet.

- **Owner's decisions of 2026-12-21 (multiple choice, recorded as answered):**
  1. **2024 onward is opened for K3 and K5b only:** to build their inputs, pass the data checks and run the committed test
     once ("Plan for the one further frozen test of K3", study 2 round 4, with K5b added in round 5, Holm across the two).
     No other rule reads those years. 2026 stays sealed.
  2. **2016 and earlier is opened for frozen tests only**, with free downloads (Yahoo, FRED) of daily prices and volumes up
     to 2016-12-31 for stocks and for bond, credit and gold funds; no personal details sent; data checks before any score.
  3. **Loop rules:** those of studies 2 and 3. Own worktree; rules and program hashes committed and pushed before each
     score; Opus builders work blind; Sonnet rebuilds; two agents at once; stop after six rounds or when every lead has
     passed or been dropped; then one short report.
- **Lanes:**

| Lane | Lead | Rests on | Test it can get |
|---|---|---|---|
| L1 | K3 and K5b (rising activity, hedged fifths) | a result: +1.13% and +0.75% a month on 2021-2023, not fresh | the one committed frozen run on 2024 onward |
| L2 | No-news shock reversal: Z23, Y15 and Y12 as one pooled rule | weak results: positive in both periods, none significant | none on fresh years yet (2024 onward is open for K3 only); the rule is written and committed, then waits |
| L3 | S09 volume surge | a gap: +0.31% a month on 2017-2023 (t 1.61), never tested elsewhere | one frozen run on 2016 and earlier, price and volume only |
| L4 | Long-history fund and rate rules, new ideas with a named payer | a gap: only A172, R05 and R01 were ever tested on 20 years, and failed | developed on 2017-2023, then one frozen run on 1993-2016 |

- **Found before any work, from file footers only (no row read):** K3's stock inputs end in December 2023
  (`daily-closes v20261208` 2023-12-29, `ml-dataset-itm v20261211` 2023-12-21). The Theta option store reaches 2025-12-31
  and the SPY file 2025-12-12. So L1 must first rebuild closes, dividends, volume and the volatility features for 2024
  onward; where they can come from is the first task of L1, and any download for those years needs the owner's yes.
- **Not repeated:** every rule logged above. Stopped lines (fitted and optimized overlays, pairs, fund-option spreads,
  option selling) are not reopened.
- **Luck is counted as before:** every rule scored is logged with its losers; each report gives the passes luck alone gives.

## Study 4 round 1: rules and plans fixed on 2026-12-21, before scoring

Four Opus builders worked blind (positions, counts and data checks only; no return of any rule). Full texts:
`L1/RULES.md` `9990f0255ea82779`, `L2/RULES.md` `d4dd7a53ed31f6d5`, `L3/RULES.md` `9cb8fc8968b50ff3`, `L4/RULES.md`
`ccb2d185a4b42d58` under the evidence folder (SHA-256, first 16). The lead checked every program hash against the files.

| Lane | Rule or plan | Programs | Tries |
|---|---|---|---|
| L1 | Inputs for the committed K3 and K5b run rebuilt for 2024-01 on: Yahoo bars, volatility and dollar volume from the bars, at-the-money implied volatility by Black-76 from Theta mids, open interest from Theta; the dividend repair as `dividend_repair.diff` `5c72474d96a00f1c` | `l1lib.py` `30bd0d757cedba9e`, `build_2024.py` `b80b560afb89084d` (not run) | 0 new (the run is the one already planned) |
| L2 | L2P: Z23, Y15 and Y12 as one book; each open event is one vote of direction over volatility, netted per name, half of capital a side times the volatility scaler, 4% cap a name; each sleeve keeps its own trigger and holding period | `pooled.py` `444d2a8e971897f0` | 1, not scored: it waits for fresh years |
| L3 | S09 unchanged on 1999-2016 from Yahoo bars; total returns, hedge financed at cash; one-sided p of 0.05 or less, positive at double cost and without the best 3 months; data checks that stop the test | `s09.py` `e18c79727345f933`, `dl.py` `77a3d123894dfb37`, `prep_s09.py` `09b94dacb5fd3950` | 1 frozen run |
| L4 | L4a hold the 1-year Treasury over the 3-month bill; L4b long the 2-year, short the 10-year at equal rate risk; L4c long the tenor with the most carry and roll-down per unit of duration, short the least (1, 2, 5, 10 years); all monthly, over cash, 0.5 bp a side | `l4.py` `13ada7dbd57017b7` | 3 |

- **L1, checked on 2023 only (no 2024 row decoded):** rebuilt volatility and dollar volume equal the stored values (largest
  gap 4e-12); open interest equal on all 55,857 symbol-days; Yahoo closes, volumes and dividends equal except HUT (another
  security after its merger). The rebuilt implied volatility differs by a median 0.32%. K3's fifths at seven 2023 month
  ends share 28-33 of 30-33 long names and 27-32 of 30-32 short names with the stored book.
- **L1, the lead's choices, fixed now:** HUT is dropped. Two deviations are accepted and are part of the test as it will be
  run: dollar volume on every session (the stored one existed only on days with an option row, so 25-34 of the 300
  eligible names differ a month), and implied volatility by the method above. SPY stays the engine's file, so the scored
  months are 2024-01 to 2025-11 (23). Reads of the Yahoo files are bounded at 2025-12-31 in the read call (they reach 2026).
- **L1 is blocked on one download:** bars for 287 of K3's 537 names for 2023-07 to 2025-12 are not on disk. None has
  options, but they enter the top-300 ranking and the standardization. The owner's yes is needed (2024 was opened; a
  download for those years was not). Cutting the universe to the 250 names on disk would change the rule.
- **L2 is mostly Y12:** 79% of held name-rows have the Y12 sleeve open. Pooling raises the name count of Z23 and Y15 only.
  Each sleeve's stored positions were rebuilt exactly (gap 0); the cut check passed. Not fresh on any year to 2023.
- **L3:** the standalone program's positions equal the engine's on 2017-2023 (1,760 days by 669 names, gap 0). The option
  feature equals log(close x volume) wherever both exist (611,035 cells, gap 0), but 132 names have no volume in the stock
  file, so about 20% of the book's names differ between the two forms. **Survivorship:** only names alive in January 2017
  can be downloaded (551); names that died before are missing, which favours a pass. A fail is the trustworthy outcome.
- **L4:** developed on 2017-2023 (the lane's development years); a rule with a gain at double cost and t of 1.0 or more
  goes to one frozen run on 1993-2016, one-sided, Holm across those sent. Four more ideas (currency carry, announcement
  days, Treasury auctions, hedged high-yield) need downloads beyond the owner's allowance and are not built.
  `bond()` credits no roll-down, so L4c's measured gain is less than its own theory predicts.
- **Builders' slips, as they reported them:** `python -c` used for version prints and small config reads; one cache folder
  deleted inside a builder's own lane folder; two 1999 rows of a FRED yield file printed while checking its format (lane
  L4; nothing was computed from them); earliest-date footer statistics printed (2016-01-04). No result file was opened.
- **Environment:** the engine's `common.py` needs `PYTHONPATH` set to the study worktree (the venv's editable dskit lacks
  `sign_flip_test`).
- **Disk:** C: fell from 10.8 to 8.7 GiB free during the round (the study's folders hold 1.3 MB); the stop line is 7 GiB.

### Study 4 round 1, lane L4 development results (2017-2023), scored after commit `de123803`: all three fail

Percent a month over cash, after costs, 83 months. The lead recomputed the means and t from the stored daily rows.

| Rule | % a month | t | At double cost | Good years | Without best 3 | Verdict |
|---|---|---|---|---|---|---|
| L4a 1-year Treasury over the 3-month bill | -0.03 | -1.46 | -0.03 | 2/7 | -0.06 | Fails |
| L4b long 2-year, short 10-year, equal rate risk | -0.14 | -1.00 | -0.14 | 2/7 | -0.24 | Fails |
| L4c curve carry and roll-down | -0.05 | -2.42 | -0.05 | 2/7 | -0.06 | Fails |

- **None goes to 1993-2016.** All three lean on the short end of the curve, and short yields rose from 2017 to 2023; the
  three are one bet seen three ways. Seven years that hold one rate cycle are a poor filter for premia measured over
  decades, in either direction; the rule fixed before scoring stands and the three are closed.
- **Tries added: 3.** Study 4 so far: 3 scored, 0 sent on.

### Study 4 round 1, lane L3: the program reproduces the stored S09 rows; download started

- **Step 1 of the plan (lead):** `s09.py score --returns price` on 2017-2023 with the engine's positions equals the stored
  batch 2 rows on all 1,760 days (largest gap 1e-16; +0.327% a month, t 1.61, as logged). The lead's first attempt used a
  positions file without the hedge row and did not match; the engine, rerun today, equals the stored rows exactly.
- **Step 3:** the download of 552 tickers to 2016-12-31 runs under the storage guard into
  `dskit:raw:s09-pre2017-bars:v20261221`. No value dated before 2017 has been read by the lead or any agent.

### Study 4 lane L3: download done; one amendment to the plan, fixed before any pre-2017 value is read

- **Downloaded:** 452 of 552 tickers (SPY and 451 stocks), 61 MB. Yahoo answered "No data found, symbol may be delisted"
  (HTTP 404) for 81 and "Data doesn't exist" for the requested dates (HTTP 400) for 19, on two passes and a third
  request that printed only the error text (`L3/lead/why400.json`): AMTD APC BBBY BK EA EXAS FOXA HBI IRBT K LB MPW PLCE
  QRVO S SHLD SPR SPWR STI.
- **Amendment (lead):** the plan stops the test on tickers "neither stored nor recorded missing", meant for network
  failures. A fixed HTTP 400 that says the data does not exist is the same answer as a 404, so the 19 are recorded as
  missing, like the 81, and never substituted. Decided on the error text alone; no price of any ticker has been read.
- **What it costs:** 100 of 551 names are absent, all of them names that left the market later; that adds to the
  survivorship lean already stated. `dl.py`, `prep_s09.py` and `s09.py` are unchanged.

### Study 4 lane L3 frozen result (run once, 2026-12-21, after commit `a98037d3`): S09 fails on 1999-2016

- **Data checks, all twelve passed:** SPY 4,529 sessions 1999-01-04 to 2016-12-30, equal sessions and dividends to the local
  file, closes within 0.25% (2 days over 0.1%, the two Follow-up 3 found). 403 of 451 stored names pass every check (29
  fail identity, the rest adjustment or bad-print checks; none repaired). Names with rows: 238 in 1999, 300 in 2006, 403
  in 2016, so before 2006 every checked name is eligible. 211 of 215 month ends traded.

| Form | Months | % a month | t | One-sided p | At double cost | Without best 3 | Good years | Verdict |
|---|---|---|---|---|---|---|---|---|
| Total returns, hedge financed at cash (the verdict) | 211 | -0.04 | -0.30 | 0.614 | -0.14 | -0.14 | 7/18 | Fails |
| Price returns, the engine's form (description) | 211 | -0.06 | -0.45 | 0.670 | -0.15 | -0.16 | 7/18 | |

- **By year (%):** +6.7, +0.8, -8.7, -0.8, +3.8, -0.9, -2.2, -0.6, +9.8, +0.9, -6.2, -4.4, +0.5, -1.2, -1.8, -6.8, +5.0, -2.1.
- **Reading:** the volume surge earned nothing in 18 years before 2017, on a sample of survivors that leans toward a
  pass. Its +0.33% a month on 2017-2023 came from 2021-2023 and does not carry back. S09 is closed.
- **What it says about K3:** S09 is one of K3's five measures and shares its payer (slow notice of a stock that has
  become active). The price-and-volume part of that story has no support outside 2021-2023. K3's option measures could
  not be tested before 2017; its one committed run on 2024 onward is still the only test of K3 itself.
- **Recomputed by the lead** from the daily rows with its own arithmetic: -0.038%, t -0.30, p 0.62 on 211 months.
  An independent rebuild from the raw files is ordered. Inputs: `frozen/bars_s09_pre2017.parquet` `3f0cdb793b67c474`,
  positions `a3ac3476797f6d67`.
- **Study 4 so far:** 4 scored (L4a, L4b, L4c, S09 frozen), 1 frozen run (0.05 passes expected by luck), 0 passes.
- **Independent rebuild of the S09 frozen run (Sonnet, own code from `L3/RULES.md` and the raw files; the original's
  programs and results not read):** `rebuild/rebuild_s09.py` `ba2c8a38f037261e`. Same 211 months, -0.0383% a month, t
  -0.297, p 0.614, the same year figures. The lead compared the daily rows: 4,529 days, largest gap 3e-6 on 23 days
  (correlation 0.9999999996), the rest equal to 1e-12. The fail stands.

## Study 4 lane L1: the owner's yes to the K3 download (2026-12-21)

- **Owner's answer:** "Yes" to the free Yahoo download of daily bars for K3's 287 missing names, 2023-07 to 2025-12
  (under 20 MB, nothing personal sent). It joins decision 1: these years feed the one committed K3 / K5b run only.
- **Downloader (lead):** `L1/lead/dl_k3.py` `6d914e8c931b9473`. Same request and reshaping rules as `L3/dl.py` and
  `index_options.stock_bars:StockDailyBars`; any bar or event stamped outside 2023-07-01..2025-12-31 makes a file
  invalid; the response's current-quote block and adjusted close are never stored. Destination
  `dskit:raw:k3-2024-2025-bars:v20261221`.
- **Order from here:** download, build inputs (`build_2024.py`), data checks (counts only), then the final plan with
  every program hash committed here, an independent rebuild of the inputs, and the one run. No return is computed
  before that commit.

## Study 4: the owner's decisions of 2026-12-22 and the K3 download

- **Disk:** C: fell to 2.7 GiB free (cause on the Windows side). The owner chose to lower the storage guard's C: reserve
  from 5 to 2 GiB for the K3 job with outputs on D: only; it was set back to 5 the same hour, once C: stood at 16.6 GiB
  (backup `storage-policy.json.before-owner-reserve2-20261222`). The owner: "Work on D if needed too".
- **K3 download done** (owner's yes of 2026-12-21): 287 of 287 names stored, none missing, 17 MB, at
  `/mnt/d/Storage/projects/dskit/raw/k3-2024-2025-bars/v20261221` (the first 25 files were copied from the registered
  folder on C:, which keeps them). The converter stopped on four dividends dated 2023-06-30, the day before the window
  (CAH, IVR, STT, VTR; Yahoo returns them, no bar exists). `L1/lead/dl_k3_v2.py` `035acfb19c41861f` drops and counts
  events before 2023-07-01 and still stops on any event without a bar inside the window: 287 files, 180,236 rows, no
  row dropped for a null open or close. No return computed.
- **Owner's decisions of 2026-12-22 (multiple choice, recorded as answered):**
  4. **2024-01 to 2025-12 is opened for one committed run of L2P** (`pooled.py` `444d2a8e971897f0`), on K3's terms:
     inputs built, data checks, the plan pushed first, run once; free Yahoo bars for missing names, written to D:.
     2026 stays sealed.
  5. **L4's four unbuilt ideas** (currency carry, announcement days, Treasury auctions, hedged high-yield) **may use free
     public downloads**: FRED, US Treasury and Yahoo daily data, 1993 to 2023, under 1 GiB, written to D:, nothing
     personal sent. Developed on 2017-2023; a rule with a gain at double cost and t of 1.0 or more gets one frozen run
     on 1993-2016, one-sided, Holm across those sent. No paid data; nothing dated 2024 or later for these.
- **Round 2 (two Opus builders at once, blind):** L2 builds the 2024-2025 inputs plan and download list for L2P; L4 writes
  the four rules and programs and their download lists. Nothing is scored before its rules and hashes are pushed here.

## Study 4 lane L1: inputs built, data checks, and the final plan for the one K3 and K5b run (fixed 2026-12-22, before it)

No return of K3 or K5b on 2024 onward has been computed. Everything below is counts and positions.

- **Inputs** (`build_2024.py` `b80b560afb89084d`, unchanged, modes bars, feat, checks), at
  `/mnt/d/Storage/projects/dskit/runs/discovery-study-4/v20261221/L1/inputs-2024`: `stk.parquet` `1244247a9a714501`
  (537 names, 337,235 rows, 2023-07-03 to 2025-12-31, no null close, volume or dividend, no zero volume, 33 split rows),
  `feat.parquet` `9090a057281c59eb`, `optagg.parquet` `2f2c1ac85188ba5c` (140,172 symbol-days, 225 names with options,
  23 alarmed or excluded, no duplicate symbol-day). Names with options a month: 221 to 225.
- **Slip:** the feature step peaked at 2.53 GiB of RAM against the 2 GiB limit (declared 2 to the guard).
- **Seam check on 2023-07 to 2023-12** (`lead/seam_2023h2.py` `6f6c5046554be73b`, against the stored inputs): closes and
  volumes equal on 67,662 cells but for CAN, whose series is the stored one times exactly 0.04 with dollar volume equal
  (a later share-ratio change; returns unaffected). Dividends equal but for IP (two payments 0.414 against the stored
  0.463). Volatility and dollar volume equal (gap under 1e-12); open interest equal on all 27,971 symbol-days; implied
  volatility differs by a median 0.6% and covers half the stored cells, as on the 2023 overlap already accepted.
  Nothing is altered for CAN or IP.
- **Large moves:** 85 one-day total moves over 40% in 50 names (64 up, 21 down); two reverse the next day (SFIX
  2024-12-11, TCRT 2025-04-03); one sits on a split row (CORT 2025-12-31, outside the scored months); six dividends
  exceed 10% of price (HUYA three, ZIM two, WB one). Listed, never altered.
- **Known weakness, stated before the run:** all 537 names have a bar on 2025-12-31. The universe is the stored one,
  made of names still listed, so 2024-2025 has no delisting in it. A fail is trustworthy; a pass carries this caveat.
- **Programs:** `lead/make_frozen.py` `df3818e27b6c5af7` writes `L1/frozen/` from the study 2 files by exact
  replacements only: `common.py` `2d93c5df3852953b` (dates 2023-07-01 to 2025-12-31 at most), `book.py`
  `b3499ef274daae33` (unchanged), `eng.py` `02256b4a944f8ccd` (inputs folder; QQQ, IWM, Treasury yields and CBOE
  indexes not loaded, K3 reads none), `d1.py` `b420d080b7805004` and `k1.py` `c4d62d81308619c7` (paths and the
  dividend repair `5c72474d96a00f1c`), `k5.py` `c6dad21de28b0ba8` (paths). Runner `lead/run_frozen.py`
  `f271d43ee05ce360`.
- **Blind run:** 616 sessions (2023-07-03 to 2025-12-12, the engine's SPY file); 300 eligible names every month; the
  five measures cover 162 to 300 eligible names at month ends. K3 and K5b each: first position 2023-12-01, 24
  rebalances, 65 to 73 names (median 34 long, 33 short), 207 distinct names, turnover about 20 a year, a position in
  all 23 scored months, no held name without beta, **`held_missing_total_return` 0**. Largest weight 1.56% (K3) and
  3.91% (K5b). Positions: `frozen-out/K3_positions.parquet` `20803532f9191730`, `K5b_positions.parquet`
  `cc014bd83ea2e36c`.
- **The run, once:** months 2024-01 to 2025-11 (23); December 2023 positions are warm-up and are not scored. Gain over
  cash after 5 bp a side on stocks and 0.5 bp on the hedge, total returns. Pass: mean above zero; one-sided p by
  200,000 sign flips, Holm across K3 and K5b (smaller p at most 0.025, larger at most 0.05); positive at double cost;
  positive without the best 3 months; positive with any single name's weight set to zero over the whole run. The
  runner refuses a second run. A fail closes the rule.
- **Before the run:** a Sonnet rebuild of both position files from the inputs, by its own program; the run goes ahead
  only if they match.

## Study 4 round 2: handbacks and the lead's choices, fixed on 2026-12-22 before any score

Two Opus builders, blind. The lead checked every hash below against the files and recounted the auctions (253).

**Lane L1, two notes added before the run (the plan above is unchanged):**
- One session is missing inside a series: FISV on 2025-11-12 (the source has no bar). Neither K3 nor K5b holds FISV
  in November 2025; nothing is filled.
- **Eligibility differs from the stored rule.** The stored universe also ranked 54 names with no dividend field (never
  tradable; they only take places among the 300). They are absent here. Yahoo was asked for the 51 not on disk
  (owner's yes of 2026-12-22, written to `/mnt/d/Storage/projects/dskit/raw/elig-names-2024-2025-bars/v20261222`):
  46 no longer exist there (BK, EA, K, ROKU, SQ, WBA and others) and of the 5 found two tickers have new owners
  (SPWR, VRM). None is added. So about 26 of the 300 eligible names a month differ from the stored rule (13 from
  these names, 13 from dollar volume on every session). This and the implied-volatility source are the test as run.

**Lane L2 (L2P on 2024-01 to 2025-11), `pooled.py` `444d2a8e971897f0` unchanged:**
- Programs: `build_2024_l2p.py` `f79388da432f62b0` (option volume from the Theta store; equal to the stored values on
  all 81,303 symbol-days of 2023), `datacheck_2024.py` `79622a2c8e70bf6c`, `frozen/` copies with paths and dates only:
  `common.py` `fcc4c537de50a798`, `eng.py` `838529f82f697aaa`, `book.py` `b3499ef274daae33`, `d1_study2.py`
  `af3d419e2ac8f4ff`, `shocks.py` `119914c91202acac`, `sbask.py` `93765fb4bc295b42`, `pooled_f.py`
  `0bb489a2250709a9` (three lines differ from `pooled.py`: import path, output folder, date check),
  `runner_blind.py` `cab9ebdbe5247c32`. On the stored 2017-2020 inputs the copies give the round 1 positions exactly.
- **Warm-up:** the rule needs about 17 months of history, so the run reads the stored inputs from 2022-01 to 2023-06
  joined to the rebuilt ones from 2023-07. On 2023 the joined run equals the stored run through July; later
  differences are the deviations below.
- **The lead's choices:** (1) FISV 2025-11-12: the engine's no-fill handling, nothing fetched. (2) Y12's implied
  volatility comes from the Theta store for about 222 names against about 400 stored, so Y12 trades about 60% of the
  names it did (20 against 33 in November 2023, 32 against 53 in December). Accepted and stated: the run tests this
  narrower rule. (3) Eligibility as in L1 above (274 of 300 names in common); accepted for the same reason.
  (4) HUT out. (5) Scored months 2024-01 to 2025-11 (23) of the full run's daily series, so positions carried in from
  December 2023 count; earlier months are not scored.
- **Pass:** as committed in `L2/RULES.md`: one-sided p of 0.05 or less (200,000 sign flips on months), positive at
  double cost, positive without the best 3 months. One run. Before it: the blind run with data checks, and a rebuild.

**Lane L4 round 2:** rules `L4/RULES2.md` `a626ab570cd88997`, written before the data; program `l4b.py`
`deff3836b2c34505` (imports `l4.py` unchanged); downloader `dl4.py` `65c369d53d0989a0` (edited after its run to list
more FRED series; the parts that ran are unchanged); checks `check4.py` `6a0b28b1d39e9cad`.

| Rule | Text | State | Tries |
|---|---|---|---|
| L4d | Currency carry: 9 currencies against the dollar ranked by 3-month rate gap two months old; top 3 long, bottom 3 short; 2 bp a side | not buildable: FRED does not answer from this machine (the lead's own request also failed) | 0 |
| L4e | Hold SPY only on CPI and payroll release days (Fed meeting days dropped: their calendar is outside the allowance) | not buildable: needs FRED | 0 |
| L4f | Treasury auctions of 2, 5 and 10 years: short the auctioned tenor from the announcement (at most 5 sessions) to the auction, long for the 5 sessions after; one 10-year unit of rate risk each; 0.5 bp a side | built: 253 auctions, 1,263 sessions held | 1 |
| L4g | Hold Vanguard High-Yield Corporate (VWEHX), short 5-year Treasuries for a duration of 4, hedge reset monthly; 0.5 bp a side | built: held at all 84 month ends | 1 |

- Downloads (0.94 MB, `/mnt/d/Storage/projects/dskit/raw/l4-free-public/v20261222`): Yahoo SPY and VWEHX 1993-2023,
  Treasury note auctions 1993-2023 (1,685 records). Nothing after 2023 requested or returned.
- Positions `positions_l4b.parquet` `a44269999a4de3ac`; cut check at 2021-06-30 identical on 1,089 rows.
- Stated before scoring: L4f's short lasts about 2 sessions, not 5, because announcements come about 4 sessions
  before the auction; kept as written. VWEHX's net asset values are stale, which overstates t; Yahoo shows no
  capital-gain payments for it. The on-disk yields start in 1999, so a frozen run would cover 1999-2016.
- **Bar, as logged in round 1:** on 2017-2023 a gain at double cost and t of 1.0 or more sends a rule to one frozen
  run, one-sided, Holm across those sent.
- **Builders' slips, as reported:** system python and `-c` used four times to read a builder's own json; venv python
  once on stdin (empty) and once with `-m json.tool`; repeated probes to Yahoo, Treasury and FRED, some by curl
  outside the guard (nothing written); whole Yahoo files decoded in memory before the date cut (no frozen value
  printed); the lead's seam-check header read by the L2 builder; D: folders not in the storage catalog.

### Study 4 round 2, lane L4 development results (2017-2023), scored after commit `3e8efa23`

| Rule | Months | Mean a month | t | Double cost | Without best 3 | Years up | Bar (double cost above 0, t 1.0) |
|---|---|---|---|---|---|---|---|
| L4f Treasury auction cycle | 84 | +0.229% | 0.82 | +0.081% | +0.064% | 5 of 7 | **fail** (2020 alone is +20.1%; 2022 and 2023 lose) |
| L4g high-yield, rate-hedged | 83 | +0.266% | 1.12 | +0.266% | +0.113% | 4 of 7 | **sent to one frozen run** |

L4d and L4e were not built (FRED unreachable) and are not counted. Study 4 so far: 6 rules scored.

### Study 4 lane L4: plan for the one frozen run of L4g, fixed on 2026-12-22 before it

- **Program:** `L4/lead/l4g_frozen.py` `9bc952ba32c9b302`, standalone, the engine's formulas written out. On 2017-2023
  it gives the table's numbers exactly (+0.266%, t 1.12, +0.113% without the best 3).
- **Years:** 1999-01 to 2016-12 (the on-disk yields start 1999-01-04; 1993-1998 is not run). Sessions are Yahoo SPY's.
- **Blind counts:** 4,529 sessions, 216 month ends, none without a fund value or a 5-year yield; first position
  1999-01-29; 210 weight changes; 214 distributions; 34 sessions without a yield value (return booked on the next
  session, as the engine does); the fund's value is unchanged on 1,981 sessions (stale values, stated before).
  Positions `L4g_positions_1999_2016.parquet` `9578334daf2de96b`.
- **Pass:** mean above zero with one-sided p of 0.05 or less (200,000 sign flips on months; one rule sent, so Holm
  changes nothing), positive at double cost, positive without the best 3 months. The program refuses a second run.
- **Read with care, said now:** this is the credit premium, a known reward for a known risk, with deep losses in
  2000-2002 and 2008. A pass would not be a new method. Stale values make t too high.
- **Before the run:** the Sonnet rebuild of the 2017-2023 positions must match.

### Study 4 lane L2: blind run and the final plan for the one L2P run, fixed on 2026-12-22 before it

- **Inputs** (`inputs-joined` on D:): `stk.parquet` `e6b808a53c7f276a`, `feat.parquet` `3bfcc0ec6daea413`,
  `optagg.parquet` `504e7b7040ca0850`. Data checks pass but for the one FISV session (choice 1 above).
- **Blind run** (2022-01 to 2025-12-12): 300 eligible names and all 300 in the rule's universe every month from
  2023-08; 117 to 135 of them without implied volatility (deviation 2 above); 166 to 184 with options. In the scored
  months: a position on 478 of 480 sessions and in all 23 months, 14,860 held name-days, 302 distinct names, median 33
  names a day, median gross 0.85, largest weight 4%, **no held name without a total return or beta**. Positions
  `frozen-out/L2P_positions.parquet` `cc60ab21139bd9ec`.
- **Runner:** `L2/lead/run_l2p.py` `5f83f7609f9458f6`: scores the full run's daily series on 2024-01 to 2025-11 only,
  one-sided p, double cost, without the best 3 months; refuses a second run. No return computed yet.
- **Before the run:** a Sonnet rebuild of the pooling step from the event file.

### Study 4 lane L4 frozen result (run once, 2026-12-22, after commit `7cc342b6`): L4g fails on 1999-2016

- **Rebuild first:** a Sonnet program written from the rule text gave the builder's 2017-2023 positions on 8,793 of
  8,800 cells. The 7 others are L4f edge cells (one auction announced in December 2016, which the builder's 2017
  start does not see, and the last two closes of 2023). L4g's cells all match.
- **Result:** 215 months, **+0.179% a month, t 0.99, one-sided p 0.164**; +0.178% at double cost; +0.077% without
  the best 3 months; 130 months up; 12 of 18 years up. By year: 2000 -12.5%, 2002 -8.6%, 2008 -33.7%, 2009 +35.9%.
  Monthly gains are autocorrelated (0.25), so even this t is too high. The lead recomputed mean and t from the daily
  rows. **Fail** (p above 0.05). L4g is closed.
- **Lane L4 closes** with 5 rules scored (L4a, L4b, L4c, L4f, L4g), one frozen run, no pass. L4d and L4e stay
  unbuilt while FRED does not answer.

### Study 4 lane L2 result (run once, 2026-12-22, after commit `7cc342b6`): L2P fails on 2024-01 to 2025-11

- **Rebuild first:** a Sonnet program written from the rule text (`L2/rebuild2/rebuild_l2p.py` `1f5df8edf5fabb4e`)
  gave the builder's positions on all 15,338 cells of the scored window, hedge included (largest gap 0; the lead
  repeated the comparison). Z23 events 224 of 224, Y15 events 967 of 967.
- **Result:** 23 months, **-0.342% a month, t -1.27, one-sided p 0.89**; -0.579% at double cost; -0.638% without the
  best 3 months; 9 months up; 2024 -6.4%, 2025 -1.5%. **Fail.** L2P is closed, and with it the no-news reversal
  line (Z23, Y15, Y12), under the stated limits: Y12 on about 60% of its names, 274 of 300 eligible names in common
  with the stored rule, a universe of names still listed.

### Study 4 lane L1 frozen result (run once, 2026-12-22, after commits `82894309` and `3e8efa23`): K3 and K5b fail on 2024-01 to 2025-11

- **Rebuild first:** a Sonnet program written from the rule text (`L1/rebuild/rebuild.py` `0e16ed92d3c3c04a`) gave the
  builder's positions on all 34,927 cells of each variant, hedge included (largest gap 0; the lead repeated the
  comparison). The first rebuild agent hung on a permission prompt and was stopped by its task id; this is the second.
  Inputs, positions and programs had the committed hashes at the run.

| Rule | Months | Mean a month | t | One-sided p | Double cost | Without best 3 | Months up | 2024 | 2025 (to Nov) | Worst with one name removed |
|---|---|---|---|---|---|---|---|---|---|---|
| K3 | 23 | -0.115% | -0.32 | 0.624 | -0.214% | -0.520% | 10 | -2.35% | -0.30% | -0.165% (BE) |
| K5b | 23 | -0.052% | -0.18 | 0.571 | -0.150% | -0.378% | 10 | -1.31% | +0.11% | -0.098% (UNH) |

- **Both fail** every part of the bar. The lead recomputed mean, t and the yearly sums from the daily rows. K3 and K5b
  are closed. Their +1.13% and +0.75% a month on 2021-2023 did not carry to fresh years, on a universe of names still
  listed and with the two stated input changes (eligibility on 274 of 300 names, implied volatility from the Theta
  store).

## Study 4: closing count (2026-12-22)

- **Lanes:** L1 K3 and K5b: frozen fail. L2 pooled no-news reversal: frozen fail. L3 S09 volume surge: frozen fail on
  1999-2016. L4: five rules scored, one sent on (L4g), frozen fail; two not built because FRED does not answer.
- **Count:** 7 new rules scored (L4a, L4b, L4c, L4f, L4g, S09 and L2P on fresh years) plus the committed K3 and K5b
  run; 5 frozen runs over 6 rules; **no pass**. At a 5% bar luck alone gives 0.3 passes in 6.
- **All studies:** 765 logged rules, no proven lead. Every candidate that looked good on 2017-2023 failed on years it
  had not seen.
- **Left open:** L4d (currency carry) and L4e (release days) need FRED. D: folders of this study
  (`/mnt/d/Storage/projects/dskit/raw/{k3-2024-2025-bars,elig-names-2024-2025-bars,l4-free-public}` and
  `/mnt/d/Storage/projects/dskit/runs/discovery-study-4/v20261221`) are not in the storage catalog, whose register
  command derives a C: path. 2024-2025 was read for K3, K5b and L2P only; 2026 was never read.

## Study 4 reopened: round 3, the owner's word of 2026-12-22 (nothing scored)

After the closing count the owner asked what else could be looped on and answered "Do all with an opus swarm" to three
options. What the lead does with each:

- **B, the two unbuilt rules (L4d currency carry, L4e release days):** read as the owner's yes to a free public source
  other than FRED, on the terms of the earlier yes (keyless, 1993-01-01 to 2023-12-31, under 1 GiB, on D:, nothing
  personal sent). FRED is tried first. Substitutes are official primary sources only (Federal Reserve Board H.10 for
  spot rates, the OECD's data service for the 3-month rates, the Bureau of Labor Statistics for release dates), named in
  `L4/RULES3.md` before any value is fetched. Nothing else of either rule changes; the "no other source is substituted"
  line of `RULES2.md` is lifted by the owner's word, not by the lead.
- **C, new ideas (lane L5):** six new rules with a named payer, built blind on 2017-2023 from data on disk, no download.
  Bar fixed now: positive at double cost, positive without the best 3 months, and t >= 2.0 on 2017-2023 sends a rule to
  one frozen run on years the owner would have to open. Every rule scored is counted.
- **A, the option mispricing study: not started.** The lead's description of it was wrong: its 94-name check finished on
  2026-12-02 and the stage was wrapped on 2026-12-05 in another session's lane. Option selling is also a stopped line
  of this log. It is reopened only on the owner's explicit word, and the owner is told so.
- **Agents:** still two at once (the standing limit); "swarm" is not read as lifting it. Workflow `wf_69bd11cd-08e`.

## Study 4 round 3: handbacks and the lead's choices, fixed on 2026-12-22 before any score

Two blind Opus builders (workflow `wf_69bd11cd-08e`). No return of any rule below has been computed by anyone.

**Lane L4 (carry and release days).** FRED still does not answer (4 tries).

- **L4e (release days): NOT BUILDABLE, 0 tries.** bls.gov answered HTTP 403 to all four requests; the builder did not send
  contact details or change headers. Closed unless the owner supplies the release dates or another route.
- **L4d (currency carry): built as fixed in `RULES2.md`**, sources named in `L4/RULES3.md` `1755e7d9357ca69a` before any
  value was fetched: Federal Reserve Board H.10 daily rates (spot; score only) and the OECD's own IR3TIB monthly rates
  (positions). Files on D: `raw/l4-free-public/v20261222/round3`: H.10 `871685b46385fbc0`, German mark `0f3dd2d305877204`,
  OECD `67e118fe24339a93` (10 MB in all). Programs: `dl5.py` `dd0c0f80a1b69a1f`, `l4c.py` `81ee806f96b5c6ff`,
  `check5.py` `3ba6f29e523aacdc`; positions `3816a83920cfc3dc`.
- **Lead's check from raw rows:** L4d weights rebuilt from the OECD file by a separate script: 84 month-ends, 81 held, 0
  differ; 13 weight-change sessions, all on month-ends. The OECD's USA series has no 2020-04 value, so the 2020-06-30
  month-end holds nothing (no imputation). Accepted as built; it is a source difference from FRED, found by the data
  checks and not before them.
- **L4d bar (round 1, unchanged):** positive at double cost and t >= 1.0 on 2017-2023 sends it to one frozen run. That
  run would cover 2002-06 to 2016-12 only (OECD's Japan series starts 2002-04, Switzerland 1999-07), fixed now, so the
  1999 euro splice day does not arise. Holm with L4g already run (p 0.164): L4d would need p <= 0.025.

**Lane L5 (new ideas): five rules, not six** (the builder found no sixth that was new and buildable). Rule text
`L5/RULES.md` `316b78594f1a7773`, fixed before any input value was read; program `l5.py` `3dfc1aee9573fb61`;
`check5.py` `167e9422a731f759`; positions `4c61708a0f8e555c`. Engine of study 2 imported unchanged and hash-pinned.

| Rule | What it does | Payer | Positions on 2017-2023 (lead's recount) |
|---|---|---|---|
| TY1 | Late December: long the year's worst fifth, short the best fifth, to mid-January, hedged | tax-loss sellers and gain deferrers | 90 sessions, 13 months, 87-115 names |
| LK1 | Short a new listing for a week either side of day 180, hedged | insiders released from lock-up | 53 sessions, 6 names, 6 months |
| VT1 | SPY long or short on the known roll-off of the 21-day volatility window | volatility-target funds | 391 long, 361 short sessions, 82 months |
| BB1 | Short weeks 6 to 2.5 before a predicted report, long weeks 1 to 6 after, hedged | sellers in buyback blackouts | 1,079 sessions, median 112 names, 70 months |
| DV1 | Short a regular payer for 126 sessions after a missed dividend, hedged | dividend-mandate holders | 572 sessions, 24 names (20 flagged in 2020), 30 months |

- **Lead's recount** from `positions.parquet` equals the handback on every figure above; no doubtful name is held; cut
  check at 2021-06-30 identical before the cut. The program was read line by line: no later data enters a weight.
- **Lead's choices:** all five are scored as fixed, LK1 and DV1 included although thin, so that they count as tries.
  Bar (fixed at the opening of round 3): positive at double cost, positive without the best 3 months, t >= 2.0.
  A pass goes to one frozen run after a Sonnet rebuild: VT1 on 1993-2016 (already open for frozen tests); the others
  need the owner's yes for their years, with the survivor-only bars and the eligibility deviation stated first.
- **Tries this round:** 6 (L4d, TY1, LK1, VT1, BB1, DV1). At 6 tries luck alone gives about 0.14 rules with t >= 2.0.
- **Slips reported by the builders:** the RAM-freeing script was not run (the classifier refused it; jobs declared 1 GiB
  or less and were admitted); `dl5.py` was edited between runs (final hash above); the H.10 package and two German mark
  pages were fetched whole and cut by date text before parsing; L5 ran two small reads outside the guard and wrote extra
  inventory and log files; the engine's alarm list parses a whole metadata file (no prices). New D: folders
  (`round3`, `round3-fred-try`) are not in the storage catalog.

## Study 4 round 3: results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `76e00429`)

Daily rows: `L5/score/<rule>_daily.parquet` and `L4/score3/l4d_daily_2017_2023.parquet`. Unit: the calendar month from
the first position; months without a position count as 0. One-sided p by 200,000 sign flips. Gains in % a month.

| Rule | Months (with a position) | Gain | t | p | At double cost | Without best 3 | Years up | Verdict |
|---|---|---|---|---|---|---|---|---|
| TY1 turn-of-year losers | 73 (13) | +0.058 | 0.85 | 0.229 | +0.047 | -0.030 | 4 of 7 | FAIL |
| LK1 lock-up expiry | 46 (6) | -0.017 | -0.26 | 0.594 | -0.018 | -0.074 | 1 of 4 | FAIL |
| VT1 volatility-window roll-off | 83 (82) | +0.184 | 0.64 | 0.265 | +0.163 | -0.118 | 3 of 7 | FAIL |
| BB1 buyback blackout | 70 (70) | -0.031 | -0.22 | 0.585 | -0.277 | -0.165 | 3 of 6 | FAIL |
| DV1 dividend omission | 62 (30) | -0.286 | -0.87 | 0.800 | -0.297 | -0.545 | 2 of 6 | FAIL |
| L4d currency carry | 81 (81) | +0.027 | 0.14 | 0.446 | +0.024 | -0.121 | 3 of 7 | FAIL (bar t >= 1.0) |

- No rule reaches its bar, so no frozen run and no rebuild is ordered. VT1's gain is one year (2020: +21.8% of its
  +15.3% total); DV1 lost 25% in 2020, shorting the names that cut dividends at the bottom.
- L4e (release days) stays unbuilt: FRED does not answer and the Bureau of Labor Statistics refuses automated requests.
- **Count:** study 4 has now scored 13 new rules plus the K3/K5b run, 5 frozen runs, no pass. All studies: 771 logged
  rules, no proven lead. Round 3 is closed; the loop is stopped.

## Study 4 round 4: option selling reopened on the owner's word (2026-12-22; nothing scored)

The owner answered "Yes" to "reopen option selling as a new lane in this study". So the stopped line is open again for
one lane, L6, and nothing else changes.

- **L6, rule OS1:** sell the option cells the option mispricing study flagged as overpriced (1,959 sell cells in 428
  securities, chosen on 2017-2022 at a false discovery rate of 10%; main `bd9b5e0d`, research note of 2026-12-05), as
  one tradeable rule with a fixed sizing and capital rule, which that study did not have. That study's files are read
  only; nothing of it is changed.
- **What is known before the build:** it is a short-tail trade. The COVID window took back about 59% of what was earned
  outside it; 48% of flagged cells never had a losing expiry in the selection window; 2023 was already used as a sign
  check (80% kept the sign), so 2023 is a development year here, not a fresh one.
- **Bar, fixed now:** on 2023, mean monthly gain on capital above 0 at double cost, above 0 without the best 3 months,
  t >= 2.0; and the same sizing rule applied to February-March 2020 must not lose more than 12 months of the 2023 mean
  gain. A pass goes, after a Sonnet rebuild, to one frozen run on 2024-01 to 2025-11, which needs the owner's yes.
- **Builder:** one blind Opus agent (workflow `study4-round4-option-selling`); the lead scores. Counted as 1 try.

## Study 4 round 4, lane L6: rule OS1 fixed and built blind; lead's choices before the score (2026-12-22)

Rule text `L6/RULES.md` `6c903baaa1521d8d`, written before any 2023 quote was read; program `os1.py`
`6889e892cd97f5ec`; bets `bets_2023.parquet` `88fbda128a9b6dc5`, `bets_stress.parquet` `66b67f6feebdc7b8`
(evidence root `discovery-study-4/v20261221/L6`). No return of OS1 has been computed by anyone.

- **OS1 in short:** the 1,959 flagged sell cells less the 26 of 8 doubtful names: 1,933 cells in 420 securities. One bet
  per security, side and expiry, on the first session a flagged cell has a tradable contract (8 to 60 days to expiry);
  the strike nearest the bin centre is sold at the bid and held to expiry, settled at intrinsic value from the close.
  $100,000 of notional a bet on fixed capital of $40 million; capital in force is a regulation-T style requirement set
  at entry; caps of 10 open bets a name, 500 an expiry date, and total requirement within capital. Fee $0.65 a contract,
  5 bp on assigned shares; double cost gives up a further half-spread and doubles both. Every open bet is marked at mid at
  each month end, so a loss shows in the month the market moved. Gains in % of the $40 million, over cash.
- **Counts (lead's recount from the bet lists equals the handback):** 2023: 15,833 candidate bets, 15,205 sold in 364
  names (8,908 calls, 6,297 puts), 609 refused by the name cap, 19 too dear for one contract; capital in force at most
  36% of capital. Stress window 2020-01 to 2020-06: 4,584 sold in 310 names, capital in force at most 20%.
- **Lead's checks:** contracts and capital recomputed for every sold bet (0 differ); no bet is in the money at entry, none
  has a zero bid, none is duplicated; at most 10 open a name; 334 entry quotes compared with the raw chain, 0 differ; no
  doubtful name; nothing dated after 2023-12-29. Builder's cut check at 2023-06-30 identical on 13,334 bets; its loader
  reproduces the earlier study's own bets on two selection ranges (4,158 of 4,158 and 6,481 of 6,481). Program read line
  by line: an entry uses that session's quotes and the fixed flag list only; closes at expiry enter only the score.
- **One change to the bar, made stricter before the score:** the 2020 book under the same rule is about half the size of
  the 2023 book (median capital in force 14.7% against 29.7% of capital), so its loss in % of capital understates the
  risk of the 2023 book. Binding test, fixed now: the February-March 2020 loss **multiplied by 29.7 / 14.7** must not
  exceed 12 months of the 2023 mean gain. The unscaled figure is reported beside it. Base cost on both sides.
- **Known weaknesses, stated before the score:** 2023 is a development year (the earlier study used it as a sign check);
  the 2020 months are inside the sample that chose the flags; margin is not re-marked daily; early assignment is not
  modelled; a takeover settles at the last close.
- **A frozen run on 2024-2025 is not buildable from disk:** option quotes exist for 173 of the 420 names and expiry
  closes for 351; the entry rows would have to be rebuilt. If OS1 passes, the owner is asked before anything is read.
- **Slips reported by the builder:** a `head` of the flag file showed the earlier study's 2023 sign-check values for two
  cells before the rules were written (later reads left those columns out); one `python3 -c`; its data check loads expiry
  closes to count gaps without printing them; scratch scripts outside the lane folder.

- **OS1 score program, one word changed before any score (2026-12-22):** the first score run stopped at the join of bets to
  expiry closes with "merge keys are not unique", before any gain was computed and with no score file written: a call
  and a put of one security and expiry can enter on the same session, so the join is many bets to one row, not one to
  one. `validate="one_to_one"` became `validate="many_to_one"` on that line; nothing else. Program now
  `os1.py` `17dcc9781c58bcd9`; the builder's file is kept as `os1_as_built_6889e892.py`. Bet lists unchanged.

## Study 4 round 4: OS1 result on 2023 (scored once by the lead, 2026-12-22, after commit `0e81f203`)

Files: `L6/scored_bets_2023.parquet`, `scored_bet_months_2023.parquet`, `scored_months_2023.csv` and the same for the
stress window. Gains in % of the $40 million capital, over cash, months marked at mid.

| | Gain a month | t | At double cost | Without best 3 | Verdict |
|---|---|---|---|---|---|
| OS1, 2023 (12 months) | -0.332 | -0.72 | -0.764 | -0.933 | FAIL |

- **By month (base cost):** -1.38, +0.87, +0.27, +0.83, -0.54, -1.29, -2.78, +2.71, +0.24, +0.72, -0.97, -2.66.
- **Lead's recomputation from the per-bet rows:** every bet's final result recomputed (largest gap 0). The 15,205 bets
  expiring in 2023 lost 4.35% of capital in all. Sold calls lost $2.00 million (premium $3.69 million, paid out $5.37
  million; 4.3% finished in the money); sold puts made $0.26 million. Mean result per option -0.08% of spot. Worst
  names: TGTX, UPST, OPEN, DG, NCLH. The loss is the 2023 rally running over sold calls, with single-name jumps.
- **Stress line (not reached, reported):** February-March 2020 lost 0.39% of capital (1.04% at double cost), 0.79% when
  scaled to the 2023 book. With a negative 2023 mean the stress test fails as well.
- **Why this differs from the earlier study's +0.14% of spot for 2023:** that figure is a mean over every quote row of
  the confirmed cells; OS1 takes one bet per security, side and expiry at the first tradable session, sizes by notional,
  caps names and pays fees. The flags are a statement about average mispricing, not a sized book.
- No frozen run is asked for. Option selling is closed again. **Count:** study 4 has scored 14 new rules plus the
  K3/K5b run; all studies 772 logged rules, no proven lead. Round 4 closed; the loop is stopped.

# Study 5 (session `discovery-study-5`, lead Claude Fable 5.2, from 2026-12-22)

The owner's words: "exhaustively search within any other leads". Find leads that are not among the 772 rules above, family
by family, until no unlogged family is left or six rounds are done. Evidence:
`/home/russell/data/dskit/runs/discovery-study-5/v20261222` (`dskit:runs:discovery-study-5:v20261222`). Nothing below is scored yet.

- **Years:** 2017-01-01 to 2023-12-31 only. No other year is read; openings granted to earlier studies do not carry over.
  A frozen test on any other year needs the owner's yes, asked once per test, after the rule is committed and rebuilt.
- **Bar, fixed now:** unit the calendar month; mean monthly gain over the benchmark after costs above 0; one-sided p of
  0.10 or less by 200,000 sign flips; above 0 at double cost; above 0 without its best 3 months. A rule that clears all
  four is a lead only after a Sonnet rebuild from the rule text gives the same positions.
- **Luck:** one worthless rule in ten clears the p part alone. Each report gives the tries and that number.
- **Work:** Opus builders in workflows, blind (positions and counts only); the lead scores after the commit that fixes the
  rules and program hashes is on main. Engine of study 2, copied unchanged: `eng.py` `74ab06eed751b19e`, `common.py`
  `b4f639b53976ef37`, `book.py` `b3499ef274daae33`. Costs and benchmarks are those of batches 2 and 3 unless stated.
- **Not repeated:** every rule logged above.

## Study 5: idea families the data on disk can support (listed 2026-12-22, before any work)

| Family | Data | Logged already | State |
|---|---|---|---|
| Index timing on volatility, rate, dollar, oil and policy states | Cboe indices, FRED files | T, A (22 states by 4 markets), M08, M09, follow-up 1 | closed |
| Index calendar: month turn, weekend, holiday, expiry week, Fed day, winter | fund bars | 2, 4, T17-T20, T26, K01-K08, W19, VT1 | closed |
| Stock rankings on price, volume, volatility | 598 daily stocks | S, C, D, E, F, G, K1-K3, TY1 | closed |
| Stock rankings on option prices, volume, open interest | option panel, Theta store | 8, 9, O, H, I, P3, Y13, Y18 | closed |
| Pairs, baskets, graphs, networks, mixed-integer books, blends | the same | 10, M, Q, Y, Z, W, K4-K6, follow-ups 1-2 | closed |
| Dividends and predicted report days | dividend field, option prices | 5, 6, D1, E2, X1, Z01-Z06, W25, DV1, BB1, Q19, Q20, Y12, EV1 | closed |
| Fund option structures, option selling, boxes | SPY, QQQ, IWM, SPX chains | 1, X, J, W1, F1, C1a, M1, I1a, Y20-Y23, Z11-Z14, W11-W18, V4, OS1 and the closed tests | closed |
| Treasury trend, curve, month end, auctions; currency carry; high yield | yields, auctions, H.10, OECD, VWEHX | R05-R09, T5, Z17, L4a-L4g | closed |
| Expiry-week pinning and hedging flows in stocks | Theta open interest | 8, Z24, Z25, W22 | closed |
| **U1 Credit and funding stress as a state** (high-yield, investment-grade and CCC spreads, financial-conditions indices, TED, SOFR against fed funds), timing funds, Treasuries and the high-yield fund, and followed into credit-sensitive stocks | FRED files on disk, VWEHX | only the commercial-paper spread (T16, A149-A156, B37-B38) | open |
| **U2 The Fed-meeting cycle beyond the meeting day** (weeks of the cycle, drift after the decision, in stocks and Treasuries) | meeting dates of batch 1 | 4 and F1a hold the day itself only | open |
| **U3 Dates known by rule** (Russell reconstitution, quarterly index rebalance and triple witching, quarter-end in Treasuries, weekday patterns across stocks) | bars, yields | none (T20 holds expiry week in SPY) | open |
| **U4 Option returns in single stocks, bought not sold** (straddle momentum and reversal, volatility run-up before a predicted report) | Theta store, about 213 names | V4 ranks cheapness; EV1 sells through the report | open |
| **U5 Trades at the open** (follow or fade the overnight gap to the close, stocks and funds) | open prices | W19 holds every day; C22, C23, S26, Y14 rank monthly | open |
| **U6 Currencies beyond carry** (trend, reversal, dollar states) | H.10 daily rates on D:, 2017-2023 lines only | L4d carry | open |
| **U7 Logged stock rules scaled or switched by a state** (momentum sized by its own variance, reversal sized by VIX, low-risk sized by funding stress) | as the stock rules | Q23 and Q01 only | open |
| **U8 Unused Cboe series** (VIX6M, Dow volatility VXD, silver volatility, the five single-stock volatility indices against their own stocks, Dow and S&P 100 against S&P 500) | Cboe index file | Z16 used OEX once | open |
| **U9 Thin stock facts** (share price level, splits, new listings beyond the lock-up, option trade-flow features if they cover the years) | stock file, trade-feature file | LK1 | open, data to be checked |
| Value, quality, analyst, short-interest, sector, fund-flow, futures, VIX futures, crypto before 2024 | none on disk | none | not buildable without a download |

- **Order:** round 1 U1 and U2 with U3; round 2 U4 and U5; round 3 U6 and U7; round 4 U8 and U9; rounds 5 and 6 for
  what the builders' scouts find unlogged, if anything.

## Study 5 round 1: rules fixed on 2026-12-22, before scoring

Families U1 (credit and funding stress), U2 (Fed-meeting cycle) and U3 (dates known by rule). Rule text
`round1/RULES.md` `ae306427fd152b0d`, written before any program. Two blind Opus builders (workflow `wf_4e93e5d3-0aa`).
Programs (SHA-256, first 16): `A/u1.py` `d7bc79a8562b94f3`, `B/u23.py` `33530c4cc95b9d39`, the lead's
`A/lead_filter.py` `d2621f3b415963f1` and `lead_score.py` `e85f0613da66b8de`; positions `A` `c80929824bd15939`,
`B` `50c43fcd02ccc6f8`. No return of any rule has been computed by anyone. **46 tries.**

| Rule | What is traded | Who pays |
|---|---|---|
| CA (32) | For each of four states (NFCI, adjusted NFCI, St. Louis stress index, SOFR less fed funds), each of SPY, QQQ, IWM and the 10-year Treasury, and each of two tests (against its one-year median; against its level a month ago): hold the stock fund when stress is low or falling, the Treasury when high or rising; against the same market at the same volatility | holders repricing slowly as stress eases |
| CB-NFCI-own, CB-FUND-own | Stock fifths: own the side hurt by a rise in the state, sell the side that hedges it (batch 3 B pattern) | buyers of insurance |
| CB-NFCI-fol, CB-FUND-fol | Follow last month's change in the state into the stocks that react to it | slow spread of news |
| FC1, FC2 | Hold SPY (FC2: IWM) in weeks 0, 2, 4 and 6 of the Fed-meeting cycle | buyers who wait for news that arrives between meetings |
| FC3 | SPY for 5 sessions after a decision day, in the direction of that day's move | investors slow to act on the decision |
| FC4 | The same in the 10-year Treasury, entered a session later | the same |
| FC5 | 10-year Treasury over the 3 sessions before a decision | holders shedding rate risk |
| RR1 | Long IWM, short SPY from the end of May to the Russell reconstitution close | index funds that must trade at that close |
| TW1 | Short SPY for 5 sessions after each quarterly expiration | dealers and funds unwinding expiry positions |
| ES1 | Hold SPY on sessions 10 to 30 of January, April, July and October | holders shedding risk before reports |
| DW1 | Stocks: long the calmest fifth, short the most volatile, over the weekend and Monday only | speculative buyers who sell on Mondays |
| DW2 | The reverse book over the week's last session only | the same buyers, bidding into the weekend |

- **Not buildable, 0 tries (30 rules of the text):** the four ICE credit-spread files on disk start on 2023-09-26 (70
  values; the lead's own count). So the high-yield, investment-grade and CCC-less-BB states, their stock rules and both
  high-yield fund rules (CH) have nothing to trade before October 2023. No other source is substituted; a download
  would need the owner's yes. The programs still hold them; `lead_filter.py` drops them before the score.
- **Lead's checks from raw rows:** five CA rules rebuilt from the FRED files by a separate script (0 of 1,760 sessions
  differ in each); FC1 rebuilt from the 55 decision days (0 differ); held sessions, first and last dates of FC3-FC5,
  TW1, ES1, RR1 recounted and equal to the handback; DW books 0.5 a side, entered on the week's last session (DW2 the
  session before); no doubtful name held; nothing dated outside 2017-2023. Both programs read line by line. Cut check
  at 2021-06-30: positions before May 2021 identical in both lanes (gap 0).
- **Lead's choices, fixed now:** (1) CB-FUND is scored from 2018-10-01 only: before that its 120-session windows hold
  zero changes from before SOFR existed (set to zero gain, nothing filled). (2) FC3 is kept as written: it trades at
  the decision day's close on that day's own move, which a real order could only approximate; a pass would be rebuilt
  one session later before anything else. (3) IWM has no dividends (FC2, RR1 on price returns, as before).
- **Thin by construction:** RR1 trades in 7 months, TW1 in 28. DW1 and DW2 trade a full book twice a week.
- **Luck:** of 46 worthless tries about 4.6 clear the p part; the 32 CA rules are few independent ideas (SPY, QQQ and
  IWM share each test).
- **Builders' slips, as reported:** one no-op `python -c 1`; the single-line Yahoo file and the Fed calendar page were
  read whole and cut by date in memory (a grep showed the headings of later years, no dates); the unchanged engine reads
  its three tables without date filters (their footers are inside 2017-2023); extra small files in the lane folders.

### Study 5 round 1 results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `3f60a874`)

Files: `round1/A/scored/scores.csv`, `round1/B/scores.csv` and the daily gains beside them. Gain in % a month over the
benchmark after costs; p one-sided, 200,000 sign flips on months.

| Rule | Gain a month | t | p | At double cost | Without best 3 | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| RR1 June small stocks before reconstitution | +0.081 | 1.89 | 0.008 | +0.079 | +0.009 | 7 of 7 | clears the bar; 7 events |
| CA-NFCI-IWM-chg | +0.505 | 1.43 | 0.080 | +0.503 | +0.185 | 5 of 7 | clears the bar |
| CA-NFCI-SPY-chg | +0.351 | 1.34 | 0.092 | +0.349 | +0.171 | 6 of 7 | clears the bar |
| CA-NFCI-QQQ-chg | +0.411 | 1.29 | 0.101 | +0.409 | +0.186 | 6 of 7 | fails (p) |
| CA-NFCI-T10-chg | +0.138 | 1.06 | 0.147 | +0.136 | +0.026 | 5 of 7 | fails |
| CA-ANFCI-QQQ-med | +0.380 | 1.02 | 0.156 | +0.379 | +0.101 | 5 of 7 | fails |
| The other 30 CA and CB rules | -0.48 to +0.30 | -1.43 to 0.62 | 0.27 or more | | | | fail |
| FC3 | +0.019 | 0.09 | 0.47 | +0.012 | -0.126 | 3 of 7 | fails |
| ES1 | -0.004 | -0.01 | 0.51 | | | 2 of 7 | fails |
| TW1 | -0.140 | -0.67 | 0.74 | | | 4 of 7 | fails |
| FC2 | -0.315 | -0.93 | 0.82 | | | 2 of 7 | fails |
| FC4 | -0.131 | -1.51 | 0.93 | | | 2 of 7 | fails |
| FC5 | -0.118 | -1.79 | 0.96 | | | 2 of 7 | fails |
| FC1 | -0.572 | -2.11 | 0.98 | | | 1 of 7 | fails |
| DW1 | -0.610 | -2.90 | 1.00 | -1.069 | | 0 of 7 | fails |
| DW2 | -0.745 | -3.99 | 1.00 | -1.203 | | 0 of 7 | fails |

- **Three of 46 clear the bar; luck alone gives about 4.6 on the p part.** They are two ideas: the two NFCI rules are
  one test on two markets (QQQ just misses). Nothing here is above what chance produces.
- **Lead's recomputation from raw rows** (separate script, closes and the NFCI file only): CA-NFCI-SPY-chg +0.351 and
  CA-NFCI-IWM-chg +0.505 a month, equal to the scores. RR1 by year, IWM less SPY from the end of May to the
  reconstitution close, after 2 bp: +2.63, +1.65, +0.18, +0.13, +1.46, +0.09, +0.33 (% of capital); four of the seven
  are under 0.4%.
- **What the NFCI rule is:** hold the fund when the Chicago Fed index (used 5 sessions late) is below its value 21
  sessions earlier, 56% of sessions. Its gain is risk avoided, not return added: SPY earned 0.89% a month while held
  against 1.03% always held, at 55% of the volatility; 2020 gives a third of the total. It is close in kind to the
  volatility states of batch 3, which failed on 1993-2016.
- **RR1** has seven events and no stress test; IWM has no dividends on disk (SPY's June dividend is ignored on both
  sides, which favours the short leg by about 0.3% a year, the wrong way for the rule, so it is not flattered).
- **Next for these two ideas:** a Sonnet rebuild from the rule text. If it matches, the owner is asked, once per test,
  whether to open other years for one frozen run each. No other year is read before that.
- **Closed:** the Fed-cycle weeks, the drift after and before decisions, earnings-season holding, the week after
  quarterly expiry, both weekday stock books (cost alone takes 0.46% a month), funding and stress states other than
  NFCI's change. The credit-spread states stay unbuilt for lack of data.
- **Count:** study 5 has scored 46 rules; all studies 818.

### Study 5 round 1: the Sonnet rebuild matches (2026-12-22)

A Sonnet agent rebuilt the NFCI-change position and RR1 from the rule text alone (`round1/rebuild/rebuild.py`
`c9b7dfb13c8b8560`; it did not read the builders' programs or any score). The lead's comparison of the two position
files: CA-NFCI-SPY-chg, -QQQ-chg and -IWM-chg 0 of 1,760 sessions differ (991 held, 33 changes); RR1 0 differ (125
held). So the two ideas are leads in this study's sense (bar cleared, rebuilt). A frozen run of either on other years
needs the owner's yes, asked once per test; nothing outside 2017-2023 is read before that.

## Study 5 round 2: rules fixed on 2026-12-22, before scoring

Families U4 (option returns in single stocks) and U5 (trades at the open). Rule text `round2/RULES.md`
`2ac8860094cb3319`, written before any program. Two blind Opus builders (workflow `wf_ffacee1a-8c5`). Programs
(SHA-256, first 16): `A/u4.py` `70df6ae2340d931b`, `B/u5.py` `e0f977095312f799`. No return of any rule has been
computed by anyone. **9 tries.** Round 3's rule text `round3/RULES.md` `81e894826644be62` was also written before this score.

| Rule | What is traded | Who pays |
|---|---|---|
| OM1 | Monthly: buy the fifth of stock option pairs (call and put nearest the price) whose pairs paid most over the 11 earlier cycles, sell the fifth that paid least; equal premium, held to expiry | option sellers slow to reprice stocks whose options keep paying |
| OM2 | The same on last cycle's payoff, reversed (buy the worst, sell the best) | option buyers chasing last month's payoff |
| OM3 | OM1's bought fifth alone | as OM1 |
| ER1 | Buy a stock's straddle 10 sessions before its predicted report day, sell it 2 sessions before; 1% of capital each, at most 30 open | buyers who bid options up as a report nears |
| ER1h | ER1 with the delta hedged in shares daily | the same |
| OC1 | Stocks: buy the fifth with the best daytime returns last month and short the worst, each day from open to close | day traders leaning one way |
| OC2 | The same on overnight returns, held from each close to the next open | overnight holders |
| GP1 | Stocks: each day buy the fifth that gapped down most and short the fifth that gapped up most, open to close | sellers in a hurry at the open |
| GF1 | SPY, QQQ, IWM: fade an opening gap beyond half its usual size, open to close | the same |

- **Counts (lead's recount from the files equals the handbacks):** OM1 7,140 pairs in 72 cycles (first expiry
  2018-01-19), OM2 8,672 in 82, OM3 3,600 in 72; about 52 names a side; cost a median 2.7% to 2.9% of premium a side.
  ER1 2,783 trades in 209 names from 2018-02 (Theta store, same-strike straddles; 574 turned away by the cap; cost a
  median 3.2% of premium each way). OC1, OC2 and GP1 182,592 round trips each, about 54 names a side on 1,740
  sessions; GF1 3,083 fund round trips.
- **Lead's checks:** GF1's SPY leg rebuilt from raw bars by a separate script (436 long and 605 short sessions, 0
  differ); no doubtful name in any file; no date outside 2017-2023; both score paths read line by line. Cut checks at
  2021-06-30 identical (gap 0).
- **Stated before the score:** (1) the option pairs are strangles around the price, as in V4, because the 598-stock
  table holds out-of-the-money options only. (2) ER1's report days are predictions from option prices a year earlier
  (study 2 found under half land within 5 sessions), so some trades hold through a report and some miss it. (3) GP1
  and GF1 trade at the opening print that defines the gap; a pass is a reason for a test on minute data, not a lead.
  (4) 132 of 669 names have no open price, so the open-traded books rank about 270 names. (5) The three daily stock
  books pay 0.2% of capital a day in costs at the base rate, about 4% a month: cost is the test.
- **Luck:** of 9 worthless tries about 0.9 clear the p part.
- **Builders' slips, as reported:** one extraction peaked at 2.12 GiB of RAM (limit 2); one `du` on the Theta folder;
  parquet footer dates reaching 2025 printed (no row read); one empty stdin python call; scratch scripts outside the
  lane folder; one own probe file deleted.

### Study 5 round 2 results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `0c4eaf83`): all nine fail

Files: `round2/A/scores.csv`, `round2/B/scores.csv`. Gain in % of capital a month over cash after costs.

| Rule | Gain a month | t | p | At double cost | Before costs | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| OM3 bought option pairs with momentum | +0.028 | 0.20 | 0.45 | -0.044 | +0.101 | 4 of 6 | fails |
| OM2 option reversal | -0.113 | -1.97 | 0.97 | -0.278 | +0.052 | 1 of 7 | fails |
| OM1 option momentum | -0.181 | -2.61 | 1.00 | -0.336 | -0.026 | 1 of 6 | fails |
| GF1 fade fund gaps | -0.202 | -0.52 | 0.69 | -0.326 | -0.079 | 2 of 7 | fails |
| GP1 fade stock gaps | -1.692 | -6.42 | 1.00 | -3.788 | +0.404 | 0 of 7 | fails |
| OC2 overnight winners overnight | -1.833 | -11.57 | 1.00 | -3.929 | +0.264 | 0 of 7 | fails |
| OC1 daytime winners in the day | -1.871 | -9.30 | 1.00 | -3.967 | +0.226 | 0 of 7 | fails |
| ER1 straddle before a report | -3.385 | -6.32 | 1.00 | -7.479 | +0.709 | 0 of 6 | fails |
| ER1h the same, hedged | -4.115 | -10.02 | 1.00 | -8.573 | +0.342 | 0 of 6 | fails |

- **None of 9 clears the bar** (luck gives about 0.9). Every one is a cost result: the three daily stock books earn
  0.2% to 0.4% a month before costs and pay 2.1%; the pre-report straddle gains 1.85% of premium a trade at mid and
  pays 10.4% of premium for the round trip.
- **Lead's recomputation from the rows:** ER1 from its 2,781 trade rows: +0.725% a month at mid, 4.09% in costs, net
  -3.37% (the score adds forgone cash). GF1 from raw fund bars: -0.202%, equal to the score.
- **Option momentum does not exist here even before costs** (OM1 -0.03% a month at mid).
- **Closed:** option-return momentum and reversal, the bought run-up before a report, daytime and overnight
  persistence, gap fades in stocks and funds. A version of the open-traded rules with a tenth of the cost would still lose.
- **Count:** study 5 has scored 55 rules; all studies 827.

## Study 5 round 3: rules fixed on 2026-12-22, before scoring

Families U6 (currencies beyond carry) and U7 (logged stock rules scaled or switched by a state). Rule text
`round3/RULES.md` `81e894826644be62`, written before round 2 was scored. Two blind Opus builders (workflow
`wf_b2154e8c-6fc`). Programs: `A/u6.py` `a2090ef4c4192b99`, `B/u7.py` `9e9f9fc6231638bb`. No return of any rule has
been computed by anyone. **8 tries.** Round 4's rule text `round4/RULES.md` `324ab4ce2cc8783f` was written before this score.

| Rule | What is traded | Who pays |
|---|---|---|
| FX1 | Nine currencies against the dollar, each long or short by the sign of its 12-month move | slow central-bank and hedger flows |
| FX2 | Long the 3 strongest over 3 months, short the 3 weakest | investors slow to follow relative news |
| FX3 | Long the 3 weakest over 1 month, short the 3 strongest | hurried month-end hedgers |
| FX4 | Long yen and franc, short Australian and New Zealand dollars when VIX is above VIX3M; the reverse otherwise | carry traders forced out in a panic |
| VM1 | Momentum (S01) sized to 12% volatility from its own last 126 sessions, at most twice | momentum holders who must cut after volatile months |
| VM2 | Monthly reversal (S02) sized by VIX over its one-year median, at most twice | liquidity takers when dealers are short of capacity |
| VM3 | Low beta (S06) held only when the Chicago Fed index is below its one-year median | buyers who cannot borrow |
| VM4 | Momentum (S01) held only when SPY's last 252 sessions were positive | slow reaction, minus the rebound after a fall |

- **Accounting:** currencies as L4d of study 4 (H.10 spot, OECD 3-month rate gap two months late, 2 bp a side, loaders
  copied from `l4c.py`); stock books through the engine's `sbook`, the scale applied to the whole book at the monthly
  rebalance. The unscaled S01, S02 and S06 are written as references only (logged rules, not counted).
- **Counts (lead's recount):** FX1 from 2018-01-31, FX2 to FX4 from spring 2017; no book at 2020-06-30 (the OECD's US
  rate has no April 2020 value) nor, for FX1 to FX3, at 2021-12-31 (no H.10 value); FX4 is in its panic state on 138
  of 1,677 sessions. VM1 holds from 2018-09 (scale 0.45 to 2, median 0.90), VM2 from 2017-11 (0.64 to 2), VM3 in 35
  months, VM4 in 57; about 60 names a side.
- **Lead's checks:** FX4's yen leg rebuilt from the raw Cboe file (1,677 of 1,677 sessions agree); stock books sum to
  0.5 a side times the scale; no doubtful name; nothing dated outside 2017-2023. Cut checks identical (gap 0).
- **Luck:** of 8 worthless tries about 0.8 clear the p part.
- **Builders' slips, as reported:** none of substance (an unused shell variable; one pandas warning fixed).

### Study 5 round 3 results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `74c8e89a`): all eight fail

Files: `round3/A/scores.csv`, `round3/B/scores.csv`. Gain in % a month over cash after costs.

| Rule | Gain a month | t | p | At double cost | Without best 3 | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| VM4 momentum, off after a market fall | +0.298 | 0.90 | 0.19 | +0.252 | -0.062 | 3 of 6 | fails |
| VM1 momentum at constant risk | +0.184 | 0.41 | 0.34 | +0.122 | -0.337 | 2 of 6 | fails |
| FX4 flight to safety | +0.013 | 0.11 | 0.46 | -0.026 | -0.074 | 5 of 7 | fails |
| FX3 currency reversal | +0.008 | 0.07 | 0.47 | -0.018 | -0.077 | 4 of 7 | fails |
| FX1 currency trend | -0.021 | -0.10 | 0.54 | -0.028 | -0.202 | 3 of 6 | fails |
| VM3 low beta when funding is easy | -0.064 | -0.23 | 0.59 | -0.095 | -0.280 | 2 of 7 | fails |
| VM2 reversal sized by VIX | -0.320 | -0.83 | 0.79 | -0.438 | -0.642 | 4 of 7 | fails |
| FX2 currency relative strength | -0.282 | -2.76 | 1.00 | -0.299 | -0.372 | 0 of 7 | fails |

- **None of 8 clears the bar** (luck gives about 0.8).
- **Lead's check against earlier rows:** the unscaled reference books reproduce the logged batch 2 results (S01 +0.166
  against +0.17, S02 -0.131 against -0.13), so the engine and the books are the same ones. Scaling changed little:
  plain momentum +0.17, at constant risk +0.18, switched off after a market fall +0.30, none near the bar.
- **FX2 loses in all seven years** (-0.28% a month, t -2.76, -0.27% before costs). Its reverse is not scored: the sign
  would come from this result, and a 3-month currency reversal has no payer we could name beforehand.
- **Not independently rebuilt from the raw currency file:** the lead's check of lane A is positions against the Cboe
  file (FX4) and the builder's line-by-line accounting, which is L4d's; all four fail, so no rebuild was spent.
- **Closed:** currency trend, relative strength, reversal and the flight-to-safety switch; momentum, reversal and low
  beta scaled or switched by a state.
- **Count:** study 5 has scored 63 rules; all studies 835.

## Study 5 round 4: rules fixed on 2026-12-22, before scoring

Families U8 (Cboe series never used) and U9 (thin stock facts). Rule text `round4/RULES.md` `324ab4ce2cc8783f`,
written before round 3 was scored. Two blind Opus builders (workflow `wf_6c5c6762-83d`). Programs: `A/u8.py`
`0d74ed6608498d41`, `B/u9.py` `83466e4efb5174eb`. No return of any rule has been computed by anyone. **12 tries.**

| Rule | What is traded | Who pays |
|---|---|---|
| CS-TERM-SPY, -T10 | Hold SPY when VIX6M over VIX3M is above its one-year median; the 10-year Treasury when below; against the same market at the same volatility | sellers in fear |
| CS-DOW-SPY, -T10 | The same on Dow volatility (VXD) over VIX | the same |
| CS-SLV-SPY, -T10 | Hold SPY when silver volatility is below its one-year median; the Treasury when above (the series ends 2022-02-11) | the same |
| DJ1 | Dow against the S&P 500 (index price returns), in the direction of the past year, monthly | late trend followers between large-stock styles |
| OE1 | The same for the S&P 100 | the same |
| VX1 | Of AAPL, AMZN, GOOGL, GS, IBM: hold those whose own Cboe volatility index is above its one-year median, hedged | frightened sellers of one name |
| PR1 | Stocks with an unadjusted price (Theta names): long the highest-priced fifth, short the lowest, hedged | buyers who prefer cheap-looking shares |
| SP1 | Long a stock for 60 sessions after a forward split, hedged | investors slow to price what a split signals |
| NL1 | Short a new listing from session 190 to 500 after its first row, hedged | buyers of new issues at optimistic prices |

- **Not buildable, 0 tries:** OF1 (option trade flow). The trade-feature file holds no line dated 2017-2023; none was parsed.
- **Counts (lead's recount):** CS rules hold 518 to 899 sessions; DJ1 and OE1 trade from 2018-01-31 (8 and 11
  changes); VX1 holds 1 to 5 names in 55 months. PR1 about 30 names a side of about 150 ranked (152 ever held). SP1 21
  events in 19 names, at most 5 open. NL1 69 names shorted of 115 new ones (46 turned away by the cap), 17 open at the median.
- **Lead's checks:** CS-TERM-SPY and CS-DOW-T10 rebuilt from the raw Cboe file (0 of 1,760 sessions differ); side sums
  and date ranges recounted; no doubtful name; cut checks identical (gap 0).
- **Stated before the score, kept as built:** (1) three of SP1's 21 events are not splits but one-day mismatches
  between the two price sources on crash days (PCG 2019-01-24, EQT 2020-03-09, CCL 2020-03-13); a pass would be rebuilt
  without them before anything else. One real split is missed (GEO 2017) and every split of a name without a Theta
  price (NVDA). (2) About 29 of NL1's 115 "new listings" are blank-cheque shells, spin-offs or renamed tickers, not
  first offerings; only survivors are on disk. (3) VX1 adds the dividend field to closes as earlier total-return rules did.
  (4) DJ1 and OE1 trade index levels, not funds: no dividends on either side and no fund exists on disk to trade them.
- **Luck:** of 12 worthless tries about 1.2 clear the p part.
- **Builders' slips, as reported:** one program edited between blind runs (final hash above); a folder listing showed
  that round 2 score files exist (not opened); the unchanged engine reads its tables without date filters.

### Study 5 round 4 results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `a521d74c`): all twelve fail

Files: `round4/A/scores.csv`, `round4/B/scores.csv`. Gain in % a month over the benchmark after costs.

| Rule | Gain a month | t | p | At double cost | Without best 3 | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| CS-SLV-T10 | +0.131 | 0.96 | 0.17 | +0.125 | +0.022 | 4 of 7 | fails |
| CS-TERM-T10 | +0.106 | 0.88 | 0.19 | +0.098 | +0.008 | 5 of 7 | fails |
| SP1 after a split | +0.097 | 0.68 | 0.26 | +0.092 | -0.078 | 4 of 7 | fails |
| CS-TERM-SPY | +0.161 | 0.63 | 0.26 | +0.152 | -0.015 | 5 of 7 | fails |
| DJ1 Dow against S&P 500 | +0.088 | 0.47 | 0.32 | +0.086 | -0.074 | 4 of 6 | fails |
| CS-DOW-SPY | +0.110 | 0.37 | 0.36 | +0.095 | -0.128 | 5 of 7 | fails |
| CS-SLV-SPY | +0.041 | 0.17 | 0.44 | +0.036 | -0.122 | 4 of 7 | fails |
| PR1 share price level | -0.137 | -0.37 | 0.64 | -0.172 | -0.441 | 4 of 7 | fails |
| CS-DOW-T10 | -0.065 | -0.46 | 0.68 | -0.081 | -0.179 | 3 of 6 | fails |
| VX1 five stocks by own volatility index | -0.174 | -0.51 | 0.69 | -0.218 | -0.413 | 2 of 7 | fails |
| OE1 S&P 100 against S&P 500 | -0.068 | -0.83 | 0.79 | -0.071 | -0.161 | 2 of 6 | fails |
| NL1 short new listings | -1.485 | -1.56 | 0.94 | -1.523 | -2.159 | 3 of 6 | fails |

- **None of 12 clears the bar** (luck gives about 1.2). The lead recomputed CS-TERM-SPY from raw closes and the Cboe
  file by a separate script: +0.161% a month on 75 months, equal to the score.
- **Closed:** the last unused Cboe series as states, Dow and S&P 100 against the S&P 500, the five single-stock
  volatility indices, share price level, splits and the long-run short of new listings. Option trade flow has no data.
- **Count:** study 5 has scored 75 rules; all studies 847. The open families of the opening list (U1 to U9) are all
  worked through; rounds 5 and 6 depend on what a scout finds that is both new and buildable.

## Study 5 round 5: rules fixed on 2026-12-22, before scoring

An Opus scout read the whole log and the data layout (no rows, no results) and found five candidates that are new
and buildable, each with a stated prior of 10% or less; its judgement: "close to nothing left". Four are taken; the
fifth (month-end currency hedging, FM1) is Z17's signal carried to another market and is dropped as a repeat. Rule
text `round5/RULES.md` `f7c88a4ca81844f3`. Two blind Opus builders (workflow `wf_74310686-297`). Programs: `A/u10.py`
`d878215117f2a150`, `B/u11.py` `5e1f2155dbbe8857`. No return of any rule has been computed by anyone.
**4 tries in lane A; RT1 (lane B) is written but not run.**

| Rule | What is traded | Who pays |
|---|---|---|
| CR1-SPY, CR1-IWM | Hold the fund when the high-yield fund VWEHX beat rate-matched Treasuries over the last 21 sessions (used 2 sessions late); against the same market at the same volatility | stock holders who reprice after credit has moved |
| BF1 | Treasury 2-5-10 bend against its one-year median, monthly: long the 5-year against both wings when it is cheap, the reverse when dear, no net rate risk | hedgers and leveraged funds pushing the 5-year |
| LE1 | SPY, QQQ, IWM: after a day's move beyond one deviation, take the other side from that close to the next open | leveraged and inverse funds that must trade with the day's move at the close |
| RT1 | Stocks: long the fifth with the largest average option trade, short the smallest, hedged, monthly | small option buyers whose demand lifts a stock and fades |

- **RT1 is blocked, not scored:** its extract from the Theta store was refused by the storage guard ("Windows RAM: 5.0
  GiB available; 8.8 GiB required"; the lead's own check a quarter of an hour later gave the same answer). Part of the
  requirement is a reservation of another session dated 2026-12-20 whose process is no longer running; it is not ours
  and is left alone. Nothing is launched on a refusal. RT1 runs if the guard admits it before the wrap; otherwise it
  stays unbuilt with its program and repeat test (rank correlation with share price above 0.6 means a repeat of PR1) on file.
- **Counts (lead's recount):** CR1 holds 1,010 sessions in 77 months (190 changes); BF1 from 2017-11, 5-year leg half
  of capital, long it at 30 month ends and short at 45; LE1 490 to 520 nights a fund.
- **Lead's checks from raw rows:** LE1's SPY leg rebuilt from raw bars (211 long and 279 short nights, 0 differ);
  BF1's sign rebuilt from the three yield files (1,550 of 1,550 held sessions agree); cut check identical (gap 0).
- **Stated before the score:** LE1 trades at the close whose move decides it (as GP1: a pass is a reason for a test on
  closing-auction data, not a lead). On 16 ex-dividend nights the open falls by the dividend, which the score does not
  add back (against longs, for shorts). CR1 is likely close to the NFCI-change rule of round 1 and would not be an
  independent confirmation. BF1 uses fitted constant-maturity yields, not bonds.
- **Luck:** of 4 worthless tries about 0.4 clear the p part.
- **Builders' slips, as reported:** the copied VWEHX loader converts every date in the one-line file before keeping
  2017-2023 (no value outside it is converted or printed).

### Study 5 round 5 results on 2017-2023 (scored once by the lead, 2026-12-22, after commit `15d1b58e`): all four fail

File: `round5/A/scores.csv`. Gain in % a month over the benchmark after costs.

| Rule | Gain a month | t | p | At double cost | Without best 3 | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| LE1 overnight fade of the day's move | +0.172 | 0.58 | 0.32 | +0.110 | -0.180 | 6 of 7 | fails |
| BF1 Treasury bend | -0.017 | -1.27 | 0.90 | -0.018 | -0.027 | 2 of 7 | fails |
| CR1-IWM high-yield state | -0.320 | -0.82 | 0.79 | -0.331 | -0.695 | 3 of 7 | fails |
| CR1-SPY high-yield state | -0.347 | -1.29 | 0.90 | -0.359 | -0.578 | 2 of 7 | fails |

- **None of 4 clears the bar** (luck gives about 0.4). The lead recomputed LE1 from raw fund bars by a separate script:
  +0.172% a month (SPY +5.6%, QQQ +4.7%, IWM +3.7% over the seven years), equal to the score.
- **CR1 does not support the NFCI rule of round 1:** the one credit state that could be built loses on both funds.

## Study 5: closing count (2026-12-22)

- **Rounds:** five. The sixth was not opened: after round 5 no family is left that is both unlogged and buildable from
  the data on disk (the scout's and the lead's judgement).
- **Tries:** 79 rules scored on 2017-2023 (46, 9, 8, 12, 4). Three cleared the bar, all in round 1, where luck alone
  gives about 7.9 clearing the p part over the 79. They are two ideas, both rebuilt by a Sonnet agent with identical positions:
  - **NFCI falling** (hold SPY or IWM when the Chicago Fed index, 5 sessions late, is below its level 21 sessions
    earlier): +0.35% and +0.51% a month over the same market at the same volatility, p 0.092 and 0.080. A gain from
    risk avoided; a third of it is 2020; the one credit state built later (CR1) loses.
  - **RR1** (IWM over SPY from the end of May to the Russell reconstitution close): +0.08% a month of capital, p 0.008,
    7 of 7 years, but seven events and four of them under 0.4%.
- **Neither is a proven lead.** Each needs one frozen run on years outside 2017-2023, which only the owner opens; the
  two questions were put to the owner on 2026-12-22 and are unanswered at the wrap. Nothing outside 2017-2023 was read.
- **Not built:** 30 credit-spread rules and both high-yield fund rules (the ICE files on disk start 2023-09-26); option
  trade flow OF1 (the file holds nothing before 2024); option trade size RT1 (the storage guard refused its extract
  three times over half an hour for lack of Windows RAM; program `round5/B/u11.py` `5e1f2155dbbe8857` is on file, unrun).
- **What failed and why, in one line each:** stress and funding states other than NFCI's change, the Fed-meeting cycle,
  earnings-season and expiry-week holding, weekday stock books (cost); option momentum (absent before costs) and the
  bought run-up before a report (10% of premium a round trip); every open-traded book (2% a month in costs against 0.2%
  to 0.4% earned); currencies beyond carry; momentum, reversal and low beta scaled by a state; the unused Cboe series;
  share price, splits, new listings; high-yield as a state, the Treasury bend, the overnight fade.
- **All studies:** 851 logged rules, no proven lead.
- **Slips by the lead:** one `python3 -c` on the storage catalog's JSON at the start (no market data); one attempt to
  print the head of the H.10 file, which holds earlier years, was stopped before it ran (nothing was read).
- **Left for a later session:** the two frozen runs if the owner opens the years; RT1 when RAM allows; the stale
  reservation of 2026-12-20 in the storage guard (another session's, not touched).

## Study 5 frozen runs: plan fixed on 2026-12-23, before any row outside 2017-2023 is read

The owner answered "A for both" on 2026-12-23: one frozen run of each round 1 candidate on earlier years. Programs
under `frozen/` in the evidence root, unrun: `nfci_frozen.py` `2f6c3e39729c5963`, `rr1_frozen.py` `88bf1b24b4990da0`,
`dl_iwm.py` `776ebb66a6e808b5`. Each runs once; nothing is tuned after it.

| Run | Rule, unchanged | Years | Data | Passes if |
|---|---|---|---|---|
| F1 | CA-NFCI-SPY-chg: hold SPY when the NFCI, 5 sessions late, is below its level 21 sessions earlier; against SPY at the same volatility | 1999-01 to 2016-12 | NFCI and 3-month yield files on disk; SPY bars from the S09 download on disk | gain above 0, one-sided p at most 0.10 (200,000 sign flips on months), above 0 at double cost and without the best 3 months |
| F2 | RR1: long IWM, short SPY from the last close of May to the close of the fourth Friday of June | the 16 Junes of 2001-2016 | SPY as above; IWM by a free Yahoo download of 20 May to 30 June of each year only | the same four conditions on the 16 events (exact sign flip), on total return |

- **Limits of what was opened:** the NFCI file on disk starts 1999-01-01, so 1993-1998 cannot be run. IWM before 2017
  is not on disk, so the IWM form of the NFCI rule is not run (its download was not asked of the owner). Only coverage
  facts were looked at before this commit: key names of the two SPY files and the first and last dates of two series.
- **Stated before the runs:**
  - F1 uses today's NFCI, which the Chicago Fed re-estimates every week: its history was not known in this form at
    the time. The same holds for 2017-2023. A pass would still need a run on first-release values.
  - F2: the 2017-2023 score used prices without dividends on both funds (SPY pays inside the window every year,
    which flattered the rule by SPY's dividend less IWM's). The frozen run counts dividends; the price-only figure is
    printed beside it and decides nothing. Before 2004 the reconstitution took effect at the end of June, not on a
    Friday rule; the rule text is kept as fixed.
- **Count:** two frozen runs, one bar each; a worthless rule passes the p part one time in ten.

### Frozen run F1 (2026-12-23, run once after commit `42dddf67`): the NFCI rule fails on 1999-2016

File: `frozen/nfci_frozen.json`. 215 months from 1999-02, 2,497 sessions held, 87 changes.

| Rule | Gain a month | t | p | At double cost | Without best 3 | Years above 0 | Verdict |
|---|---|---|---|---|---|---|---|
| CA-NFCI-SPY-chg, 1999-2016 | +0.165% | 1.09 | 0.138 | +0.163% | +0.070% | 11 of 18 | fails (p above 0.10) |

- The sign is right and it survives cost and the best-3 cut, but the size is half of 2017-2023 (+0.35%) and the p
  misses. 2008 alone gives +15.4% of the +35.7% total; it lost in 1999-2001, 2003, 2007, 2009 and 2014.
- **Not a lead.** With today's revised NFCI (which favours the rule) it still misses; no further run is proposed.

**Change before F2, with no F2 figure seen:** the download stopped at 2005 on its own check "split in window" (IWM
split in June 2005) after storing nothing. `dl_iwm.py` now allows a split and checks instead that no close jumps 20%
(Yahoo closes are split-adjusted): new hash `f82f85b6ab9cd91b`, old kept as `dl_iwm_v1.py`. `rr1_frozen.py` is unchanged.

### Frozen run F2 (2026-12-23, run once after commit `f2cddd2f`): RR1 passes on the Junes of 2001-2016

Files: `frozen/rr1_frozen.json`, `frozen/rr1_events.csv`, download log `frozen/dl_iwm.log` (16 requests, 20 May to
30 June of each year, IWM only; nothing else requested).

| Version | Events | Gain an event | t | p (exact) | At double cost | Without best 3 | Events above 0 | Verdict |
|---|---|---|---|---|---|---|---|---|
| Total return (decides) | 16 | +0.810% | 2.18 | 0.023 | +0.790% | +0.378% | 11 of 16 | **passes** |
| Price only (as 2017-2023 was scored) | 16 | +1.174% | 3.13 | 0.004 | +1.154% | +0.709% | 14 of 16 | (for comparison) |

- **By year, total return, %:** 2001 +0.59, 2002 +1.62, 2003 +0.42, 2004 +1.81, 2005 +1.68, 2006 -2.28, 2007 -0.19,
  2008 +2.27, 2009 +2.39, 2010 -1.38, 2011 -0.18, 2012 -0.14, 2013 +0.55, 2014 +2.69, 2015 +3.02, 2016 +0.41.
- **Lead's check:** a separate script rebuilt the 16 events from the raw files: +0.810%, 11 above 0. The same script
  rebuilt F1 by hand: +0.171% a month against +0.165% (one session's difference in the count of days held), same verdict.
- **What it is:** the first rule of 851 to clear the bar on 2017-2023, match a rebuild, and pass a frozen run on other
  years. It earns about 0.8% of capital once a year (a long-short pair held 16 to 20 sessions), that is about 0.07% a month.
- **What still weighs against it:**
  - Dividends cut the gain by about a third (1.17% to 0.81%); the 2017-2023 figure (+0.92% an event, price only)
    carries the same flattery and four of its seven years were under 0.4% before that cut. The IWM file for
    2017-2023 has no dividend rows, so the corrected figure for those years is not known.
  - 23 events in all. The effect is a published one (buying ahead of index funds at the Russell reconstitution),
    crowded since; the last seven years are weaker than the sixteen before.
  - Two frozen runs were made; at p 0.023 the chance that one of two worthless rules passes is about 5%.
- **Nothing is authorized.** Next steps are the owner's: a corrected 2017-2023 figure needs IWM's dividends for those
  years (a free download); a fresh test needs the Junes of 2024-2026, which are closed.

## Study 5: closing count, revised 2026-12-23

79 rules scored on 2017-2023, 3 cleared the bar (luck: about 8), 2 ideas rebuilt, 2 frozen runs: the NFCI rule failed
(p 0.14 on 1999-2016), **RR1 passed** (p 0.023 on 16 Junes). All studies: 851 rules, one candidate that has passed a
frozen run, small in size (about 0.8% of capital a year). Slips by the lead on 2026-12-23: one `python -m py_compile`
left a `__pycache__` folder in `frozen/`; one empty `python -` call hung and was stopped by task id (it read nothing).

## Study 5, RR1 follow-up: plan fixed on 2026-12-23, before any new row is read

The owner chose B on 2026-12-23: correct the 2017-2023 score for dividends, and open the Junes of 2024-2026 for one
fresh run. Programs under `frozen/`, unrun: `dl_june.py` `04ab45865c7dadd3`, `rr1_more.py` `f9e3f2fb77c7aa1d`. Rule and arithmetic
are those of `rr1_frozen.py`, unchanged. Run once.

- **Download (free, Yahoo), 20 May to 30 June of each year only:** IWM for 2017-2026 (closes and dividends); SPY for
  2024-2026, because those years are read from nowhere on disk. SPY for 2017-2023 comes from the bars on disk.
  The SPY windows of 2024-2026 are needed for the run the owner opened and were not named in the question: stated here.
- **Part 1, correction of 2017-2023 (7 events, not a new try):** the same four conditions as before, on total return.
  The price-only figure is printed to tie back to the logged score.
- **Part 2, fresh run on 2024, 2025, 2026 (3 events):** three events cannot reach p 0.10 (the smallest possible is
  0.125), so no pass or fail is claimed from them alone. Stated in advance: "consistent" if the mean is above 0 at
  double cost and at least 2 of 3 are above 0; otherwise "not consistent".
- **Part 3, all 26 events of 2001-2026 together:** mean, exact one-sided sign-flip p, at double cost, without best 3.
  This pooled figure includes the 7 events that chose the rule, so it flatters; it is printed for size, not as a test.
- **Known before the run:** from 2026 the Russell indexes are rebuilt twice a year (June and November); the rule text
  (June only) is kept.

### RR1 follow-up result (2026-12-24, logged by the lead of session methods-review-7d on the owner's yes)

The Study 5 session ended on 2026-12-23 at about 13:45, after the download and the run wrote their files and before
anything was logged. Its event file `rr1_more_events.csv` (`c338bae3387ed9f1`) was read on the owner's yes of 2026-12-24.

- **Program changed after its hash was committed:** `rr1_more.py` is now `a97772336052c113`; the committed text
  (`f9e3f2fb77c7aa1d`) is kept as `rr1_more_v1.py`. The only difference is the type of the two date bounds in the read
  of the bars on disk (text in place of a timestamp). No rule or arithmetic line differs. The run did not write its
  summary file `rr1_more.json`, so the figures below come from this lead's own script, not the session's.
- **Check:** a separate script rebuilt all ten events from `june_2017_2026.json` (`2538f030924cc920`) and the SPY bars
  on disk (read with both date bounds): dates and session counts equal, largest gap to the session's file 0.
  The price-only figure for 2017-2023 (+0.924%) ties to the logged score (+0.92%).

| Part | Events | Mean after cost | t | p (exact sign flip) | At double cost | Without best 3 | Above 0 |
|---|---|---|---|---|---|---|---|
| 1. 2017-2023 with dividends (correction) | 7 | +0.695% | 2.15 | 0.039 | +0.675% | +0.059% | 6 of 7 |
| 1. 2017-2023 price only (as scored) | 7 | +0.924% | 2.45 | 0.008 | +0.904% | +0.183% | 7 of 7 |
| 2. Fresh 2024-2026 with dividends | 3 | +1.030% | 0.31 | 0.375 | +1.010% | n/a | 2 of 3 |
| 3. All 2001-2026 with dividends (for size) | 26 | +0.804% | 2.01 | 0.025 | +0.784% | +0.362% | 19 of 26 |

- **By year, with dividends, before cost, %:** 2017 +2.16, 2018 +1.22, 2019 +0.06, 2020 +0.05, 2021 +1.30, 2022 -0.06,
  2023 +0.26, 2024 -4.54, 2025 +0.75, 2026 +6.95.
- **Part 1:** the corrected 2017-2023 score still meets the four conditions, by a thin margin without its best three
  years; four of the seven years are within 0.3% of zero.
- **Part 2:** "consistent" by the wording fixed in advance (mean above 0 at double cost, 2 of 3 above 0). It carries
  little weight: the three years are -4.5%, +0.7% and +6.9%, and the mean is positive only because of 2026.
  The fresh years swing five to ten times wider than any year of 2017-2023.
- **Bought and held from start to end (not the rule's daily arithmetic), for comparison:** 2020 turns to -0.32%; the
  other nine years keep their sign.
- **Standing:** RR1 remains the one candidate of 851 rules; size about 0.8% of capital a year, with single years from
  -4.5% to +7%. The lead's check script was run from the scratchpad and is not kept. Nothing is authorized.

### RT1 closed without a score (2026-12-24, lead of session methods-review-7d, on the owner's "finish this study")

- **Extract:** the storage guard admitted it (declared 1.5 GiB, measured peak 1,090 MiB): 465,979 symbol-days in 333
  symbols, 2017-2023 only, trade count present on 99.96% or more of symbol-days each year, no symbol-day in two files.
  `rt_agg.parquet` `1b40ff12499d8403`, `extract.json` `9dc6406149d4d240`, log `extract_20261224.log`.
- **Program fault found on its first run:** the engine import in `u11.py` also defines `Q` (the QQQ fund), which
  replaced the rule's fifth (0.2) and stopped the position step. One line added after the import sets the four
  constants again to the values in the rule text (40, 0.2, 21, 15). New hash `d8b1d707f3697220`; the committed text is
  kept as `u11_as_built_5e1f2155.py`.
- **Positions (no return computed):** 225 names with a root, 1,656 sessions held from 2017-06-02, median 30 names a
  side (least 24), 80 changes; 4 month ends had under 40 ranked names. Cut check at 2021-06-30: 54,536 rows, gap 0.
- **Repeat test, as fixed before the build:** the median rank correlation between the signal and the share price over
  79 month ends is -0.83 (range -0.89 to -0.73). Above 0.6 in absolute value, so **RT1 is a repeat of PR1 with the sign
  turned and is not scored.** The lead's own recomputation on four month ends from `rt_agg.parquet` and the engine's
  price column, over all names with a signal: -0.75, -0.78, -0.71, -0.72.
- **Count unchanged:** 79 rules scored in Study 5, 851 in all.

## Study 5: final close (2026-12-24)

Nothing buildable is left unrun. One candidate, RR1: +0.81% an event on the Junes of 2001-2016 (p 0.023), +0.70% on
2017-2023 with dividends (p 0.039), and -4.5%, +0.7%, +6.9% on the fresh Junes of 2024-2026; about 0.8% of capital a
year against roughly 10% a year for holding the S&P 500. The NFCI rule failed its frozen run. Nothing is authorized.
Not built for lack of data: 30 credit-spread rules, both high-yield fund rules, option trade flow OF1. Left alone: the
storage guard's stale reservation of 2026-12-20 (another session's) and the Study 5 worktree and branch.

# Study 6 (session `methods-review-7d`, lead Claude Fable 5.2, from 2026-12-26)

The owner's words (2026-12-26): "Can you loop on several different methods and search for an edge". Studies 1 to 5
tried 851 rules one at a time, and study 5 found no unlogged rule family left on the data on disk. Study 6 tries
methods of search and combination instead of single rules. Evidence:
`/home/russell/data/dskit/runs/discovery-study-6/v20261226` (`dskit:runs:discovery-study-6:v20261226`), bulk on
`/mnt/d/Storage/projects/dskit/runs/discovery-study-6/v20261226`. Nothing below is scored yet.

- **Years and split:** 2017-01-01 to 2023-12-31 only. Builders read 2017-2020 only (every read ends at 2020-12-31)
  and may compute returns there. Each method hands back at most five frozen candidates. The lead scores each
  candidate once on 2021-01 to 2023-12, after the commit that fixes the method text and program hashes is on main.
  No other year is read; a test on any other year needs the owner's yes, asked per test.
- **Bar on 2021-2023, fixed now:** unit the calendar month (36); mean monthly gain after costs above 0; one-sided p
  of 0.10 or less by 200,000 sign flips; above 0 at double cost; above 0 without its best 3 months. A candidate that
  clears all four is a lead only after a Sonnet rebuild from the method text gives the same positions.
- **Luck:** one worthless candidate in ten clears the p part alone. Each report gives the tries and that number.
- **Known weakness, stated now:** 2021-2023 is not untouched. 851 rules were scored on 2017-2023 and the log says
  which ideas held up there. Builders are told to read neither this log nor any score file; the lead knows those results.
- **Storage (owner, 2026-12-26):** "I give you permission to go over or please clear any space needed". C: had
  6.0 GiB free at the start, under the 7 GiB stop line of the earlier studies; work goes on, nothing is deleted,
  each lane writes at most 50 MiB to the evidence folder and anything larger to D:. The storage guard's own reserve
  (5 GiB) is not changed.
- **Work:** two Opus builders at once, the engine of study 2 unchanged (`eng.py` `74ab06eed751b19e`), Sonnet rebuilds.
- **Methods planned:** round 1, A machine search of formulas and B combinations of the logged rules; round 2,
  C regime models for fund timing and D a learner that ranks stocks on every stored feature; later rounds need data
  that is not on disk (other asset classes, futures positioning) and wait for the owner's yes to free downloads.

## Study 6 round 1: methods fixed on 2026-12-26, before any program is written

**Lane A, SG: formulas found by machine search.**
- Inputs for each name and session: the engine's stock file (open, high, low, close, volume), feature file
  (`momentum_5`, `momentum_22`, `rv_22`, `rv_66`, `vl_log_dollar_volume`, `atm`, `cfar`, `pfar`, `spr`) and option file
  (`vol`, `oi`, `cvol`, `coi`, `gx`, `iv_n`, `iv_f`, `iv_c25`, `iv_p25`, `short_vol`). A missing input gives a missing
  value; nothing is filled.
- A formula is a tree of depth 4 or less over those inputs: the four arithmetic operations, log, absolute value, sign,
  rank across names, and change, mean, deviation, minimum and maximum over 5, 21, 63 or 126 sessions. The builder
  writes the exact grammar and the search settings to `round1/A/RULES.md` before the first evaluation.
- Book of a formula: `stocks(signal, +1 or -1, "M", 0.2, 50)`: each month end, among the month's 300 names, long the
  top fifth and short the bottom fifth, half of capital a side, beta hedged, costs as the engine charges them.
- Search: genetic or random, one fixed seed, at most 20,000 formulas evaluated. Fitness is the t of monthly gains on
  2017-01 to 2019-12 less a penalty for size. Finalists, by a rule written before the search: from the 50 fittest,
  keep those above 0 at double cost in 2020, order by their 2020 t, drop any whose 2017-2020 daily gains correlate
  above 0.7 in absolute value with a finalist ranked higher, or above 0.8 with any of the 600 stored series of logged
  rules (a repeat). At most five: SG1 to SG5. Fewer, or none, is a valid result.

**Lane B, CB: combinations of the 600 logged rules of batches 2 and 3.**
- Inputs: the stored daily net gains of those rules (`batch-2-3/daily_b2.parquet`, 100 rules; `daily_b3.parquet`,
  500 rules), each already after its own costs and over its own benchmark.
- A combination sets weights on the rules at each month end from the series up to that month end only, and holds
  them for the next month; weights are 0 or more and sum to 1 or less. The first 12 months are warm-up.
- At most five methods, each written to `round1/B/RULES.md` before any combined gain is computed, of these kinds:
  rule momentum (hold what has worked lately), family momentum (the same by rule family), a shrunk mean-variance
  mix, an online-learning mix, and risk weighting. Settings are chosen on 2017-2020 only. CB1 to CB5.
- Cost of switching: 10 bp of the absolute change in weight at each month end, on top of the rules' own costs; 20 bp
  for the double-cost line. The rules' own costs cannot be doubled from the stored series unless a double-cost file
  is found; the builder reports which.
- Printed beside them, not a try: CB0, the equal-weight mix of all 600.

**Tries in round 1: at most 10** (luck alone: about 1 clears the p part).

### Study 6 round 1, lane B: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round1/B`:** `RULES.md` `66b2ae82ab9c3b4e`, `cb.py` `69a65960b1c8f184`,
  `settings.json` `bcc06c2744bfd1d2`, `develop_log.json` `8e39e06e88817089`, `weights_cut.parquet` `3f1f6582288ba42c`,
  `counts_cut.json` `474354200c6e9908`. The lead's scorer for both lanes: `lead_score.py` `93bee93fb91dd86d`.
- **Data, 2017-2020:** 600 rules in 17 families, 1,007 sessions, no missing cell, no two columns equal. No series at
  double cost is stored, so the double-cost line doubles the switching cost only. `daily.parquet` differs from
  `daily_b2.parquet` in 13 columns and is not used.
- **Settings:** 60 tried (12 a method), each chosen by the largest t on 2018-2020, the same months the figures below
  come from. No position before 2018-01.

| Method | Chosen | 2018-2020 mean a month | t | Without best 3 | Rules held (median) |
|---|---|---|---|---|---|
| CB0 equal weight of all (not a try) | none | -0.176% | -3.46 | -0.228% | 599 |
| CB1 rule momentum | top 5 over 3 months | -0.100% | -0.30 | -0.481% | 5 |
| CB2 family momentum | top 2 families over 12 months | -0.060% | -0.37 | -0.264% | 20 |
| CB3 shrunk mean-variance | 24 months, shrink 0.9 | -0.087% | -2.02 | -0.132% | 230 |
| CB4 Hedge weights with a cash arm | eta 100, 12 months | +0.420% | 0.98 | -0.047% | 3 above 0.1% |
| CB5 risk weighting | 12 months, 50 calmest | -0.057% | -1.12 | -0.118% | 50 |

- **Lead's checks:** `cb.py` read line by line: weights at a month end use rows up to that month end, are held for
  the next month, and the cost falls on its first session. A separate script rebuilt CB0, CB1, CB4 and CB5 from the
  raw files (read to 2020-12-31): every weight equal (gap 0) and the same mean, t and month counts. CB2 and CB3 were
  checked by reading the code only.
- **Stated before the score:** the plain average of the 600 rules loses 0.18% a month, so most rules lose after
  costs; only CB4 is above 0 on 2018-2020, in-sample, and it is at times wholly in one rule (largest weight 0.99999).
  **5 tries** (luck alone: 0.5 clear the p part).
- **Builder's slips, as reported:** each stored file is one row group, so the reading library decodes every row
  before it applies the date bound (the bounds were in every read call; no row after 2020 reached the program); the
  data checks ran before `RULES.md` was written (no combined gain existed then); a test started the score mode without
  the lead's flag to confirm it refuses (it exited at once and read nothing); helper scripts sit in the lane folder.

### Study 6 round 1, lane B results on 2021-2023 (scored once by the lead, 2026-12-26, after commit `f295f6cc`): all five fail

Full weights `weights.parquet` `529ea6ac655609b3` (73 month ends); cut check against the builder's file to 2020-11:
54,177 rows each, gap 0. Scores `scores_2021_2023.csv` `6bb02ff389d94244`.

| Method | Mean a month | t | p | At double switching cost | Without best 3 | Months above 0 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| CB0 equal weight (not a try) | -0.053% | -0.62 | 0.731 | -0.053% | -0.130% | 16 of 36 | -2.0% | +2.4% | -2.3% | (comparison) |
| CB1 rule momentum | -0.239% | -0.53 | 0.698 | -0.385% | -0.664% | 18 | +5.5% | +3.9% | -18.0% | **fail** |
| CB2 family momentum | -0.355% | -2.62 | 0.993 | -0.421% | -0.465% | 14 | -1.1% | -3.3% | -8.4% | **fail** |
| CB3 shrunk mean-variance | -0.065% | -0.97 | 0.831 | -0.093% | -0.115% | 19 | -1.0% | +0.6% | -2.0% | **fail** |
| CB4 Hedge weights | -0.252% | -0.37 | 0.640 | -0.354% | -0.855% | 19 | -19.8% | +3.4% | +7.4% | **fail** |
| CB5 risk weighting | -0.042% | -1.32 | 0.902 | -0.078% | -0.080% | 15 | +0.4% | -1.6% | -0.4% | **fail** |

- **Lead's check after the score:** a separate script recomputed CB0, CB1, CB4 and CB5 on 2021-2023 from the raw
  series: same means, t and month counts, weights equal (gap 0).
- **Reading:** no way of leaning on what worked lately among the 600 rules beats their plain average, and the plain
  average loses. Past gains of these rules say nothing about their next month. The only method above 0 in
  development (CB4) lost 19.8% in 2021 by sitting in one rule.
- **Count:** 5 tries in Study 6 (luck alone: 0.5), none clears. All studies: 856.

## Study 6 round 2: methods fixed on 2026-12-26, before any program is written

**Lane D, LD: a learner that ranks stocks on every stored feature.**
- Each month end, for each of the month's 300 names: features from the stock file (returns, ranges, volatility and
  dollar volume over 5 to 252 sessions), the feature file and the option file (levels and 21-session changes), at
  most 60 in all, each turned into its rank across names. The builder writes the exact list to `round2/D/RULES.md`
  before any fit. A name with a missing feature keeps it missing where the learner allows it and is left out where it
  does not; nothing is filled.
- Target: the name's beta-hedged return over the next calendar month.
- Learners, at most five candidates LD1 to LD5: a ridge regression (the plain comparison, and a try), boosted trees
  fitted to the return, boosted trees fitted to the rank order, and at most two mixes of those. Each is refitted at
  every month end on all earlier months only (the first 12 months are warm-up), and its forecast feeds
  `stocks(forecast, +1, "M", 0.2, 50)`. Settings come from a grid of at most 12 a learner, chosen on 2018-2020.
- Repeat test: a candidate whose 2018-2020 daily gains correlate above 0.8 in absolute value with any of the 600
  stored series is a repeat and is dropped. On 2021-2023 the lead runs the same monthly refits with the settings frozen.

**Lane C, RG: regime models that time a fund.**
- Funds: SPY, QQQ and IWM from the engine's bars. A model reads only the fund's own daily returns and ranges, the
  VIX family on disk and the Treasury yields on disk, up to the decision day.
- Models, at most five candidates RG1 to RG5, of these kinds: a hidden Markov model with two or three states, a
  Markov-switching variance model, and a change-point detector. Each is refitted on all earlier days only (the first
  12 months are warm-up) at each decision day (weekly or monthly, fixed by the builder before any gain is computed),
  and holds the fund when the calm state is the likelier one, cash otherwise.
- Scored as the timing rules of study 5 were: against the same fund held at the rule's own average exposure and
  volatility, costs as charged there. Settings from a grid of at most 12 a model, chosen on 2018-2020.

**Tries in round 2: at most 10** (luck alone: about 1).

### Study 6 round 1, lane A: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round1/A`:** `RULES.md` `bfce17df6afb995c`, `sg.py` `f2e794d581114a58`,
  `finalists.json` `a7bb516205704b32`, `search_log.json` `d93bce48d33a48ed`, `positions_cut.parquet`
  `9e540b1d6ca57528`, `counts_cut.json` `397f622c9fc21ede`. Scorer `lead_score.py` `93bee93fb91dd86d`.
- **Search as run:** genetic, seed 20261226, population 400, 49 generations, 20,000 formulas evaluated (381 invalid),
  24 inputs, fitness the t of monthly gains on 2017-2019 less 0.05 a node. Of the 50 fittest: 5 lost in 2020 at
  double cost, 41 were the same book as a finalist ranked higher (correlation above 0.7), none was a repeat of the
  600 stored series (largest correlation 0.54), 4 are finalists.

| Finalist | Formula | t on 2017-2019 (searched) | 2020 mean a month, t | 2020 at double cost | Names a side |
|---|---|---|---|---|---|
| SG1 | 63-session high of (volume / gx + 126-session deviation of the 25-delta put volatility) | 3.95 | +1.72%, 2.82 | +1.65% | 24 / 23 |
| SG2 | 126-session high of (volume / gx / 63-session low of `spr`) | 4.27 | +0.66%, 2.74 | +0.63% | 20 / 19 |
| SG3 | 63-session deviation of (volume / gx - 126-session high of `rv_66`) | 3.96 | +0.72%, 2.17 | +0.68% | 22 / 21 |
| SG4 | 126-session high of ((volume - `vl_log_dollar_volume`) / gx) | 3.92 | +0.90%, 1.86 | +0.85% | 22 / 21 |

- **They are one idea, not four:** each is share volume divided by `gx`, the option file's net gamma (gamma times open
  interest, calls plus, puts minus), and the added terms are small beside it. Their daily gains correlate 0.54 to 0.69.
- **Lead's checks:** `sg.py` read (the formula values use the same session and earlier ones only; the three open
  reads of the engine are bounded by a wrapper, the engine itself unchanged). A separate script rebuilt the four
  signals with plain table operations on 2017-2020 and passed them to the engine's `stocks()`: every weight equal to
  the builder's file (gap 0; 38,204, 24,713, 26,681 and 31,985 rows), no doubtful name held.
- **Stated before the score:**
  - The t values of 2017-2019 are the best of 20,000 and mean nothing by themselves; 2020 is the first honest look,
    and it was used to pick among 50, so 2021-2023 is the test.
  - `gx` is present on under a third of name-sessions; the book holds about 22 names a side, not 60.
  - Open interest is null on many rows before 2018-12-14, so `gx` in the search years is partly an artefact of which
    rows have it; 2020 and 2021-2023 are clear of that.
  - Positions on 2020-12-31 differ between the cut and the full build (the engine's last loaded session holds nothing);
    the cut check runs to 2020-12-30.
- **Repeat test added by the lead, fixed now, before it is computed:** share volume over net gamma may be the share
  price under another name, as RT1 was. For each finalist, the rank correlation across the ranked names between its
  signal and the unadjusted share price (`S` in the option file), at each month end of 2017-10 to 2020-11, and its
  median. Above 0.6 in absolute value: a repeat of PR1, not scored (the test and line fixed for RT1).
- **Builder's slips, as reported:** one start of python with an empty input (it ran nothing); a helper script and a
  fourth mode (`check`) beyond the brief; `RULES.md` edited once before any formula was evaluated.
- **Tries:** at most 4 in this lane (luck alone: 0.4).

### Study 6 round 1, lane A results on 2021-2023 (scored once by the lead, 2026-12-26, after commit `0fe278d0`): all four fail

- **Repeat test, computed after the commit that fixed it:** median rank correlation with the share price over the
  month ends of 2017-10 to 2020-11: SG1 +0.49, SG2 +0.48, SG3 +0.43, SG4 +0.46 (largest single month 0.60). Under
  0.6, so none is a repeat of PR1 and all four are scored.
- **Full build:** `positions.parquet` `43859d71085e83f4` (274,939 rows to 2023-12-28, 752 sessions held in 2021-2023,
  25 to 30 names a side); cut check against the builder's file to 2020-12-30: 121,583 rows each, gap 0; no doubtful
  name held. Scores `scores_2021_2023.csv` `7342ed502ea9a03a`.

| Finalist | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| SG1 | -0.237% | -0.57 | 0.713 | -0.288% | -0.608% | 20 of 36 | -6.5% | -7.5% | +5.5% | **fail** |
| SG2 | +0.029% | 0.06 | 0.478 | -0.014% | -0.518% | 16 | -0.7% | -16.0% | +17.7% | **fail** |
| SG3 | -0.195% | -0.42 | 0.661 | -0.243% | -0.613% | 18 | -1.7% | -17.3% | +12.1% | **fail** |
| SG4 | +0.220% | 0.51 | 0.309 | +0.177% | -0.128% | 19 | +1.6% | -8.2% | +14.5% | **fail** |

- **Lead's check after the score:** a separate script rebuilt the four signals over 2017-2023 with plain table
  operations: every weight equal to the program's (gap 0), and the same means, t and month counts on 2021-2023.
- **Reading:** a t of 4 on the search years and of 2 to 2.8 on 2020 fell to between -0.6 and +0.5 on fresh years.
  The search found a pattern in which rows have open interest, not a trade. A formula search over these inputs with
  36 months to fit on cannot be told from luck; a longer history, not a cleverer search, is what is missing.
- **Round 1 closed:** 9 tries (luck alone: 0.9), none clears. All studies: 860.
- **Slips by the lead on 2026-12-24 and 2026-12-26:** python was started four times on an empty input by habit while
  chaining commands (it ran nothing each time); the rule is a script file only.

### Study 6 round 2, lane D: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round2/D`:** `RULES.md` `14bc44908160b9fd`, `ld.py` `e149db17353f1c2a`,
  `settings.json` `975bd0844733334a`, `develop_log.json` `120567d9a552840d`, `positions_cut.parquet`
  `4da741727aea4e16`, `counts_cut.json` `b92f1d177006f10a`. Scorer `lead_score.py` `93bee93fb91dd86d`.
- **Features:** 46 (17 from prices and volume, 9 from the feature file, 10 option columns and their 21-session
  changes), each ranked across the month's names. 36 settings tried, the best t of each grid kept; seed 20261226.

| Candidate | Learner, chosen settings | 2018-2020 mean a month | t | At double cost | Without best 3 | 2018 | 2019 | 2020 | Names a side |
|---|---|---|---|---|---|---|---|---|---|
| LD1 | ridge, alpha 10, 38 features, rank target | +0.641% | 1.58 | +0.548% | +0.169% | -1.9% | -0.2% | +25.3% | 25 / 24 |
| LD2 | boosted trees on the return, 4 leaves, 300 rounds | +0.271% | 1.21 | +0.188% | +0.033% | -4.1% | -0.7% | +14.6% | 59 / 59 |
| LD3 | boosted trees on the rank, 4 leaves, 300 rounds | +0.383% | 1.57 | +0.300% | +0.093% | -4.1% | -0.1% | +17.9% | 59 / 59 |
| LD4 | mix of LD2 and LD3 | +0.377% | 1.52 | +0.295% | +0.109% | -4.6% | -0.2% | +18.4% | 59 / 59 |
| LD5 | mix of LD1, LD2 and LD3 | +0.471% | 1.29 | +0.383% | +0.068% | -4.2% | +0.7% | +20.5% | 25 / 24 |

- **Repeat test:** largest correlation with the 600 stored series 0.55 to 0.79 (LD5 0.789 with S04, LD1 0.775 with
  C09); none above 0.8, none dropped.
- **Lead's checks:** `ld.py` read: at a month end the fit uses only earlier month ends whose next-month return is
  complete, and the forecast opens positions one session later. A separate script rebuilt LD1 from the engine's
  tables (38 features, ranks, target, monthly refits): 36,621 rows, every weight equal (gap 0), no doubtful name
  held. LD2 to LD5 were checked by reading the code and by the builder's determinism and cut checks.
- **Stated before the score:** every candidate lost in 2018 and 2019; all of the 2018-2020 gain is 2020. The ridge
  candidates trade only the names the option file covers. **5 tries** (luck alone: 0.5).
- **Builder's slips, as reported:** one start of python on an empty input from inside the lane folder; four copies of
  the positions file and run logs written to the session scratchpad instead of the lane folder; a data probe ran
  before `RULES.md` was written (no fit), after which one planned ridge feature set was replaced.

### Study 6 round 2, lane D results on 2021-2023 (scored once by the lead, 2026-12-26, after commit `520d5b80`): all five fail

Full build `positions.parquet` `cdaf97c2840c502a` (701,911 rows to 2023-12-28, 752 sessions held in 2021-2023); cut
check against the builder's file to 2020-12-30: 341,139 rows each, gap 0; no doubtful name held. Scores
`scores_2021_2023.csv` `ba9833baf985b475`.

| Candidate | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| LD1 ridge | -0.179% | -0.36 | 0.635 | -0.271% | -0.796% | 16 of 36 | +0.8% | +5.1% | -12.4% | **fail** |
| LD2 boosted trees on the return | -0.187% | -0.39 | 0.650 | -0.267% | -0.733% | 17 | -3.1% | +3.1% | -6.7% | **fail** |
| LD3 boosted trees on the rank | -0.339% | -0.78 | 0.779 | -0.422% | -0.732% | 16 | -1.6% | -2.5% | -8.1% | **fail** |
| LD4 mix of LD2 and LD3 | -0.322% | -0.65 | 0.737 | -0.402% | -0.865% | 15 | -0.7% | -2.1% | -8.8% | **fail** |
| LD5 mix of all three | -0.252% | -0.45 | 0.670 | -0.337% | -0.859% | 17 | +3.4% | +2.6% | -15.1% | **fail** |

- **Lead's check after the score:** the separate rebuild of LD1 over 2017-2023 gives every weight equal (81,983 rows,
  gap 0) and the same mean, t and month count on 2021-2023.
- **Reading:** a learner given every stored feature, refitted monthly, loses in five of the six calendar years outside
  2020. With 46 noisy features and at most 70 months of history there is nothing stable for it to learn; its one good
  year in development was the 2020 rebound.
- **Count:** 14 tries in Study 6 (luck alone: 1.4), none clears. All studies: 865.

### Study 6 round 2, lane C: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round2/C`:** `RULES.md` `1cacfd420fbbf1b9`, `rg.py` `69a0e1ee40435c6b`,
  `settings.json` `a006da4dd589e79e`, `develop_log.json` `4f04e4ba5f06403f`, `positions_cut.parquet`
  `e727ec935ae68ff2`, `counts_cut.json` `dc8b35a25d7dadde`. Scorer `lead_score.py` `93bee93fb91dd86d`.
- **Models:** each is refitted at every week end on all days from 2017-01-03 to that day and holds the fund when the
  filtered state on that day is the low-variance one. Hidden Markov fits are the builder's own (4 restarts, 150
  steps, seed 20261226). 48 settings tried (12 a model), the largest t kept among those in the fund on 5% to 95% of
  days. Four candidates; a fifth was not used.

| Candidate | Model and fund | 2018-2020 mean a month | t | At double cost | Without best 3 | 2018 | 2019 | 2020 | Days in fund | Switches |
|---|---|---|---|---|---|---|---|---|---|---|
| RG1 | two-state hidden Markov on returns, IWM | -0.225% | -0.37 | -0.229% | -0.944% | +9.2% | -7.4% | -9.9% | 61% | 35 |
| RG2 | three-state hidden Markov on returns and VIX over VIX3M, IWM | +0.426% | 1.02 | +0.423% | -0.069% | +4.9% | -1.7% | +12.1% | 20% | 22 |
| RG3 | switching variance, two regimes, SPY | -0.293% | -0.58 | -0.297% | -0.823% | +2.0% | -1.9% | -10.7% | 51% | 31 |
| RG4 | change-point alarm on variance, 63-day look-back, QQQ | +0.059% | 0.22 | +0.058% | -0.309% | -0.1% | +0.2% | +2.0% | 7% | 4 |

- **Gain as scored:** the rule's gain less cost, less the same fund held at the constant share that gives the rule's
  own volatility, that share taken over the scored months only (2021-2023 in the lead's run).
- **Lead's checks:** `rg.py` read: every fit ends at the decision day, the state is read from the forward filter on
  that day, labels are set again at each refit, and the position is reached at the next close. A separate script
  rebuilt RG4 from the raw QQQ file and the cash rate: 756 sessions, 0 differ. RG1 to RG3 were checked by reading the
  code and by the builder's determinism and cut checks (the fits depend on its random starts).
- **Stated before the score:** every setting of RG1 and RG3 had a negative t in development and they are scored only
  because the method text asks for each model's best; RG4 is in the fund on 7% of days and is barely a timing rule.
  **4 tries** (luck alone: 0.4).
- **Builder's slips, as reported:** one `python3 -c` on its own two JSON files (no market data); three copies of
  check files kept in the lane folder; `RULES.md` restates the method text because it could not see the log.

### Study 6 round 2, lane C results on 2021-2023 (scored once by the lead, 2026-12-26, after commit `a78c1a79`): all four fail

Full build `positions.parquet` `5311691c11aa995d` (313 weekly decisions, 753 sessions in 2021-2023); cut check against
the builder's file to 2020-12-31: 3,024 rows each, 0 differ. Scores `scores_2021_2023.csv` `025dc67aba1c91fa`.

| Candidate | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| RG1 two-state hidden Markov, IWM | +0.149% | 0.29 | 0.387 | +0.143% | -0.371% | 16 of 36 | +4.7% | +10.1% | -9.4% | **fail** |
| RG2 three-state with VIX term, IWM | -0.603% | -0.99 | 0.835 | -0.608% | -1.165% | 17 | -19.6% | -8.8% | +6.7% | **fail** |
| RG3 switching variance, SPY | +0.112% | 0.27 | 0.397 | +0.108% | -0.291% | 20 | +1.9% | +1.9% | +0.2% | **fail** |
| RG4 change-point alarm, QQQ | +0.457% | 0.95 | 0.174 | +0.457% | +0.006% | 18 | -3.4% | +14.2% | +5.7% | **fail** (p) |

- **Lead's check after the score:** the separate rebuild of RG4 from the raw QQQ file over 2018-2023 has 0 of 1,505
  sessions different and gives the same mean (+0.457%), t (0.95) and benchmark share (0.389).
- **Reading:** the one candidate above 0 in development (RG2) was the worst on fresh years. RG4 came closest by
  staying out of QQQ for most of 2022 after one alarm; three switches in three years is one event, not a rule.
- **Round 2 closed:** 9 tries, none clears.

## Study 6: state after two rounds (2026-12-26)

- **Tries:** 18 candidates from four methods, each scored once on 2021-2023: combinations of the logged rules (5),
  machine search of formulas (4), a learner on every stored feature (5), regime models (4). None clears the bar;
  luck alone gives about 1.8 clearing the p part, and none did. All studies: 869 logged rules, one small candidate (RR1).
- **What the four share:** each fits something on at most four years and is judged on three. With 36 to 48 months to
  learn from, a search or a learner cannot tell a pattern from luck, and none of the fitted patterns carried over.
- **Nothing else is buildable from the data on disk under the present limits.** Two ways on, both put to the owner on
  2026-12-26 and unanswered: opening the 1999-2016 daily stock bars already on disk for development, with 2017-2023
  kept as the test; and free downloads of other asset classes (about 60 funds from Yahoo, the CFTC's weekly futures
  positioning), 2017-2023 only. The loop is stopped until the owner answers; rounds 3 to 6 are unused.
- **Storage:** C: stayed at 5.8 to 6.0 GiB through the study; the evidence folder holds under 10 MiB; nothing was
  deleted and the storage guard's reserve was not changed.

## Study 6: the owner's answers of 2026-12-26, and round 3 fixed before any program is written

- **The owner's answer to both questions: "1 and 2".** Recorded as:
  1. **The 1999-2016 daily stock bars already on disk are opened for development** in Study 6: the Yahoo bars of the
     S09 frozen test (`dskit:raw:s09-pre2017-bars:v20261221`; prepared files `L3/frozen/bars_s09_pre2017.parquet`
     `3f0cdb793b67c474`, 403 checked names, and `spy_pre2017.parquet` `e2629499cec76633`) and the 3-month yield file
     `followups/test3_inputs/dgs3mo.csv`. 2017-2023 is kept as the test. No download. Every other pre-2017 file stays
     closed, including `raw/frozen-test-pre2017-inputs` and the pre-2017 rows of the study 4 and 5 downloads.
  2. **Free downloads, 2017-2023 only, under 1 GiB, onto D:** daily bars for about 60 funds from Yahoo and the CFTC's
     weekly futures-positioning files. Nothing personal is sent; nothing dated 2024 or later is requested or stored.
- **Split for lanes that develop before 2017:** builders read 1999-01-01 to 2016-12-31 only and may compute returns
  there. The lead scores each frozen candidate once on 2017-2023 with the candidate's own program on the 2017-2023
  files (`batch-1/stk.parquet`, the local SPY file, the same yield file). Months run from the first month with a
  non-zero daily result to 2023-12. The bar is the study's: mean a month above 0; one-sided p of 0.10 or less by
  200,000 sign flips; above 0 at double cost; above 0 without the best 3 months; a lead only after a Sonnet rebuild.
- **Book for these lanes, fixed:** the S09 standalone book (`L3/s09.py` `e18c79727345f933`, proven equal to the engine
  on 2017-2023) with the signal replaced. Universe: the top 300 names by the previous month's mean dollar volume. At
  each month end, with at least 50 names, long the top fifth and short the bottom fifth, half of capital a side; SPY
  hedge by 120-session beta; total returns; hedge financed at cash; costs 5 bp a side, the drift charge and 0.5 bp on
  the hedge. Inputs are closes, volumes and dividends only. Nothing is filled.
- **Weaknesses, stated now:** (1) the 1999-2016 file holds only names that still traded in January 2017, so
  development leans toward patterns that reward holding names in trouble. The 2017-2023 test has no such lean, so
  the lean can cause a fail, not a pass. (2) 2017-2023 is not untouched: studies 1 to 5 scored hundreds of price and
  volume rules there. After a score the lead correlates the candidate's daily gains with the 600 stored series; a
  pass correlated above 0.8 in absolute value with one of them is a repeat, not a new lead. (3) Nasdaq volume before
  about 2004 was counted on a different basis.

**Lane E, SH: formulas found by machine search on 1999-2016.**
- Lane A's grammar and search (trees of depth 4 or less, the same operators and windows, one fixed seed, at most
  20,000 formulas) over five inputs: close, volume, dollar volume, the daily total return and the dividend.
- Fitness: t of monthly gains on 1999-2010 less a penalty for size. Finalists, by a rule written before the search:
  from the 50 fittest, keep those above 0 at double cost on 2011-2016, order by their 2011-2016 t, drop any whose
  1999-2016 daily gains correlate above 0.7 in absolute value with a finalist ranked higher. At most five: SH1 to
  SH5. Fewer, or none, is a valid result.

**Lane F, LE: a learner fitted on 1999-2016.**
- At most 40 features from closes, volumes and dividends (returns, volatility, dollar-volume and volume changes,
  distance from highs and lows, beta, residual volatility, dividend yield, over 5 to 252 sessions), each turned into
  its rank across the month's names. The builder writes the exact list to `round3/F/RULES.md` before any fit.
- Target: the next month's return less beta times SPY's, ranked across names. Learners: a ridge model, a boosted-tree
  model and their mix. Settings are chosen by walk-forward inside 1999-2016 only (fit on the months up to year Y-1,
  predict year Y, for Y from 2005 to 2016), by a rule written before the fits.
- Each candidate is then fitted once on all of 1999-2016, saved to a file whose hash is logged, and applied unchanged
  to 2017-2023 by the lead. At most five: LE1 to LE5.

**Tries in round 3: at most 10** (luck alone: about 1 clears the p part).

**Downloads (the lead, while the builders work; no rule on these data is written before the data checks):**
- Downloader `round3/lead/dl6.py`, standard library only, a generic browser User-Agent, one request at a time.
  Destination `/mnt/d/Storage/projects/dskit/raw/study6-free-public/v20261226`
  (`dskit:raw:study6-free-public:v20261226`).
- **Yahoo daily bars, 2017-01-01 to 2023-12-31** (`period2` = 2024-01-01 00:00 UTC, so the last bar is 2023-12-29; a
  timestamp at or after it voids the file; the current-quote block and adjusted close are never stored), 64 funds:
  sectors XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY; countries and regions EFA EEM VGK EWJ EWG EWU EWC EWA EWZ
  EWW EWY EWT EWH FXI INDA EWL EWS; bonds BIL SHY IEI IEF TLH TLT TIP LQD HYG EMB MUB MBB BNDX AGG; commodities GLD
  SLV USO UNG DBC DBA DBB CPER PPLT; currencies UUP FXE FXY FXB FXA FXC; others SPY QQQ IWM MDY VNQ MTUM USMV.
- **CFTC yearly files of the weekly Commitments of Traders, 2017 to 2023** (futures only): financial futures by
  trader class, commodities by trader class, and the legacy report. A row dated outside 2017-2023 voids its file.
- **Checks before use:** Yahoo's SPY, QQQ and IWM against the local files (sessions equal, closes within 0.25%); for
  every fund no duplicate or unordered date, null closes counted, dividends on session dates, bad prints listed;
  for the CFTC files one row a market and week, weeks in order, counts by year. A fund that fails is dropped, never
  repaired.

**Received from session `intraday-entry-exit` (2026-12-26, a suggestion, nothing scored there):** the mirror image
of logged stock rules that lost steadily, chosen on 2017-2020 and held over 2021-2023. Kept as a possible lane for a
later round. Its unrun program `meta1/meta1.py` in this study's D: folder belongs to that session and is left as it is.

## Study 6: downloads done and checked (2026-12-26); round 4 fixed before any program is written

- **Stored** at `/mnt/d/Storage/projects/dskit/raw/study6-free-public/v20261226` (40 MB): 64 of 64 funds and 21 of 21
  CFTC yearly files, none missing, no event or line outside its window. Lead's files in `round3/lead`: `dl6.py`
  `cbfdcfe10588b046`, `chk6.py` `ec00215b8b091618`, `peek6.py` `aa76752c1172e9c2`, `map6.py`, `checks6.json`
  `80c31badfd2a5d0f`. The run went through the storage guard (1 GiB on D: declared).
- **Fund checks, all 64 pass:** 1,760 sessions each from 2017-01-03 to 2023-12-29, equal to the local SPY sessions
  (XLC from 2018-06-19, 1,393); no duplicate, unordered or missing date; no null close; no bad print; dividends all on
  sessions. Yahoo's SPY and QQQ closes equal the local files on every day; IWM's largest gap is 0.08%. Three splits
  (BIL, UNG, USO), closes already adjusted. CPER has 21 days with no volume. Seven funds pay nothing (CPER FXY GLD
  PPLT SLV UNG USO).
- **CFTC checks:** 365 weekly reports from 2017-01-03 to 2023-12-26 in each family, 52 or 53 a year, as of a Tuesday
  (a Monday in 6 holiday weeks), no market twice in a week. The 20 contract codes used below are present in the
  legacy report on all 365 weeks, except the Russell 2000 code (333 weeks from 2017-08-15).
- **No return has been computed on these data.** The rules below are the lead's, taken from published work with the
  settings fixed here; nothing is fitted. Builders build positions blind on rows to 2020-12-31 and compute no
  return. The lead runs each program to 2023-12-31 and scores every month with a position (71 or 72 months), on the
  study's bar.
- **Weaknesses, stated now:** the lead knows the broad course of markets in 2018-2023 (trend rules had a good 2022;
  speculators were short the yen while it fell), so rules were kept to published forms and ones whose result the
  lead could guess were left out (a sort of markets on the speculators' average position). The two publication
  delays below are from the lead's memory and must be checked before any pass is trusted. No borrow fee is charged
  on short fund positions.

**Shared book arithmetic for fund lanes.** Calendar: the downloaded SPY's sessions. A fund's daily total return is
(close + dividend of that day) / previous close - 1. Weights are set at the close of a rebalance session and held;
a fund with no close on a day or the next has weight 0 that day. Daily gain = sum of yesterday's weights x (total
return - cash), cash the 3-month yield of the day before / 100 / 252. Costs: 5 bp on every weight change, the
engine's drift charge at 5 bp, both doubled for the double-cost line. sigma = standard deviation of a fund's last 63
daily total returns (all present).

**Lane G, XA: four published cross-asset rules on 62 funds, monthly.** Classes: sectors (XLB XLC XLE XLF XLI XLK
XLP XLRE XLU XLV XLY); US broad (SPY QQQ IWM MDY MTUM USMV VNQ); countries (EFA EEM VGK EWJ EWG EWU EWC EWA EWZ EWW
EWY EWT EWH FXI INDA EWL EWS); bonds (IEI IEF TLH TLT TIP LQD HYG EMB MUB MBB BNDX AGG); commodities (GLD SLV USO
UNG DBC DBA DBB CPER PPLT); currencies (UUP FXE FXY FXB FXA FXC). BIL and SHY are left out as cash-like. At each
month's last session e, with closes on all of the last 253 sessions; positions are reached at the next close.
- **XA1, trend:** sign of the 252-session total return less cash over the same sessions; raw weight = sign / sigma /
  (funds of its class with a signal); weights = raw / sum of absolute raw.
- **XA2, relative strength inside each class:** total return from 252 to 21 sessions ago. In a class with at least 6
  ranked funds, long those ranked above 2/3 and short those at or below 1/3 (pct rank, method first). Inside a class
  each side's weights are in proportion to 1/sigma and sum to half the class's share; a class's share is in
  proportion to 1 / (mean sigma of its held funds); shares sum to 1.
- **XA3, yield:** dividends of the last 252 sessions / close, built as XA2, in the four paying classes only (sectors,
  US broad, countries, bonds).
- **XA4:** the mean of the weights of XA1, XA2 and XA3.

**Lane H, CT: two published readings of futures positioning, weekly, 20 markets.** Legacy report codes and funds:
13874A SPY, 209742 QQQ, 239742 IWM, 244042 EEM, 244041 EFA, 043602 IEF, 020601 TLT, 044601 IEI, 099741 FXE, 097741
FXY, 096742 FXB, 232741 FXA, 090741 FXC, 098662 UUP, 088691 GLD, 084691 SLV, 085692 CPER, 076651 PPLT, 067651 USO,
023651 UNG.
- Speculators' net position NS = (non-commercial long - non-commercial short) / open interest. z = (NS - mean of the
  market's last 52 reports, this one included) / their standard deviation; all 52 must be present.
- A report as of day T is used from the first session at least 7 calendar days after T; that session is a rebalance.
  Two delays: reports as of 2018-12-24 to 2019-02-26 are used from 2019-03-18, and those as of 2023-01-31 to
  2023-03-21 from 2023-04-10. A market whose latest usable report is as of more than 35 days before the session is flat.
- **CT1, with the speculators:** weight = clip(z, -2, 2) / 2 x (1/sigma) / (sum of 1/sigma over markets with a z).
- **CT2, against the speculators at extremes:** -1 where z is 1.5 or more, +1 where z is -1.5 or less, else 0, times
  the same 1/sigma share.
- The two bet opposite ways at extremes; both count as tries.

**Tries in round 4: 6** (luck alone: 0.6 clear the p part).

### Study 6 round 3, lane F: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round3/F`:** `RULES.md` `8cf2c0fe53481900`, `le.py` `b9bea500d65258b6`,
  `settings.json` `efd3bf0dbf508bc9`, `develop_log.json` `314fd062d28fdb3b`, `dev_table.json` `129123ac61057337`,
  `positions_dev.parquet` `bfd93e175b18081b`, `counts_dev.json` `ab171ac21c3f5037`, `models/ridge.json`
  `95043f28b94e8e46`, `models/lgb.txt` `6bff51cd82628c07`. Lead's files in `round3/lead`: `lechk.py`
  `7078c4b64635a598`, `lewf.py` `3a5069c67e8cdaa2`, the scorer `score7.py` `4e2da23e376fcb19`.
- **Built:** 34 features from closes, volumes and dividends, ranked across the month's names; 60,892 name-months,
  59,212 with a target. 21 settings (8 ridge, 12 boosted trees, 1 mix), each judged by the t of its walk-forward
  book on 2005-2016 (fit to year Y-1, predict year Y). Three candidates, fitted once on 1999-2016 and saved as text.

| Candidate | Chosen | Walk-forward 2005-2016, mean a month | t | At double cost | Months above 0 | Years above 0 |
|---|---|---|---|---|---|---|
| LE1 ridge | alpha 10, the 24 features without a 252-session window | +0.438% | 3.45 | +0.362% | 90 of 144 | 10 of 12 |
| LE2 boosted trees | 16 leaves, 300 rounds, 200 rows a leaf | +0.309% | 2.74 | +0.234% | 86 | 10 |
| LE3 mix | mean of the two ranks | +0.399% | 3.32 | +0.325% | 90 | 10 |

- **Lead's checks:** `le.py` read line by line: features use closes up to the month end, a training row is used only
  when its target ended by the cutoff, the positions mode reads the saved models and the given files alone and
  refuses a date after 2016 without the lead's flag. `lechk.py` rebuilt LE1's positions on 1999-2016 with its own
  feature code (window by window, from `RULES.md` and the saved coefficients): 492,505 non-zero cells each, none
  different, gap 0. `lewf.py` reran LE1's walk-forward with its own features, targets and fits: +0.437% a month, t
  3.44, +0.362% at double cost on the same 144 months (the builder: +0.438%, 3.45).
- **Stated before the score:** the development figure is on names that survived to 2017. LE1 leans on short windows
  (reversal and volume), the kind of pattern a survivors-only sample flatters most: a fallen name that is still in the
  file is one that recovered. 2017-2023 has no such lean. **3 tries** (luck alone: 0.3 clear the p part).
- **Correction to the plan:** the yield file named for these lanes (`followups/test3_inputs/dgs3mo.csv`) ends in 2016.
  The 2017-2023 score uses the engine's own file of the same series (`index_options/features/fred_graph/dgs3mo.csv`,
  lines outside 2017-2023 skipped by their date text). The lane G builder found this; no score had been run.
- **Slips:** the builder ran `python -c 1` once (a no-op) and left check files in its folder. The lead started python
  on standard input once to edit a script; the compute gate blocked it and nothing ran.

### Study 6 round 3, lane F results on 2017-2023 (scored once by the lead, 2026-12-26, after commit `aa4cc73d`): all three fail

Positions `positions_2017_2023.parquet` `2a2d977b3cbdce66` (669 names, 1,760 sessions, 77 to 79 month ends traded);
scores `score/scores_2017_2023.csv` `acc6ee805bf60e02`.

| Candidate | Months | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2018 | 2020 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LE1 ridge | 77 | -0.054% | -0.22 | 0.588 | -0.136% | -0.246% | 38 | -6.3% | +11.2% | -5.5% | -15.1% | **fail** |
| LE2 boosted trees | 79 | -0.061% | -0.30 | 0.616 | -0.142% | -0.202% | 34 | -6.9% | +11.3% | +2.9% | -11.5% | **fail** |
| LE3 mix | 77 | -0.051% | -0.21 | 0.584 | -0.131% | -0.223% | 42 | -7.1% | +8.3% | +0.8% | -14.9% | **fail** |

- **Lead's check after the score:** `lechk.py` rebuilt LE1's positions on 2017-2023: 192,191 non-zero cells each, none
  different. The largest correlation of a candidate's daily gains with a stored rule is 0.64 (S06), under the 0.8 line.
- **Data note:** 149,272 of 1,036,837 rows of the 2017-2023 stock file have no dividend field. A name with such a row
  in a window has no feature and no position; no held name lacked a return, and about 300 names a month were ranked.
- **Reading:** a learner with 18 years to learn from and a walk-forward t of 3.4 earned nothing on the next seven
  years. The development sample holds survivors only, and the pattern it found (buy what fell, on short windows) is
  the one that sample flatters. More years did not fix what four years could not.
- **Count:** Study 6: 21 tries, none clears. All studies: 872.

### Study 6 round 4, lane G: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round4/G`:** `RULES.md` `0b42beb6f24e846b`, `xa.py` `61e47be9d883a5ff`,
  `positions_cut.parquet` `e6ae850bd4e3f466`, `counts_cut.json` `476c3b504a0f2c58`. Inputs made by the lead with
  `round4/lead/prep6.py` `fbd015bf74ddb705`: `inputs/funds_to_2020.parquet` `6fb886fe1cc7b8a7` (the builder's),
  `funds_2017_2023.parquet` `faef574438db4c95`, `cot_to_2020.parquet` `606912588a255b15`, `cot_2017_2023.parquet`
  `80e5c89e5a6ed96d`. Lead's rebuild `xachk.py` and scorer `score8.py`, hashes in the commit that carries the results.
- **Built (rows to 2020-12-31, no return computed):** 35 month ends from 2018-01, positions from 2018-02-01. XA1
  holds a median 34 funds long and 27 short (net +0.22 of capital); XA2 22 and 19; XA3 17 and 14; XA4 31 and 30 at
  gross 0.65. Every rule's absolute weights sum to 1 (XA4 at most 1); XA2 and XA3 are dollar-neutral in each class.
- **Builder's readings:** a sign of exactly 0 counts in its class's number but gets no weight; rank ties are broken by
  symbol; weights are not rescaled when a fund is zeroed for a missing close; cash at a session is the last yield
  published on or before the session before it.
- **The cash file:** the builder found that the yield file named in the plan ends in 2016 and stopped; the lead named
  the engine's file and the builder finished XA1 and XA4. No other change.
- **Lead's checks:** `xachk.py`, written from the rule text, rebuilt all four rules on rows to 2020: 45,216, 30,135,
  22,785 and 45,216 non-zero cells, none different (largest gap 3e-17).
- **4 tries** (luck alone: 0.4). Scored on 2018-02 to 2023-12, 71 months.
- **Lead's program hashes for lanes G and H, fixed before any fund score:** `round4/lead/xachk.py` `6fe0d392bf5aac82`,
  `round4/lead/score8.py` `ddceed413c09d348`. (The message of commit `8c3a1682` carries a garbled line about these; this is the record.)

### Study 6 round 4, lane G results on 2018-02 to 2023-12 (scored once by the lead, 2026-12-26, after commit `3d868ad0`): all four fail

Positions to 2023 `positions.parquet` `2328b621776430f0` (71 month ends); scores `score/scores_2017_2023.csv`
`f244f4c43f05bed7`.

| Rule | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| XA1 trend | -0.082% | -0.43 | 0.665 | -0.104% | -0.244% | 31 of 71 | -3.9% | -0.4% | -3.9% | +3.4% | +5.2% | -6.1% | **fail** |
| XA2 relative strength | -0.031% | -0.29 | 0.613 | -0.064% | -0.125% | 31 | -3.7% | +0.8% | +1.3% | -2.3% | +4.2% | -2.5% | **fail** |
| XA3 yield | -0.055% | -0.69 | 0.750 | -0.071% | -0.127% | 32 | -1.0% | +0.8% | -5.6% | +1.1% | +5.1% | -4.3% | **fail** |
| XA4 mean of the three | -0.051% | -0.54 | 0.703 | -0.069% | -0.129% | 32 | -2.8% | +0.4% | -2.7% | +0.8% | +4.9% | -4.2% | **fail** |

- **Lead's checks:** the full run equals the builder's cut file on every cell to 2020-12-31, and `xachk.py` rebuilt
  all four rules to 2023 with no cell different (91,902, 61,008, 46,128 and 91,902 non-zero cells; largest gap 3e-17).
  `score8_test.py` `e9ffbe95cb42752d` checked the scorer on two books with a known answer (all in SPY; half SPY against
  half IEF, set once): mean and t equal to four decimals. Those two are tests of arithmetic, not rules.
- **Reading:** per unit of gross capital these books move little (costs 0.02% to 0.03% a month), and none earned
  anything. All four gained in 2022 and gave it back in 2018, 2020 and 2023. Trend, relative strength and yield
  across asset classes are published and crowded; on 62 liquid funds over these six years they paid nothing.
- **Count:** Study 6: 25 tries, none clears. All studies: 876.

### Study 6 round 4, lane H: handback and lead's checks (2026-12-26), before the score

- **Files (SHA-256, first 16), folder `round4/H`:** `RULES.md` `8e3112c7e5132b4d`, `ct.py` `69a70b2d95e86561`,
  `positions_cut.parquet` `6012f1f67bd25c1a`, `counts_cut.json` `13b5e302816eae0f`. Lead's rebuild
  `round4/lead/ctchk.py` `24e994ab75347905`; the scorer is `score8.py` `ddceed413c09d348`, as for lane G.
- **Built (rows to 2020-12-31, no return computed):** 208 weekly rebalances, the first with a position on
  2018-01-02; 150 (CT1) and 147 (CT2) carry a position. Median 20 markets take part; CT1 holds 10 long and 10 short
  at gross 0.51, CT2 3 long and 2 short at gross 0.27. Each of the 20 markets is flat for a stale report at 6
  rebalances, all in the first quarter of 2019.
- **Amendment to the rule, the builder's reading, adopted before the score:** a report's z uses its last 52 reports.
  Just after a publication delay the newest report is usable while delayed ones in its window are not yet. A z now
  counts at a session only when every report of its window is usable by then; otherwise the market is flat. This
  affects the rebalances of 2019-03-12 and 2023-04-04 only. The builder's truncation test (rebuild with nothing known
  after each rebalance date) shows 0 of 208 rebalances changed; with the amendment off it shows 1.
- **Other readings:** no z where open interest is 0 or the 52 reports span more than 364 days; dates before `--lo` are
  not read, so positions start a year after it.
- **Lead's checks:** `ctchk.py`, written from the rule text with the amendment, rebuilt both rules on rows to 2020:
  14,265 and 3,796 non-zero cells, none different (largest gap 2e-15); 120 stale market-weeks, as the builder counts.
- **2 tries** (luck alone: 0.2). Scored on 2018-01 to 2023-12, 72 months.

### Study 6 round 4, lane H results on 2018-01 to 2023-12 (scored once by the lead, 2026-12-26, after commit `99a665a4`): both fail

Positions to 2023 `positions.parquet` `94d609ba7bdf75fa` (364 rebalances); scores `score/scores_2017_2023.csv`
`852dfc449b4e0a4b`.

| Rule | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CT1 with the speculators | +0.024% | 0.35 | 0.365 | -0.014% | -0.049% | 32 of 72 | +2.4% | -0.3% | -0.7% | -1.5% | +3.7% | -1.8% | **fail** |
| CT2 against them at extremes | -0.098% | -1.78 | 0.960 | -0.129% | -0.136% | 33 | -2.6% | -0.4% | -1.5% | +0.5% | -3.8% | +0.8% | **fail** |

- **Lead's checks:** `ctchk.py` rebuilt both rules to 2023 with no cell different (28,845 and 7,675 non-zero cells);
  the full run equals the builder's cut file on every cell to 2020-12-29.
- **Reading:** following the speculators earned 0.02% a month before the double-cost line took it away; betting
  against them at extremes lost steadily, and its mirror image after costs would have made about 0.04% a month, far
  from the bar. Weekly positioning, a week late, says nothing usable about the next week in these 20 markets.
- **Round 4 closed:** 6 tries, none clears. Study 6: 27 tries. All studies: 878.

## Study 6 round 5: methods fixed on 2026-12-27, before any program is written

**Lane J, ML: mirror images of stock rules that lost steadily** (the suggestion received from session
`intraday-entry-exit`, its rule kept as written there).
- Data: the stored daily net gains of the 330 stock books of batches 2 and 3 (ids S and O; B to I), and each rule's
  average monthly cost (`costdrag` of the results tables, copied by the lead to `round5/inputs/costdrag.csv`; the
  builder sees no score). The timing rules are left out: their benchmark constant does not mirror.
- Selection on 2017-01 to 2020-12 only: a rule's live months run from its first month with a non-zero result; at
  least 24 are needed. Mirror month = -(stored month) - 2 x cost (3 x for the double-cost line). Keep every mirror
  whose t over its live months is 1.66 or more.
- **ML1:** the kept mirrors in equal parts, unchanged over 2021-01 to 2023-12, with 10 bp of capital to set up (20 bp
  at double cost). **ML2:** the unmirrored rules with a t of 1.66 or more, held the same way (double cost: stored
  month - cost). **ML3:** both sets together in equal parts. No rule kept means no position.
- Weak points, stated now: the cost is an average over 2017-2023, not each day's, so a pass needs an exact rebuild
  from positions; several ids are one signal list in different forms; the idea came from a count of losers over all
  of 2017-2023, which includes the test years.

**Lane K, RH: regime models for SPY developed on 1999-2016.**
- Inputs: SPY's daily closes and dividends only (the pre-2017 Yahoo file; from 2017 the local file), nothing else.
- Models, at most four candidates RH1 to RH4, of the kinds of lane C: a hidden Markov model with two or three
  states, a Markov-switching variance model, a change-point detector. Each is refitted on all earlier days only at
  each decision day (weekly or monthly, fixed before any gain is computed) and holds SPY when the calm state is the
  likelier one, cash otherwise. Settings from a grid of at most 12 a model, chosen on the gains of 2001-2016 (the
  first two years are warm-up) by a rule written before any gain is computed.
- Scored as the engine scores SPY timing: the wanted share is reached at the next close; gain = share x (SPY total
  return - cash) - 0.5 bp on changes - k x (SPY total return - cash), k the ratio of the two volatilities over the
  scored span. The lead runs each frozen candidate on 1999-2023 (its history continues through 2016) and scores
  2017-01 to 2023-12, 84 months, on the study's bar.
- Weak points, stated now: the benchmark constant is set with hindsight, as in every timing rule of these studies;
  the lead knows SPY's course in 2017-2023.

**Tries in round 5: at most 7** (luck alone: 0.7 clear the p part).

### Study 6 round 5, lanes J and K: handbacks and lead's checks (2026-12-27), before the scores

**Lane J (mirror images).**
- **Files (SHA-256, first 16), folder `round5/J`:** `RULES.md` `2807da869351239a`, `ml.py` `fa1792855d2aa406`,
  `selection.json` `835936d455cdaa7f`; the lead's `inputs/costdrag.csv` `5fc6d4e03f4eda09` (330 rules, every cost
  above 0) and `round5/lead/mlchk.py` `21a6dd636feaca6d` (own selection, and the scorer).
- **Selection on 2017-2020:** 330 rules read over 1,007 sessions; 6 have fewer than 24 live months; of the 324, 13
  mirrors reach t 1.66 (ids C 1, F 1, G 3, H 4, I 2, O 2) and 6 unmirrored rules do (B 1, C 2, E 1, H 1, S 1); none
  is in both lists.
- **Lead's check:** `mlchk.py select` rebuilt both lists from the raw series: equal, name for name.
- **Stated before the score:** luck alone puts about 16 of 324 above t 1.66 on each side. 13 mirrors and 6 winners
  are fewer than that, so 2017-2020 shows no surplus of steady losers once the mirror pays its costs. **3 tries.**

**Lane K (regime models for SPY).**
- **Files, folder `round5/K`:** `RULES.md` `efd1748130c3d693`, `rh.py` `89b9bc18b74d56c2`, `settings.json`
  `b8539af84249a2f9`, `develop_log.json` `444d6766c2818470`, `positions_dev.parquet` `c132749605c08740`,
  `counts_dev.json` `14fa1c7d3891891a`, `dev_table.json` `f41ad3ac858f7108`. Lead's `round5/lead/rhchk.py`
  `9affcd24fbd33648` and scorer `score9.py` `e086e735e610382e`.
- **Built:** 48 settings (12 a model), every refit on earlier days only, no random numbers; the chosen setting of
  each model is the one with the largest t on 2001-2016 among those in SPY 5% to 95% of days.

| Candidate | Chosen | 2001-2016 mean a month | t | At double cost | Days in SPY | Switches | Benchmark share k |
|---|---|---|---|---|---|---|---|
| RH1 two-state hidden Markov, weekly | sticky prior 10,000, 5-day average | +0.134% | 0.82 | +0.133% | 70% | 29 | 0.59 |
| RH2 three-state hidden Markov, monthly | prior 3,000, 21-day average, out when the wild state leads | +0.117% | 0.76 | +0.117% | 87% | 9 | 0.74 |
| RH3 switching variance, weekly | two regimes, 21-day average | -0.005% | -0.03 | -0.006% | 77% | 27 | 0.65 |
| RH4 change-point alarm, weekly | rise of 1.5 in variance, bar 10, out 63 sessions | +0.145% | 0.87 | +0.144% | 77% | 18 | 0.69 |

- **Lead's checks:** `rh.py` read: reads carry both date bounds, the history is joined at the end of 2016 only when
  the lead's flag is set, each decision uses days up to its own close. `rhchk.py` rebuilt RH4 decision by decision
  from `RULES.md` on 1999-2016: 4,529 sessions, 3,298 in SPY in both, no day different.
- **Stated before the score:** with 16 years that hold two crashes, the best of 48 settings reaches a t of 0.87.
  Nothing here was strong even in development. **4 tries.**
- **Scoring note:** the scorer joins the history at 2016-12-30, so the first two sessions of 2017 carry the share
  held before; the engine's own function would start flat. Cash and returns for 2017-2023 are the engine's.
- **Builders' slips:** lane K edited `rh.py` after the development run to silence a warning (same behaviour; the
  positions were made with the edited file, whose hash is the one above) and left rerun and log files in its folder.

### Study 6 round 5 results (scored once by the lead, 2026-12-27, after commit `7912d97e`): all seven fail

**Lane J on 2021-01 to 2023-12** (`J/score/scores_2021_2023.csv` `c34e209c23613a07`):

| Book | Rules held | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ML1 mirrors of steady losers | 13 | -0.156% | -0.45 | 0.672 | -0.237% | -0.531% | 17 of 36 | -2.9% | -10.0% | +7.3% | **fail** |
| ML2 steady winners | 6 | -0.290% | -1.57 | 0.937 | -0.360% | -0.489% | 12 | -3.6% | -3.3% | -3.5% | **fail** |
| ML3 both | 19 | -0.198% | -0.75 | 0.769 | -0.276% | -0.489% | 16 | -3.1% | -7.9% | +3.9% | **fail** |

**Lane K on 2017-01 to 2023-12** (positions to 2023 `K/positions.parquet` `41b0627ac08b5a06`; scores
`K/score/scores_2017_2023.csv` `79ac39eafea31df3`):

| Candidate | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | Days in SPY | 2020 | 2022 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| RH1 two-state hidden Markov | +0.154% | 0.54 | 0.294 | +0.153% | -0.077% | 50 of 84 | 64% | -8.9% | +6.7% | **fail** (p, best 3) |
| RH2 three-state hidden Markov | -0.186% | -0.89 | 0.724 | -0.186% | -0.239% | 57 | 97% | -21.5% | -0.7% | **fail** |
| RH3 switching variance | -0.329% | -1.02 | 0.842 | -0.330% | -0.578% | 48 | 68% | -38.4% | +11.4% | **fail** |
| RH4 change-point alarm | +0.128% | 0.44 | 0.332 | +0.128% | -0.115% | 51 | 66% | -14.5% | +0.7% | **fail** (p, best 3) |

- **Lead's checks:** lane K's run to 2023 equals the builder's file on all 4,529 sessions to 2016 for all four
  candidates; `rhchk.py` rebuilt RH4 to 2023 with no day of 6,289 different; `score9_test.py` `509f1873ace6d1b9`
  recomputed all four scores by plain loops: same mean, t and k. Lane J's selection was rebuilt before the score and
  its three books are plain averages of the stored months.
- **Reading, lane J:** rules that lost steadily in 2017-2020 did not go on losing, and rules that won steadily did
  not go on winning: both books lost. A rule's past record, either way up, says nothing about its next three years.
- **Reading, lane K:** every model was caught by 2020, in SPY for the fall and out for the rebound. Sixteen years of
  development did not help; the two that ended above 0 owe it to 2017 and 2021-2022 and fail without three months.
- **Round 5 closed:** 7 tries, none clears. Study 6: 34 tries. All studies: 885. Lane E (round 3) is still running.

### Study 6 round 3, lane E: handback, lead's checks and a data trap (2026-12-27), before any score

- **Files (SHA-256, first 16), folder `round3/E`:** `RULES.md` `60cd9b9273126160`, `sh.py` `c5ac882c577087c9`,
  `finalists.json` `13f43753cddde34e`, `search_log.json` `4e0e31c1eb9feb14`, `positions_dev.parquet`
  `1e0e6506eb8d0b19`, `counts_dev.json` `42a8372bdf9b2dfd`, `dev_table.json` `b8e898c6ba4714c3`. Lead's
  `round3/lead/shchk.py` `770719364a0a4e2f`.
- **Search:** 20,000 formulas, 50 generations, one seed. All 50 of the fittest stay above 0 at double cost on
  2011-2016; 49 are dropped as copies (daily gains correlated above 0.7 with one ranked higher). **One finalist:
  SH1 = the highest, over 126 sessions, of the lowest, over 63, of the 126-session high of the close; long the lowest
  fifth, short the highest.** It is the share-price level, smoothed.
- **Development figures:** 1999-2010 +1.280% a month, t 8.73 (double cost +1.254%); 2011-2016 +0.432%, t 3.60
  (double cost +0.411%); above 0 in every year from 2000.
- **Lead's rebuild:** `shchk.py` rebuilt SH1's positions on 1999-2016 with plain pandas and the fixed book: 470,065
  cells, none different, hedge equal; 201 month ends traded from 2000-04-03.
- **The trap, found by the builder and confirmed by the lead from the rows:** the Yahoo closes are adjusted for
  every later split up to the day of the download (December 2026). In the file Apple closes 2016 at 28.955 and
  Nvidia at 2.6685; as traded they closed near 115.82 and 106.74 (the lead's memory, not a file), exactly 4 and 40
  times more: Apple's split of 2020, Nvidia's of 2021 and of 2024. A low price in this file marks a share that went
  on to split, that is, one that went on to rise. All 50 of the fittest formulas use the close level. **SH1's
  development result is hindsight, not a finding.**
- **What this does and does not touch:** returns, dollar volume (close times volume) and dividend yield do not change
  when both sides are adjusted alike, so rules built on those are not affected: the S09 book, lane F's 34 features
  (none is a price or share-volume level) and lane K. A rule that ranks names on a raw close, a raw share volume or
  a raw dividend amount is affected. The development file also carries facts dated after 2023 this way (the 2024
  split); no row dated after 2016 was read from it.
- **Decision, fixed before any score:** SH1 cannot be a lead whatever it scores. It is still run once on 2017-2023
  as the method text says, and the number is logged as a measure of the trap in the 2017-2023 file, with two checks
  made first and logged: how many names' closes in that file differ from the as-traded price in the option file
  (`S`), and the rank correlation of SH1's signal with the as-traded price (the PR1 repeat test, line 0.6).
- **Round 6 planned:** the same search with inputs that later splits cannot move; its method text follows before
  any program is written.
- **Builder's slips, as reported:** one empty `python -c`; `jq` tried (not installed); a repeat of the search still
  running at the hand-back, which will rewrite `finalists.json` and `search_log.json` in place (the lead compares
  the hashes); a cache size changed before the search; two extra modes in `sh.py`; no file hashes handed back.

### Study 6 lane E: the same trap in the 2017-2023 file, measured before the score (2026-12-27)

No return was computed. `sh.py positions` (frozen, `finalists.json` still `13f43753cddde34e`) wrote
`E/positions_2017_2023.parquet` `94ab2d8e46e22724`; `shchk.py` rebuilt it: 167,072 cells, none different; 68 month
ends traded from 2018-05-01.

- **The 2017-2023 stock file is adjusted the same way.** Apple opens 2017 at 29.04 and Nvidia at 2.55 in
  `stk.parquet`, a quarter and a fortieth of the traded price. Against the as-traded price in the option file (`S`,
  225 names): at the end of January 2017, 21 of 174 names trade at 1.4 times the file's close or more (they split
  later) and 4 at 0.7 times or less (later reverse splits); at the end of 2023 it is still 9 and 4 of 222, the
  largest 50 times, so **the file's price level carries splits dated after 2023.**
- **Repeat test (line 0.6, fixed for RT1):** the rank correlation of SH1's signal with the as-traded price is -0.71
  at the median of 68 month ends (range -0.89 to -0.63). SH1 is PR1 with the sign turned, plus hindsight: its
  correlation with the later-split factor is +0.15 (range +0.05 to +0.26), so its long side leans to names that
  went on to split.
- **The two files meet cleanly:** of the 403 names in both, the first close of 2017 is within 10% of the last close
  of 2016 for 399 and at 1.4 times or more for one; median dollar volume in January 2017 is 0.99 of December 2016's
  and within a factor of 3 for all 401 with volume. Returns and dollar volume can be joined across the two files.
- **For the earlier studies:** any stored rule that ranks on the raw close or raw share volume of `stk.parquet` had
  this lean. PR1 used the option file's as-traded price and is clean. No rule that leaned on it is carried as a
  lead: RR1 is built on fund returns.
- **Fixed before the score:** SH1's number is a measure of the trap, not a candidate result.

### Study 6 lane E result (scored once by the lead, 2026-12-27, after commit `ca980447`): a pass on paper, void

`E/score/scores_2017_2023.csv` `64f9600fe4a1edc8`, 2018-05 to 2023-12, 68 months:

| Rule | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | Bar | Standing |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SH1 lowest smoothed price long, highest short | +0.410% | 1.58 | 0.060 | +0.377% | +0.203% | 39 of 68 | -1.0% | +0.5% | +2.2% | +5.8% | +16.2% | +4.3% | clears all four | **void: hindsight** |

- **Standing, as fixed before the score:** not a lead and not a candidate. Both price files rank a share lower if it
  split later, so the long side holds names already known to have risen. PR1, the same idea on as-traded prices
  with the sign turned, made -0.137% a month. Largest correlation with a stored rule: 0.59 (B20).
- **Control, fixed now, before it is run** (`round3/lead/shdiag.py` `e5ccbf62ad433524`): on the names that have an as-traded
  price in the option file at the month end, two books with the same names and months: **SHb**, SH1's signal as it
  is, and **SHa**, the same signal times as-traded price over file close, which is the price level a trader saw
  that day. Scored once each with `score7.py`. The gap SHb less SHa is what hindsight added. These are two more
  looks at 2017-2023 and are counted as tries; neither can be a lead from this study (SHa is PR1 turned over).
- **Count:** Study 6: 35 tries. All studies: 886.

### Study 6 lane E control (run once by the lead, 2026-12-27, after commit `3bac5917`): the pass was hindsight

`round3/lead/diag/positions.parquet` `bafa957891e6ee2c`, `diag/score/scores_2017_2023.csv` `6d2fdfd03bbee26d`. Same
names (a median of 160 ranked, 32 a side), same 68 months; the two books differ in 38,059 of 90,701 cells.

| Book | Mean a month | t | p | At double cost | Without best 3 | 2020 | 2021 | 2022 | 2023 | Bar |
|---|---|---|---|---|---|---|---|---|---|---|
| SHb, the file's price level (knows later splits) | +0.693% | 2.55 | 0.006 | +0.661% | +0.474% | +4.2% | +9.5% | +18.8% | +11.0% | clears |
| SHa, the price level seen that day | +0.217% | 0.61 | 0.274 | +0.185% | -0.036% | -13.1% | +12.8% | +18.4% | -0.9% | **fails** |

- **Reading:** knowing later splits adds about 0.48% a month. Without it the formula is "buy low-priced shares",
  which fails, as PR1 already showed. **SH1 is void and lane E found nothing.**
- **Rule for every later lane:** no raw close, raw share volume or raw dividend amount may be compared across names.
  Returns, close times volume, dividend over price, and a price over its own past price are safe.
- **Count:** Study 6: 37 tries (SH1 and the two control books included), none a lead. All studies: 888.

### Study 6 round 6 (the last), fixed before any program is written (2026-12-27)

**Lane E2, SX: the formula search again, on inputs later splits cannot move.**
- Everything as lane E (`round3/E/RULES.md` `60cd9b9273126160`: book, operators, windows, depth, seed, 20,000
  formulas, fitness on 1999-2010, finalist rule on 2011-2016, at most five) except the five inputs: the daily total
  return; close times volume; the dividend over the previous close; the close over its 126-session high; the close
  over its 126-session low.
- A guard the program must pass before the search and again on the 50 fittest: with every name's closes and
  dividends multiplied by a different constant and its volumes divided by it, every input and every book is
  unchanged.
- The lead runs the frozen finalists on the 2017-2023 files and scores from the first month with a position
  (about January 2019, since a formula can look back 504 sessions) to 2023-12, on the study's bar.

**Lane M, LM: three long-memory rules, fixed here from published or common practice; nothing is fitted.**
- History: the 1999-2016 file and the 2017-2023 file joined name by name (checked above: 399 of 403 shared names
  meet within 10%, dollar volume agrees). The two files are not chained: the first session of 2017 has no return
  for any name, so January 2017's month return lacks that one session for all. A month's return is the sum of its
  daily log total returns and is missing if any other session lacks one.
- At each month end, for the month that follows (S09 book: top 300 by dollar volume, at least 50 ranked, long the
  top fifth, short the bottom fifth, SPY hedge):
  - **LM1 long-term reversal:** long the lowest return over the 48 months that end 12 months back (months 13 to 60
    before the holding month), short the highest. All 48 needed.
  - **LM2 seasonality:** long the highest average return in the holding month's calendar month over the previous 10
    years, short the lowest. At least 5 of the 10 needed.
  - **LM3 dividend growth:** among names that paid a dividend in the 12 months that ended five years ago, long the
    highest ratio of the last 12 months' dividends to those, short the lowest. Both 12-month spans complete.
- The builder reads 1999-2016 only, computes no gain, and proves the join on that file alone with the seam moved to
  2011. The lead runs to 2023 and scores 2017-01 to 2023-12, 84 months, with `score7.py`, on the study's bar.
- **Weaknesses, stated now:** the history holds only names alive in January 2017, which is the right set for a book
  that starts in 2017. Four shared names do not meet cleanly at the seam; LM3's ratio is wrong for them in the
  months that span it. 132 names of the 2017-2023 file have no dividend field and are never ranked.
- **Tries:** at most 5 and 3. After this round the study stops.

### Study 6 round 6, lane M: handback and lead's checks (2026-12-27), before the score

- **Files (SHA-256, first 16), folder `round6/M`:** `RULES.md` `bfaaf3ac3a0981a4`, `lm.py` `5b7b7eff03d5b948`,
  `positions_dev.parquet` `0e2af5efa2f94f0a`, `counts_dev.json` `279a53dcefe40981`, `selftest.json`
  `8343b500cb039c20`. Lead's `round6/lead/lmchk.py` `ec0701c310603743`.
- **Built on 1999-2016, no gain computed:** LM1 and LM2 trade 155 month ends from 2004-01 (a median of 268 names
  ranked, 54 a side); LM3 trades 143 from 2005-01 (178 ranked, 36 a side).
- **Builder's self-tests:** with the seam moved to 2011 on the old file, no cell differs before it; with every
  name's prices and dividends rescaled, no cell differs in any rule; a run past 2016 without the lead's flag is
  refused before any read.
- **Amendment, adopted before the score:** LM3's ratio is rounded to 10 significant digits before ranking. Names
  with unchanged dividends have a ratio of exactly 1, and without the rounding their order hung on the last bit of
  the arithmetic (the rescaling test showed 69 cells moving). It changes only how exact ties are ordered.
- **Lead's checks:** `lm.py` read: both files are read with their own date bounds, the seam session carries no
  return, month sums and windows are as the rule text. `lmchk.py`, written before the handback from the rule text
  with month-by-month sums, rebuilt all three rules on 1999-2016: 342,389, 342,389 and 206,890 cells, none
  different, hedges equal.
- **Builder's slips, as reported:** the storage guard's status run with the system python; `RULES.md` amended after
  the first self-test (the rounding); two runs wrapped in `/usr/bin/time`; one run that failed on a syntax error; a
  temporary diagnostic option, removed.

### Study 6 round 6, lane M results (scored once by the lead, 2026-12-27, after commit `18339943`): all three fail

Positions on the joined history to 2023 `M/positions.parquet` `a3f26475caa68ecc` (seam session 2017-01-03);
`M/score/scores_2017_2023.csv` `4e2f96c1a00075f0`; 2017-01 to 2023-12, 84 months.

| Rule | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2020 | 2021 | 2022 | 2023 | Nearest stored rule | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LM1 long-term reversal | -0.090% | -0.31 | 0.621 | -0.129% | -0.379% | 36 of 84 | -13.1% | +9.7% | +27.0% | -7.2% | 0.55 (O09) | **fail** |
| LM2 ten-year seasonality | -0.119% | -0.65 | 0.739 | -0.216% | -0.272% | 38 | +5.1% | -5.4% | -11.0% | +6.5% | 0.50 (C41) | **fail** |
| LM3 five-year dividend growth | -0.011% | -0.06 | 0.523 | -0.044% | -0.135% | 41 | -3.0% | +0.7% | -4.0% | -6.0% | 0.48 (G08) | **fail** |

- **Lead's checks:** the frozen `lm.py` (`5b7b7eff03d5b948`) run to 2023 equals the builder's file on every row to
  2016-12-29 (345,641, 345,641 and 209,890 rows); `lmchk.py` rebuilt all three on the joined history to 2023:
  519,470, 519,470 and 331,449 cells, none different, hedges equal.
- **Reading:** long-term reversal is the value trade under another name: it lost four years running and won 2021
  and 2022. Seasonality and dividend growth are noise around zero. Long history adds nothing here.
- **Count:** Study 6: 40 tries, none a lead. All studies: 891. Lane E2 is still running.

### Study 6 round 6, lane E2: guard amended before any formula is evaluated (2026-12-27)

- The rescaling guard stopped the search before it began: 8 cells of the return input differ by more than 1 part
  in a billion between the two copies. All 8 are returns near 0.0000000045, where the two copies differ by 2e-16:
  rounding, not scale. The other four inputs, the universe and the betas are identical.
- **Amendment by the lead:** a cell passes if its absolute gap is 1e-12 or less, or its relative gap 1e-9 or less.
  The test on the 50 fittest books after the search is unchanged. Nothing had been evaluated.
- Lane E's repeat of the old search finished with the same `finalists.json` (`13f43753cddde34e`): the search is
  repeatable.

### Study 6 round 6, lane E2: handback and lead's checks (2026-12-27), before the score

- **Files (SHA-256, first 16), folder `round6/E2`:** `RULES.md` `db7b3e49037ae5d5`, `sx.py` `bf4b5aa124f16952`,
  `scale_check.json` `08c67692b9f69cd9`, `search_log.json` `b989bef458297f5d`, `finalists.json` `cf1ba76436244897`,
  `positions_dev.parquet` `d808231770ea889d`, `counts_dev.json` `109a92aaa1a363f4`, `dev_table.json`
  `350d529780a89f95`. Lead's `round6/lead/sxchk.py` `c0f71cd4169bea19`.
- **Search:** 20,000 formulas, 346 invalid. Of the 50 fittest, 46 stay above 0 at double cost on 2011-2016; 45 of
  those are dropped as copies. **One finalist: SX1 = the lowest dollar volume of the last 5 sessions, divided by
  the sum of two distance-from-high terms (a number near 2); long the lowest, short the highest.** In plain words:
  long the least-traded fifth of the 300 most-traded names, short the most-traded fifth.
- **Development figures:** 1999-2010 +1.046% a month, t 6.19 (double cost +1.009%); 2011-2016 +0.183%, t 1.44
  (double cost +0.141%). By year: +9% to +28% in 2000-2006 and 2009-2011, about 0 in 2007-2008, +3%, +2%, +1%, -5%,
  +2% in 2012-2016.
- **Guard:** with every name rescaled, no input cell fails, the universe and betas are the same, and none of the 50
  fittest books moves by a cell. The search cannot have used later splits.
- **Lead's rebuild:** `sxchk.py`, written before the handback with plain pandas frames, rebuilt SX1 on 1999-2016:
  478,416 cells, none different, hedge equal; 204 month ends traded.
- **Stated before the score:** SX1 is a size rule. Its 1999-2010 result leans on the file holding only names that
  survived to 2017 (weakness 1 of round 3): a small name that survived did well by definition. The gain fades to
  nothing by 2012-2016. Nothing is expected on 2017-2023, when the largest names led.
- **Builder's slips, as reported:** the old lane's repeat log opened twice after the new limits; the guard run three
  times; `sx.py` copied from `sh.py` and edited; C: fell to 4.7 GiB free during the run (the lane wrote about 1 MB).

### Study 6 round 6, lane E2 result (scored once by the lead, 2026-12-27, after commit `04bcd1b4`): fails

`E2/positions_2017_2023.parquet` `f9e2f35b2ce27580` (rebuilt by `sxchk.py`: 177,815 cells, none different; 72 month
ends traded from 2017-12-29); `E2/score/scores_2017_2023.csv` `380be4f8f5b708bc`; 2018-01 to 2023-12, 72 months.

| Rule | Mean a month | t | p | At double cost | Without best 3 | Months above 0 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SX1 least-traded long, most-traded short | -0.205% | -1.06 | 0.848 | -0.263% | -0.314% | 37 of 72 | -0.3% | -4.3% | -1.9% | -2.5% | +1.6% | -7.4% | **fail** |

- **Reading:** with later splits shut out, the best the search could find on 18 years was a size rule, and that was
  the survivor lean of the old file. It lost in five of six years. Largest correlation with a stored rule: 0.47.

### Study 6 closed (2026-12-27): six rounds, 41 tries, no lead

| Round | Method | Tries | Best | Outcome |
|---|---|---|---|---|
| 1-2 | Combinations of the 600 stored rules, formula search, learner on 46 features, regime models; fitted 2017-2020, scored 2021-2023 | 18 | change-point rule on QQQ, p 0.17 | none clears |
| 3 | Learner on 34 features, developed on 1999-2016 | 3 | -0.05% a month | none clears |
| 3 | Formula search on 1999-2016 and its control | 3 | +0.41% a month, p 0.06, void | split hindsight; +0.22% (p 0.27) without it |
| 4 | Four published cross-asset rules on 62 funds; two rules on CFTC positioning | 6 | +0.02% a month | none clears |
| 5 | Mirrors of steady losers; four regime models for SPY | 7 | +0.15% a month, p 0.29 | none clears |
| 6 | Long-term reversal, seasonality, dividend growth on the joined history; formula search on split-proof inputs | 4 | -0.01% a month | none clears |

- **All studies: 892 logged rules. One small candidate, unchanged: RR1, about 0.8% of capital a year.**
- **What the study adds:** a longer history and other asset classes do not help. Rules that looked strong on
  1999-2016 (t of 3 to 9) made nothing on 2017-2023, the learner included. The one pass on paper was a data trap.
- **Data traps for later work:** (1) in both stock files the close, share volume and dividend amount of a row are
  adjusted for splits dated after it, up to the day the file was made; never compare them across names. (2) The
  1999-2016 file holds only names alive in January 2017; size and distress rules look good there for that reason.
  (3) The yield file under `followups/test3_inputs` ends in 2016; the engine's `fred_graph` file covers 2017-2023.
- **Open, unchanged:** release-day rule L4e, credit-spread, high-yield and option-flow rules unbuilt for lack of
  data; the two CFTC publication-delay dates in lane H's rule are from the lead's memory; the study-4 folders on D:
  are not in the storage catalog; 15 unmerged branches left as they are.
- **Storage:** C: fell to 4.7 GiB free during the last round, under the guard's 5 GiB reserve. The study's lane
  folders hold a few MB; the downloads (40 MB) are on D:. Nothing was deleted and no reserve was changed.
