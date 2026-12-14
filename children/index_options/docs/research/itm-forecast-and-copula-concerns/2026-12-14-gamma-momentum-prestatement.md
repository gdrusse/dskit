# End-of-day index momentum when dealer gamma is negative: rules stated before the pull

Status: draft by Claude Opus 5.5, 2026-12-14, awaiting the owner's approval. Nothing below
is pulled or run before that approval; after it, a change is a new note.

## Question

After option selling closed, the research of 13 December (`2026-12-13-thetadata-schemes.md`)
named one candidate: the S&P 500's move from the previous close to 15:30 continues into
the close, more so when option dealers are short gamma (Baltussen, Da, Lammers and
Martens, JFE 2021). Does that overlay earn more than nothing after costs on quarters
this lane has not looked at?

## What was already seen (disclosure)

- 2018-2022, from 5-minute SPX levels: the unconditional rule at 15:30 earns +2.74 bps a
  trade gross, +0.0110 a quarter net of 1 bp, p 0.21, 11 of 20 quarters; at 15:35
  +0.0070, p 0.36; down days only (post hoc) +0.0071, p 0.031. 2020 carries it.
- Not seen: any dealer-gamma figure, any SPX intraday level for 2016-2017 or 2023.
- 2023 has been viewed in other studies (stock options), never for this rule.

## Data (pulled through onboarding with existing streams; no code change)

- **Gamma.** Stream `option_eod` with `greeks` and `open_interest` for roots SPX and SPXW,
  2016-01-04 to 2023-12-29 (`end` 2024-01-01). New source config
  `configs/source-theta-spx-gamma.json`.
- **Index level at 15:30 and 16:00.** Stream `option_quote_at` for root SPXW,
  `quote_times` 15:30 and 16:00, same dates. New config
  `configs/source-theta-spxw-quote-at.json`. The level is the put-call parity forward
  `F = K + C_mid - P_mid` at the strike where `|C_mid - P_mid|` is smallest, on the nearest
  expiry at least one calendar day away; both quotes need `bid > 0` and `ask > bid`.
- Sizes are estimated in a dry run (one month of each) before the full pull; each pull
  and export goes through `storage_guard`. Nothing dated 2024 or later is requested.

## Definitions

- **Dealer gamma** for day `t`, known before the open of `t`: from the `option_eod` rows
  of day `t-1`, `G = sum over calls (gamma * OI) - sum over puts (gamma * OI)`, times
  `100 * S^2 * 0.01`, with `S` the rows' `underlying_price`; all expiries listed. The sign
  convention (dealers long calls, short puts) is an assumption, fixed here.
- **Signal.** `r1 = F(t, 15:30) / F(t-1, 16:00) - 1`. Position `sign(r1)` (zero if
  `r1 = 0`).
- **Trade.** Only when `G < 0`. Return `sign(r1) * (F(t, 16:00) / F(t, 15:30) - 1)` minus
  1 bp (round trip, SPY or ES at the close). One unit of notional; no capital charge.
- Days dropped and counted: early closes, a missing forward at either time, missing
  `t-1` close or `G`.
- Quarter value: the sum of daily net returns in the quarter.

## Rule

- **Judged on** 2016Q1-2017Q4 and 2023Q1-2023Q4 (12 quarters).
- **Lead** when the mean quarter value is above 0 with sign-flip p
  (`dskit.pipeline.stats.sign_flip_test`, two-sided) at or below 0.10.
- A lead means: write the pipeline pieces (gamma feature, intraday signal, quarterly
  score) under a decision-log entry, then one test on the sealed 2024-2025 with the
  owner's approval. No lead: the lane closes and the recommendation is to hold the index.
- **Description only**: the same on 2018-2022; the unconditional rule and the `G >= 0`
  days on all years; costs 0.5 and 2 bps; by year; share of days with `G < 0`.

## Process

One Sonnet lane computes, a second rebuilds from the raw rows; the lead recomputes the
12 quarter values. No result before both agree.

## Sources

`2026-12-13-thetadata-schemes.md`; Baltussen, Da, Lammers and Martens (JFE 2021)
https://www3.nd.edu/~zda/intramom.pdf; ThetaData v3 `option/history/greeks/eod`,
`open_interest`, `at_time/quote`.
