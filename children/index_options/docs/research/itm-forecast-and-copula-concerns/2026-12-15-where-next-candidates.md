# Where next after option selling closed: candidates of 14 December

Researcher: Claude Fable 5.2 (research lead, owner's request).

## Question

Which direction is most likely to be profitable after costs, as a production-like system
(mixed integer optimization, machine learning or algorithmic trading), with the data in
hand and the ThetaData subscription (Stock FREE, Options STANDARD, Index FREE, Rate FREE)?

## Finding

**No proven edge. The owner chose A (all-day index trend rule); its rules are fixed in
`2026-12-15-noise-band-prestatement.md`.** Costs decide every candidate: single-stock
option spreads are fatal, so what remains trades the index at about 1 bp or faces a
retail counterparty.

| | Direction | Evidence | Data | MIO / ML |
|---|---|---|---|---|
| A | All-day SPX trend rule (Zarattini, Aziz, Barbon): trade SPY or ES when the index leaves its usual intraday range | Published base rule, unlevered: 6.2% a year, Sharpe 0.61, 2007-2024, costs near 0.15 bp a side, no independent replication (the 19.6% headline uses up to 4x leverage). At 1 bp a round trip: roughly +0.009 a quarter (estimate). Our last-half-hour slice: +0.0110 a quarter, p 0.21 | Half-hourly SPX level from SPXW quotes: can pull. Tradable SPY/ES quotes: cannot get | Algorithmic execution; ML for sizing only; no MIO |
| B | Kalshi S&P contracts priced from the SPXW chain | Kalshi takers lose about 22% after fees (Bürgi, Deng, Whelan); crypto_trading lane: +1 to +1.7c a contract in hindsight, no corrected pass | Kalshi API, SPXW quotes: can pull; liquid history is mostly 2024 on (sealed) [corrected 2026-12-16: daily contracts trade from May 2022; tested there, no lead] | Best MIO fit (whole contracts, fee rounding, nested strikes); small capacity |
| C | Buy straddles before earnings | +3.34% gross over 3 days (Gao, Xing, Zhang). Dead on costs, see below | In hand (EDGAR dates `ml-features-earnings v20261205b`, chains) | MIO would fit; no edge |
| D | Hold the index | SPY +0.0250 a quarter, p 0.025 (2008-2023): a premium, not alpha | In hand | Lot sizing only |
| E | Single-stock implied-volatility reversion (statistical_arbitrage) | Out-of-sample R² 0.24 at 20 sessions; traded through the same spreads; that lane's no-go stands | In hand | ML yes; weak |

- **Cost check for C (lead's own, quotes only, no outcome read):** dataset
  `ml-dataset-itm v20261211`, 2018-01-01 to 2022-12-31, `|z| < 0.25`, at most 35 days,
  17 excluded stocks out: 5,827,508 rows, 597 stocks. Median `opt_rel_spread` 0.122 (by
  year 0.095, 0.099, 0.178, 0.138, 0.102); per-stock median below 0.04 in 4 stocks, below
  0.02 in none. At the measured fill (0.683 of the half-spread each way) a round trip
  costs about 0.683 x 0.122 = 0.083 of the premium, against 0.033 gross.
- The estimate for A: 5,494 trades over about 4,280 days is 1.3 a day; raising the cost
  from about 0.25 bp to 1 bp a round trip takes about 2.4% a year from 6.2%.
- No ThetaData request was made (the gamma pull held the terminal). Nothing dated 2024 or
  later was read.

## Sources

Zarattini, Aziz, Barbon, Swiss Finance Institute paper 24-97
https://ideas.repec.org/p/chf/rpseri/rp2497.html; Baltussen, Da, Lammers, Martens (JFE
2021) https://www3.nd.edu/~zda/intramom.pdf; Gao, Xing, Zhang (JFQA 2018)
https://ideas.repec.org/a/cup/jfinqa/v53y2018i06p2587-2617_00.html; Bürgi, Deng, Whelan
(CESifo 2025)
https://www.ifo.de/en/cesifo/publications/2025/working-paper/makers-and-takers-economics-kalshi-prediction-market;
Diercks, Katz (FEDS 2026-010) https://www.federalreserve.gov/econres/feds/files/2026010pap.pdf;
`2026-12-13-thetadata-schemes.md`; `2026-12-13-fill-probe-results.md`; lane notes of
crypto_trading and statistical_arbitrage. Scratch script not kept.
