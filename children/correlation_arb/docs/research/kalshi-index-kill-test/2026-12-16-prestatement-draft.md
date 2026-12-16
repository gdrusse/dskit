## Question

Do Kalshi's daily S&P 500 range contracts trade far enough from the probability implied by
same-day SPXW options to profit after fees, on May 2022 to December 2023?

Status: **rules approved by the owner on 2026-12-16 ("Yes").** The details under "Fixed before any
price was read" were added the same day, after the approval and before any Kalshi price or result was read.

## Finding

**The test can run on history inside the allowed period; no live quote and no 2024+ data is
needed.** This replaces the forward paper test proposed on 2026-12-15, which said Kalshi's
liquid history is mostly 2024 on. That was wrong for the daily series (then `INXD`).

Checked 2026-12-16 with small requests that each named one event dated 2022 or 2023:

- Sampled mid-month days: no event from January to April 2022; events from May 2022 on, 8 to 15
  contracts each, 62,000 to 270,000 contracts traded a day. 17 of 20 sampled days from May 2022
  have an event (15 July 2022, 16 January 2023, a market holiday, and 15 September 2023 do not); August 2023 has 19 of 23
  weekdays.
- Last hour of three 2023 days: the contracts near the index have a two-sided quote in most
  minutes, median spread 1 to 5 cents. Far contracts have almost no quotes.
- The SPXW half-hour quotes already held (`index_options:raw:theta-spxw-noise-band:v20261215`,
  and the gamma store for 15:30 and 16:00) include the same-day expiry.

**Seen before the rules:** volumes, quote counts and spreads above. No result, settlement value
or profit was looked at. The October screens of this child used 2026 data and reached no
verdict on profit. The landscape survey cites a student project that found a signal in 2022,
fading by 2024.

## Rules (approved)

- **Events:** every `INXD` event closing 2022-05-01 to 2023-12-29, 20 months. Early closes and
  days without same-day SPXW quotes are dropped and counted.
- **Probability:** from same-day SPXW bid and ask at each half hour from 10:00 to 15:30, with the
  existing `OptionPriceCDF` and `CurveBinaryFairValue`. No bracketing strikes: no trade.
- **Kalshi price:** the 1-minute candle that ended by that time decides; the fill is the quote in
  the candle one minute later, at the ask to buy YES and at 1 minus the bid to buy NO.
- **Simple rule (judged):** buy when the probability beats the price by more than the fee plus 2
  cents. One contract, at most one position per contract a day, the first time it qualifies,
  held to settlement.
- **Fee:** 0.07 x P x (1 - P) per contract, rounded up to the cent. The fee in force in
  2022-2023 is unverified; this is the current general rate.
- **Lead:** mean monthly net profit per dollar paid above 0, with two-sided sign-flip p at or
  below 0.10 over the 20 months. A month without trades counts as 0.
- **Light ML:** a logistic correction of the probability, refitted monthly on earlier months only,
  scored from month 7. **MIO:** whole contracts across the day's ranges under a capital limit and
  a worst-case loss cap. Each replaces the simple rule only if its paired monthly gain over it is
  above 0 with p at or below 0.10 on the same months. Neither can rescue a failed simple rule.
- **Description only:** Brier score against the Kalshi mid; margins of 0 and 4 cents; by hour;
  by year; fills at the same candle.
- **If a lead:** a forward paper test on live quotes from 2027-01-04, with the owner's approval.
  **If not:** the Kalshi S&P lane closes.

## Fixed before any price was read

The approved rules left these open. None changes a rule above.

- **Events asked for:** every weekday from 2022-05-02 to 2023-12-29, by name
  (`configs/source-kalshi-index-2022-2023.json`). An event with any other name is not seen.
- **Clock:** New York time. The decision at a half hour uses SPXW quotes stamped at or before it and the Kalshi
  candle whose end is exactly that minute. The fill uses the candle ending one minute later. Either
  candle missing, or its needed side missing: no trade at that half hour, and the next one may still qualify.
- **Prices:** candle closes of the YES bid and ask. A price at or below 0, or at or above 1, is not a quote.
- **Option curve:** SPXW options expiring that day with bid above 0 and ask at or above bid, price = midpoint,
  no discounting. `InnerBlockOptionPriceCDF` with `min_forward_pairs` 5, `min_wing_nodes` 3,
  `max_inner_gap` 0.005, `max_outer_gap` 0.01, no other guard; `spot` is the median put-call parity level, since
  the quotes carry no index level. A refused curve, or a range end outside the curve's strikes: no trade.
- **Contract shapes:** `between` pays YES from `floor_strike` to `cap_strike`, `greater` above
  `floor_strike`, `less` below `cap_strike`, priced by `CurveBinaryFairValue`.
- **Missing range fields (seen in the listing, before any price or result was read):** 1,171 of 3,333 contracts,
  all before 21 December 2022, carry no `strike_type`, `floor_strike` or `cap_strike`. Their label states the
  range and is used instead: "A to B" = `between` A and B; "X or above" or "X or higher" = `greater`, from X;
  "X or below" or "X or lower" = `less`, up to X. The same reading is checked on the contracts that have both. A
  label that is not one of these drops the contract.
- **Days dropped:** events that did not close at 16:00 New York on their own date, and the half days
  2022-11-25, 2023-07-03 and 2023-11-24.
- **Both sides qualify:** take the larger edge. The edge is decided on the decision candle; the fill may be
  worse or better and is taken as it is.
- **Payoff:** Kalshi's own `result` field (`yes` or `no`). Another value drops the contract and is counted. It is
  checked against the S&P 500 official close, and disagreements are counted, not corrected.
- **Month:** the month of the event. Return = sum of net profit / sum of price plus fee paid.
- **Description only, added:** the same test at half the fee (0.035), because Kalshi's schedule has listed a
  lower rate for index contracts; it cannot turn a failure into a lead.

## Limits

Candles carry no depth, so the result is per contract and says nothing about size. Power was not
computed. The margin and the fee rounding are choices made before any outcome was seen.

## Before the run

1. Owner approval: given 2026-12-16.
2. Date bound: the connector's `events` setting (ADR-0345) asks for named events only.

## Sources

`docs/plans/2026-10-07-implementation-plan.md`, `docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md`,
the two memos of 2026-10-19; Kalshi trade API v2 `/historical/markets` and
`/historical/markets/{ticker}/candlesticks`. Probe scripts not kept.
