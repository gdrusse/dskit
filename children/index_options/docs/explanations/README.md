# index_options explanations

## TL;DR

The current work is option mispricing (Path A0011): a statistical test flags
cells of single options, a forecast (market probability plus a classifier's correction) gives each
flagged option a probability of finishing in the money, and a copula, decided but not built, joins them
into scenarios (A0012, A0013, A0014). The iron condor is no longer the only
structure: it remains below as the synthetic S0 payoff example. Nothing here
proves profit or that quotes could fill.

## Current documents

| Document | What it defines |
|---|---|
| [option-miscalibration-test.pdf](option-miscalibration-test.pdf) | The cell test: data, cells, sides, the statistic, the correction, the yearly procedure (A0012) |
| [itm-forecast.pdf](itm-forecast.pdf) | The in-the-money forecast: features, the flat and smile market probabilities, the correction model, the rule, and how an option and a model are scored (11 December; replaces the classifier document) |
| [joint-scenarios-design.pdf](joint-scenarios-design.pdf) | The Student t copula as designed on 7 December (A0014); what was built since is in `mio-inputs` and the memo of 10 December |
| [mio-inputs.pdf](mio-inputs.pdf) | Sets, symbols and inputs, and the formal definition of a scenario from the in-the-money forecast and the copula as built (third edition of 11 December: every contract symbol carries i, j, k in the superscript, stock, session and year in the subscript, one meaning and one index pattern per letter) |

Each PDF sits beside its `.tex` source. `mio-inputs` owns the symbols; the
other three still write some quantities as upright words or other letters,
mapped in its section "Symbols: what changed and what the other documents write".

## Earlier material

- [mio-glossary.md](mio-glossary.md): terms of the earlier MIO run reports (ADR-0283).
- [robust-condor-selection.md](robust-condor-selection.md): robust condor selection by hand.
- [archive/mio-chain-20261130/](archive/mio-chain-20261130/): the retired forecast-to-scenario chain.
- [archive/itm-classifier-20261207/](archive/itm-classifier-20261207/): the
  classifier document of 7 December (9 features, setting `r2_60`, Path A0013),
  replaced on 11 December by `itm-forecast`; `joint-scenarios-design`
  still cites it by its title.
- [archive/t-copula-20261127/](archive/t-copula-20261127/): the t copula
  implementation write-up of `julia/DskitCopulas`, its evidence and the draft
  excerpt it builds on (written 27 November, archived 8 December; its
  publication map and evidence records keep the pre-archive paths and hashes).

## Synthetic condor example (S0)

This example checks the arithmetic of a limited-loss four-option position.
It does not predict prices, prove profit, or establish that quotes could fill.

An option gives its buyer a contractual payoff. A put pays max(strike minus
settlement value, 0); a call pays max(settlement value minus strike, 0).
The strike is the contract's reference level. Expiry ends the contract.
European exercise is at expiry; cash settlement transfers money, not shares.
PM settlement uses the contract's declared afternoon settlement convention.
The multiplier converts index points into dollars; this invented product uses
100 dollars per point. One spread holds one of each of four legs.

An iron condor here buys the 480 put, sells the 485 put, sells the 515 call,
and buys the 520 call. Buying costs the ask (seller's quote); selling receives
the bid (buyer's quote). These invented quotes give:

1. Put-side credit = 4.20 received - 2.60 paid = 1.60 points.
2. Call-side credit = 2.80 received - 1.80 paid = 1.00 points.
3. Total credit = 1.60 + 1.00 = 2.60 points.
4. Entry cash = 2.60 * 100 * 1 spread = USD 260.
5. At settlement 500 all four intrinsic payoffs are zero.
6. Gross outcome = 260 + 0 = USD 260.
7. With USD 8 whole-outcome fees, net outcome = 260 - 8 = USD 252.

At 470, the bought put pays (480 - 470) * 100 = USD 1,000.
The sold put owes (485 - 470) * 100 = USD 1,500. Calls pay zero.
Net outcome = 260 + 1,000 - 1,500 - 8 = USD -248.
At 530 the call side similarly owes USD 500 net, yielding USD -248.

Each wing is five points wide. Maximum terminal loss before fees is
(5 - 2.60) * 100 = USD 240; after fees, USD 248. Unequal wings use the wider
wing for this bound. Positive cashflow is received; negative cashflow is paid.
Count scales all leg cashflows, while the configured fee is already the total.

Bid/ask sizes are quoted quantities, not guaranteed package fills. No margin,
early-exit, tax, financing or execution model is supplied. Known-at is a
synthetic availability claim; acquired-at is when DSKIT actually ingested it.
Their distinction matters before any historical research. Future tutorials
belong here and use the record-explanation procedure, not the research ledger.
