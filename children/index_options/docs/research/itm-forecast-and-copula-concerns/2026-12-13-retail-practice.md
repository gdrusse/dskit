# How individuals profit from options, and what that means for this project

## Question

Which individuals make money trading options, with what strategies, and under what
practical conditions (fills, fees, capital, taxes, assignment, liquidity)? The owner
asked on 2026-12-13, to bring the practicalities of profit into the project.

## Method

Three web research lanes (Claude Sonnet 5.5): evidence on retail accounts; strategies
with documented returns; practical frictions. Each claim was tagged by the lane as read
in the source, second-hand, or not opened. The lead (Claude Fable 5.2) re-opened the
sources behind the central claims; the last section says which were confirmed.

## Finding

**Who profits.**

- Most individuals lose, and option buyers lose most reliably. India's regulator (SEBI,
  2026 study of individual equity-derivatives traders): 88.1% of its sample lost in the
  latest year; 0.5% of traders active for five years profited in all five; 65.6% lost in
  every year. Experience did not help; more capital and less trading did.
- US retail flow in aggregate loses, mainly to trading costs and short-dated purchases
  (Bryzgalova, Pavlova and Sikorskaya, Journal of Finance 2023: options under a week
  have a 12.6% quoted and 6.6% effective spread). The selling side of that flow is
  positive after costs but not distinguishable from zero.
- Sellers lose less often and lose more when they lose. In SEBI's small sample of 105
  sellers, 43.8% lost, and the losers lost about 40 times what a losing buyer lost.
- A small minority wins persistently (Dutch broker data, Bauer, Cosemans and Eichholtz;
  Taiwan day traders, Barber, Lee, Liu and Odean, stocks not options). No study found
  ties their edge to a named option strategy.

**What has a documented record.**

- Selling options on an index. Cboe PutWrite index from January 2007 to October 2026:
  7.1% a year, volatility 10.7%, worst fall -32.7%, Sharpe 0.52; S&P 500 total return
  11.0%, 15.4%, -50.9%, 0.61. The index carries no trading costs. Covered calls on the
  index (BXM) are similar (Israelov and Nielsen 2014).
- The premium is an index effect. Carr and Wu (2009): mean variance risk premia are
  strongly negative for the stock indexes and insignificant for all but 3 of 35 stocks.
  Driessen, Maenhout and Vilkov: implied correlation 39.5% against realized 32.6% on
  the S&P 500; for 30-day options a zero premium is not rejected for 503 of 919 stocks
  and a positive premium is significant for 410; the average single-stock premium is
  marginal at 30 days (p 0.08) and gone at longer horizons. Their abstract adds that
  the correlation premium "cannot be exploited with realistic trading frictions".
- Published single-stock option signals (implied minus realized volatility,
  idiosyncratic volatility, skewness) are mostly reported at mid prices. One recent
  paper is reported to find none of 24 profitable after costs (not opened).
- No independent test was found for the popular retail methods (the "wheel", closing at
  half the credit or at 21 days, iron condors). What exists is broker or blog material.
- Sellers that failed did so on size and leverage: Allianz Structured Alpha lost over
  $5 billion in March 2020 (SEC release 2022-84); short-volatility notes lost over 90%
  in a day in February 2018.

**Practical conditions.**

- Fills. A marketable order pays roughly 50% to 100% of the quoted spread (Muravyev and
  Pearson 2020: 97% at trade time, older sample; Hendershott, Khan and Riordan:
  effective over quoted 0.38 in price-improvement auctions, 0.74 otherwise). Selling at
  the bid and buying at the ask is therefore pessimistic by up to about half the spread.
- Fees. About $0.65 a contract at the large US brokers, plus small clearing and
  regulatory fees; some closes at $0.05 or less are free. On a $0.30 option that is
  about 2% each way.
