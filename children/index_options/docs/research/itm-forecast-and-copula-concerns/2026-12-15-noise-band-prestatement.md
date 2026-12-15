# All-day index trend rule (noise band): rules stated before the pull

Status: drafted by Claude Fable 5.2 and approved by the owner on 2026-12-14 (option 1,
as drafted). Nothing below was pulled or run before that approval; a change is a new note.

## Question

Does the published all-day trend rule on the S&P 500 (Zarattini, Aziz, Barbon, Swiss
Finance Institute paper 24-97, base version) earn more than nothing after a 1 bp round
trip on 2016-2023? Chosen in `2026-12-15-where-next-candidates.md`.

## What was already seen (disclosure)

- 2018-2022, 5-minute SPX levels: the sign of the move to 15:30, held to the close, earns
  +2.74 bps a trade gross, +0.0110 a quarter net, p 0.21. That half hour is part of this
  rule's return on days it holds a position.
- The paper's sample (2007 to early 2024) contains every judged quarter: this is a
  replication at our cost, not a test on data the authors never saw.
- Not seen: any SPX level before 15:30 for 2016-2017 or 2023; this rule on any year.
- The gamma test reported after the owner approved these rules and before this note was
  recorded (`2026-12-15-gamma-momentum-results.md`); the rules are unchanged. It weakens
  this candidate: the unconditional 15:30-to-close rule on 2017 and 2023 is -0.0069 a
  quarter, p 0.008, 0 of 8 quarters positive.

## Data (existing `option_quote_at` stream; no code change)

- Root SPXW, 2016-01-04 to 2023-12-29 (`end` 2024-01-01), `quote_times` 09:31 and each
  half hour 10:00 to 15:00: one new source config. 15:30 and 16:00 come from the gamma
  test's pull (`theta-spx-gamma-momentum v20261214`).
- Level `F(t, time)`: put-call parity forward `K + C_mid - P_mid` at the strike where
  `|C_mid - P_mid|` is smallest; both quotes need `bid > 0` and `ask > bid`. One expiry a
  day for all times: the nearest at least one calendar day away.
- Dry run on 2019-06 sizes the pull and checks 09:31: if fewer than 95% of its days give
  a level at 09:31, the open is 09:35 on every day. The pull starts after the gamma pull
  ends; every pull and export goes through `storage_guard`. Nothing dated 2024 or later
  is requested.

## Definitions

- `open(t) = F(t, 09:31)`; `close(t) = F(t, 16:00)`.
- Usual move `s(t, h)`, for each half hour `h` from 10:00 to 15:30: the mean, over the 14
  previous kept days, of `|F(d, h) / open(d) - 1|`.
- `upper(t, h) = max(open(t), close(t-1)) * (1 + s(t, h))`;
  `lower(t, h) = min(open(t), close(t-1)) * (1 - s(t, h))`.
- **Position**, decided at each `h` and held to the next: +1 if `F(t, h) > upper`, -1 if
  `F(t, h) < lower`, otherwise unchanged. Flat before 10:00 and from 16:00.
- **Day value**: the sum over half hours of position times the level's return, minus
  0.5 bp per unit of position change, the exit at 16:00 included. One unit of notional;
  no leverage, no sizing, no capital charge.
- Days dropped and counted: early closes; a missing level at any of the 14 times; fewer
  than 14 previous kept days; a missing `close(t-1)`.
- Quarter value: the sum of day values in the quarter.

## Rule

- **Judged on** 2016Q1 to 2023Q4 (32 quarters), run only after the gamma test reports.
- **Lead** when the mean quarter value is above 0 with sign-flip p
  (`dskit.pipeline.stats.sign_flip_test`, two-sided) at or below 0.10.
- A lead means: pipeline pieces under a decision-log entry, then one test on the sealed
  2024-2025 with the owner's approval. No lead: the lane closes and the recommendation is
  to hold the index.
- **Description only**: exit when the level re-enters the band (the paper's trailing stop
  without volume); exit at 15:30; costs 0.2 and 2 bps a round trip; by year; 2016-2017
  with 2023 alone; trades a day; against holding the index.

## Power (stated before the run)

Published: 6.2% a year at 10.9% volatility. At 1 bp a round trip the estimate is +0.009 a
quarter with a quarterly standard deviation near 0.055. Over 32 quarters the expected t
is 0.94, so the chance of a lead is about 0.22 if the published edge is true. A failure
says little; a lead needs an edge larger than published.

## Process

One Sonnet lane computes, a second rebuilds from the raw rows; the lead recomputes the 32
quarter values. No result before both agree.

## Sources

Zarattini, Aziz, Barbon, "Beat the Market: An Effective Intraday Momentum Strategy for
S&P500 ETF (SPY)", https://ideas.repec.org/p/chf/rpseri/rp2497.html (sections on the
noise area, entry at HH:00 and HH:30, exit at the opposite band or the close; table 2);
`2026-12-14-gamma-momentum-prestatement.md`; ThetaData v3 `option/history/at_time/quote`.
