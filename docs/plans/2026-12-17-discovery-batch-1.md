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