- Capital. FINRA Rule 4210: a short stock option needs the option value plus 20% of the
  stock less the out-of-the-money amount, with a floor of the option value plus 10%;
  broad indexes 15% and 10%. For a 90 put on a $100 stock at $1 that is about $1,100
  against $9,000 cash-secured: about 8 times less capital, for the same loss in dollars.
- Taxes. Broad index options are section 1256 contracts (60% long-term, 40% short-term);
  stock and ETF options are short-term for a writer. At top federal rates about 26.8%
  against 37%. (Reported by the lane from IRS Publication 550; not re-opened.)
- Assignment. SPX options are European and cash-settled; stock options can be assigned
  early and deliver shares. (Reported from Cboe and FINRA pages; not re-opened.)
- Corporate events. Takeovers, special dividends and adjustments hit a short book in
  single stocks and do not exist for an index.

## What it means for this project (the lead's reading)

- The premium that individuals and funds harvest is mainly in index options. This
  project sells on several hundred single stocks, where the literature finds the premium
  thin. That matches the tests of 12-13 December: no book beat cash on capital.
- Two of our assumptions are conservative and worth one controlled check each. Fills:
  the 2020-2022 payoff over premium is 1.18 at the bid and 0.96 at the mid, so the fill
  decides the sign. Capital: margin instead of cash-secured multiplies both the gains
  and the losses by about 8; it does not change which quarters lose.
- A route the evidence supports and this project has not tested: selling on the index
  (SPX or SPY), or holding the index against a book of single stocks.

## Verification by the lead

- Confirmed in the source: the Cboe factsheet figures; Carr and Wu ("insignificant for
  all but three of the 35 individual stocks"); Driessen, Maenhout and Vilkov (39.5%,
  32.6%, 503 of 919, and the 410 the lane left out); the SEC release; the frictions
  sentence of the Journal of Finance abstract.
- Confirmed from a summary of the rule page only: the FINRA 4210 percentages.
- Not re-opened by the lead: SEBI; Bryzgalova et al.; Bauer et al.; the fill studies;
  broker fee pages; IRS Publication 550; the Cboe SPX specification.
- Corrected: the lane wrote that single-stock premia are zero on average. The S&P 500
  sample shows a marginal positive average at 30 days and 410 significant stocks.
- Not found by any lane: after-cost returns of diversified single-stock option selling;
  out-of-sample tests of the published single-stock signals; effective spreads for SPX
  and SPY; how much size an individual can trade in far out-of-the-money stock options.

## Sources

- SEBI (2026), Trading Behaviour of Individual Traders in the Equity Derivatives Segment: https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233601328.pdf
- Bryzgalova, Pavlova, Sikorskaya (2023), Journal of Finance 78(6): https://lbsresearch.london.edu/id/eprint/2827
- Cboe PutWrite index factsheet, as of 31 October 2026: https://cdn.cboe.com/resources/indices/factsheet/CboeGlobalIndices_PUT-Index.pdf
- Carr and Wu, Variance Risk Premia (working paper of the 2009 RFS article): http://econwpa.ub.uni-muenchen.de/econ-wp/fin/papers/0409/0409015.pdf
- Driessen, Maenhout, Vilkov, The Price of Correlation Risk (working paper): https://www.netspar.nl/wp-content/uploads/061_Driessen.pdf ; abstract https://ideas.repec.org/a/bla/jfinan/v64y2009i3p1377-1406.html
- Israelov and Nielsen (2014), Covered Call Strategies: One Fact and Eight Myths, Financial Analysts Journal.
- Muravyev and Pearson (2020), Options Trading Costs Are Lower than You Think, Review of Financial Studies.
- Hendershott, Khan, Riordan, Option Auctions: https://faculty.haas.berkeley.edu/hender/Option_Auctions.pdf
- FINRA Rule 4210: https://www.finra.org/rules-guidance/rulebooks/finra-rules/4210
- IRS Publication 550: https://www.irs.gov/publications/p550
- SEC release 2022-84: https://www.sec.gov/news/press-release/2022-84
